# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.changes import About, announce, announce_picture, who_may_see_these_files
from sift.kernel.content import backlog
from sift.kernel.content.identity_models import (
    PICTURE_KINDS,
    PROBE_VERSION,
    PROBE_VERSION_NOT_A_JPEG,
    Asset,
    ProbeKeep,
    VerdictProduct,
    asset_from_row,
)
from sift.kernel.content.identity_store import StoreCore
from sift.kernel.content.perceptual import FINGERPRINT_VERSION
from sift.kernel.content.presence import HAS_A_PRESENT_COPY
from sift.kernel.db import Connection, in_clause
from sift.kernel.ingress import CLASSIFIER_VERSION, MediaType
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.media_shape import Shape, unequal_shape
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import (
    FINGERPRINTS_EMPTY,
    VIA_FINGERPRINT,
    Subject,
)

log = get_logger(__name__)

_RECORD_PROBE = """
UPDATE assets
   SET width       = ?,
       height      = ?,
       duration_ms = ?,
       fps         = ?,
       container   = ?,
       vcodec      = ?,
       acodec      = ?,
       bit_depth   = ?,
       color_transfer = ?,
       phash       = ?,
       videohash   = ?,
       mime        = COALESCE(?, mime),
       interleave_gap = ?,
       oshash      = ?,
       video_phash = ?,
       fingerprint_version = ?,
       audio_channels = ?,
       audio_sample_rate = ?,
       video_duration_ms = ?,
       probed_at   = ?
 WHERE id = ?
RETURNING *
"""

_KEEP_PROBE = """
INSERT INTO asset_probes (asset_id, probe_version, tool, body, probed_at)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(asset_id) DO UPDATE SET
    probe_version = excluded.probe_version,
    tool          = excluded.tool,
    body          = excluded.body,
    probed_at     = excluded.probed_at
"""

_KEPT_PROBE = "SELECT body FROM asset_probes WHERE asset_id = ?"

SHOWN_APART = (
    "(a.media_type = 'video' AND EXISTS (SELECT 1 FROM asset_probes p"
    " WHERE p.asset_id = a.id AND shown_apart(p.body, a.width, a.height)))"
)

backlog.WATCHED["asset_probes"] = frozenset({"asset_id", "body"})

_SHOWN_APART_BODY = splice(
    """
SELECT p.body FROM assets a JOIN asset_probes p ON p.asset_id = a.id
 WHERE a.id = ? AND {{APART}}
""",
    APART=SHOWN_APART,
)

_TAKE_SHOWN_SIZE = "UPDATE assets SET width = ?, height = ? WHERE id = ?"

_OWE_PICTURES = """
UPDATE derivatives SET recipe_version = 0
 WHERE asset_id = ? AND kind IN (SELECT value FROM json_each(?))
   AND EXISTS (SELECT 1 FROM assets a
                WHERE a.id = derivatives.asset_id AND a.media_type = 'video'
                  AND (a.width IS NOT ? OR a.height IS NOT ?))
"""

_PROBE_CURRENT = (
    "UPDATE asset_probes SET probe_version = ? WHERE asset_id = ? AND probe_version >= ?"
    " RETURNING asset_id"
)

# quirk: SQLite passes over an index on a column written with a unary plus
_ASSETS_LACKING_PROBE_ROWS = """
SELECT a.id FROM assets a
WHERE a.probed_at IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM asset_probes p
                   WHERE p.asset_id = a.id AND p.probe_version >= ?
                     AND (p.probe_version >= ? OR a.mime IS NOT 'image/jpeg'
                          OR a.media_type IS NOT 'image'))
ORDER BY +a.added_at, a.id
LIMIT ?
"""

_RECORD_AUDIO_SHAPE = """
UPDATE assets SET audio_channels = ?, audio_sample_rate = ?, video_duration_ms = ?,
       width = COALESCE(?, width), height = COALESCE(?, height)
 WHERE id = ?
"""

_COUNT_ASSETS_LACKING_PROBE_ROWS = """
SELECT COUNT(*) AS total FROM assets a
WHERE a.probed_at IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM asset_probes p
                   WHERE p.asset_id = a.id AND p.probe_version >= ?
                     AND (p.probe_version >= ? OR a.mime IS NOT 'image/jpeg'
                          OR a.media_type IS NOT 'image'))
"""

_RECORD_PROBE_KEEPING_FINGERPRINTS = """
UPDATE assets
   SET width       = ?,
       height      = ?,
       duration_ms = ?,
       fps         = ?,
       container   = ?,
       vcodec      = ?,
       acodec      = ?,
       bit_depth   = ?,
       color_transfer = ?,
       mime        = COALESCE(?, mime),
       interleave_gap = ?,
       audio_channels = ?,
       audio_sample_rate = ?,
       video_duration_ms = ?,
       probed_at   = ?
 WHERE id = ?
RETURNING *
"""

_RECORD_FINGERPRINTS = """
UPDATE assets
   SET phash = ?, videohash = ?, oshash = ?, video_phash = ?, fingerprint_version = ?
 WHERE id = ?
"""

_FINGERPRINTED_AFTER_ALL = "DELETE FROM file_verdicts WHERE asset_id = ? AND product = ?"

_EVERY_FINGERPRINT = (
    "SELECT id, oshash, video_phash FROM assets WHERE oshash IS NOT NULL OR video_phash IS NOT NULL"
)

_RECORD_STILL_AT = "UPDATE assets SET still_at_ms = ? WHERE id = ?"

_UNCLASSIFIED = """
SELECT id FROM assets
WHERE classified_version < ?
ORDER BY added_at, id
LIMIT ?
"""

_ANY_UNCLASSIFIED = "SELECT EXISTS (SELECT 1 FROM assets WHERE classified_version < ?) AS found"

_RECLASSIFY = """
UPDATE assets SET media_type = ?, mime = ?, container = ?, classified_version = ? WHERE id = ?
"""

_CLASSIFIED_AS_IT_WAS = "UPDATE assets SET classified_version = ? WHERE id = ?"

_BELOW_THE_CLASSIFIER_LINE = "UPDATE assets SET classified_version = 0 WHERE id = ?"

_UNFINGERPRINTED_ASSETS = splice(
    """
SELECT a.id FROM assets a
WHERE a.probed_at IS NOT NULL
  AND {{PRESENT}}
  AND (
       (a.media_type = 'image' AND a.phash IS NULL)
    OR (a.media_type = 'gif'   AND (a.phash IS NULL OR a.videohash IS NULL))
    OR (a.media_type NOT IN ('image', 'gif')
        AND (a.phash IS NULL OR a.videohash IS NULL
             OR a.oshash IS NULL OR a.video_phash IS NULL))
    OR a.fingerprint_version < ?
  )
  AND NOT EXISTS (SELECT 1 FROM file_verdicts v
                   WHERE v.asset_id = a.id AND v.product = ? AND v.transient = 0)
ORDER BY a.added_at, a.id
LIMIT ? OFFSET ?
""",
    PRESENT=HAS_A_PRESENT_COPY,
)

_UNFINGERPRINTED_AMONG = splice(
    """
SELECT a.id FROM assets a
WHERE a.id IN (?*)
  AND a.probed_at IS NOT NULL
  AND {{PRESENT}}
  AND (
       (a.media_type = 'image' AND a.phash IS NULL)
    OR (a.media_type = 'gif'   AND (a.phash IS NULL OR a.videohash IS NULL))
    OR (a.media_type NOT IN ('image', 'gif')
        AND (a.phash IS NULL OR a.videohash IS NULL
             OR a.oshash IS NULL OR a.video_phash IS NULL))
    OR a.fingerprint_version < ?
  )
  AND NOT EXISTS (SELECT 1 FROM file_verdicts v
                   WHERE v.asset_id = a.id AND v.product = ? AND v.transient = 0)
""",
    PRESENT=HAS_A_PRESENT_COPY,
)

_COUNT_UNFINGERPRINTED = splice(
    """
SELECT COUNT(*) AS total FROM assets a
WHERE a.probed_at IS NOT NULL
  AND {{PRESENT}}
  AND (
       (a.media_type = 'image' AND a.phash IS NULL)
    OR (a.media_type = 'gif'   AND (a.phash IS NULL OR a.videohash IS NULL))
    OR (a.media_type NOT IN ('image', 'gif')
        AND (a.phash IS NULL OR a.videohash IS NULL
             OR a.oshash IS NULL OR a.video_phash IS NULL))
    OR a.fingerprint_version < ?
  )
  AND NOT EXISTS (SELECT 1 FROM file_verdicts v
                   WHERE v.asset_id = a.id AND v.product = ? AND v.transient = 0)
""",
    PRESENT=HAS_A_PRESENT_COPY,
)


def _kept(keep: ProbeKeep | None, asset_id: str, now: int) -> tuple[str, tuple[object, ...]] | None:
    return (
        None
        if keep is None
        else (
            _KEEP_PROBE,
            (asset_id, keep.version, keep.tool, keep.body, now),
        )
    )


async def _owe_pictures(connection: Connection, asset_id: str, shape: Shape) -> None:
    kinds = json.dumps(sorted(kind.value for kind in PICTURE_KINDS))
    await connection.execute(_OWE_PICTURES, (asset_id, kinds, *shape.shown))
    announce_picture(await who_may_see_these_files(connection, [asset_id]))


def _said_probed(asset: Asset) -> None:
    log.info(
        "content.probed",
        asset_id=asset.id,
        media_type=asset.media_type,
        width=asset.width,
        height=asset.height,
        duration_ms=asset.duration_ms,
        container=asset.container,
        vcodec=asset.vcodec,
        acodec=asset.acodec,
        interleave_gap=asset.interleave_gap,
    )


class Probes(StoreCore):
    async def every_fingerprint(self) -> list[tuple[str, str | None, str | None]]:
        rows = await self._db.sweep_all(_EVERY_FINGERPRINT, what="every_fingerprint")
        return [(str(row["id"]), row["oshash"], row["video_phash"]) for row in rows]

    async def record_probe(
        self,
        asset_id: str,
        *,
        width: int | None = None,
        height: int | None = None,
        duration_ms: int | None = None,
        fps: float | None = None,
        container: str | None = None,
        vcodec: str | None = None,
        acodec: str | None = None,
        bit_depth: int | None = None,
        color_transfer: str | None = None,
        phash: str | None = None,
        videohash: str | None = None,
        mime: str | None = None,
        interleave_gap: int | None = None,
        oshash: str | None = None,
        video_phash: str | None = None,
        audio_channels: int | None = None,
        audio_sample_rate: int | None = None,
        video_duration_ms: int | None = None,
        keep: ProbeKeep | None = None,
        keep_fingerprints: bool = False,
    ) -> Asset | None:
        if keep_fingerprints and any(
            value is not None for value in (phash, videohash, oshash, video_phash)
        ):
            raise ValueError(
                "record_probe was given a fingerprint and asked to keep the existing ones"
            )
        now = self._now()
        picture = (width, height, duration_ms, fps)
        common = (*picture, container, vcodec, acodec, bit_depth, color_transfer)
        sound = (audio_channels, audio_sample_rate, video_duration_ms)
        statement, values = (
            (
                _RECORD_PROBE_KEEPING_FINGERPRINTS,
                (*common, mime, interleave_gap, *sound, now, asset_id),
            )
            if keep_fingerprints
            else (
                _RECORD_PROBE,
                (
                    *common,
                    phash,
                    videohash,
                    mime,
                    interleave_gap,
                    oshash,
                    video_phash,
                    FINGERPRINT_VERSION,
                    *sound,
                    now,
                    asset_id,
                ),
            )
        )
        kept = _kept(keep, asset_id, now)
        if keep is not None and (shape := unequal_shape(keep.body)) is not None:
            await self._owe_pictures(asset_id, shape)
        rows = await self._write_moving_files(statement, values, then=kept)
        if not rows:
            return None

        asset = asset_from_row(rows[0])
        _said_probed(asset)
        return asset

    async def record_fingerprints(
        self,
        asset_id: str,
        *,
        phash: str | None,
        videohash: str | None,
        oshash: str | None,
        video_phash: str | None,
        name: str | None = None,
        arriving: bool = False,
    ) -> None:
        async with self._db.write() as connection:
            await connection.execute(
                _RECORD_FINGERPRINTS,
                (phash, videohash, oshash, video_phash, FINGERPRINT_VERSION, asset_id),
            )
            if phash:
                await connection.execute(
                    _FINGERPRINTED_AFTER_ALL, (asset_id, VerdictProduct.FINGERPRINTS.value)
                )
            if arriving:
                return
            await record_event(
                connection,
                actor=Actor.sift(VIA_FINGERPRINT),
                verb="scanned",
                subject=Subject(kind="asset", id=asset_id, name=name),
                payload=None
                if any((phash, videohash, oshash, video_phash))
                else json.dumps({FINGERPRINTS_EMPTY: True}),
            )

    async def unclassified(self, limit: int) -> list[str]:
        rows = await self._db.fetch_all(_UNCLASSIFIED, (CLASSIFIER_VERSION, limit))
        return [row["id"] for row in rows]

    async def any_unclassified(self) -> bool:
        (row,) = await self._db.fetch_all(_ANY_UNCLASSIFIED, (CLASSIFIER_VERSION,))
        return bool(row["found"])

    async def reclassify(self, asset_id: str, media: MediaType | None) -> None:
        if media is None:
            await self._write(_CLASSIFIED_AS_IT_WAS, (CLASSIFIER_VERSION, asset_id))
            return
        await self._write(
            _RECLASSIFY,
            (str(media.kind), media.mime, media.name, CLASSIFIER_VERSION, asset_id),
        )

    async def send_to_classifier(self, asset_id: str) -> None:
        await self._write(_BELOW_THE_CLASSIFIER_LINE, (asset_id,))

    async def unfingerprinted(self, limit: int, *, skip: int = 0) -> list[str]:
        if skip < 0:
            raise ValueError("a page cannot start before the first row")
        rows = await self._db.fetch_all(
            _UNFINGERPRINTED_ASSETS,
            (FINGERPRINT_VERSION, VerdictProduct.FINGERPRINTS.value, limit, skip),
        )
        return [row["id"] for row in rows]

    async def record_still_moment(self, asset_id: str, at_ms: int) -> None:
        await self._write(_RECORD_STILL_AT, (at_ms, asset_id))

    async def assets_lacking_probe_rows(self, limit: int) -> list[str]:
        rows = await self._db.fetch_all(
            _ASSETS_LACKING_PROBE_ROWS, (PROBE_VERSION_NOT_A_JPEG, PROBE_VERSION, limit)
        )
        return [str(row["id"]) for row in rows]

    async def assets_lacking_probe_rows_count(self) -> int:
        (row,) = await self._db.fetch_all(
            _COUNT_ASSETS_LACKING_PROBE_ROWS, (PROBE_VERSION_NOT_A_JPEG, PROBE_VERSION)
        )
        return int(row["total"])

    async def keep_probe(
        self,
        asset_id: str,
        keep: ProbeKeep,
        *,
        audio_channels: int | None = None,
        audio_sample_rate: int | None = None,
        video_duration_ms: int | None = None,
        width: int | None = None,
        height: int | None = None,
    ) -> None:
        shape = unequal_shape(keep.body)
        async with self._db.write() as connection:
            if shape is not None:
                await _owe_pictures(connection, asset_id, shape)
            await connection.execute(
                _RECORD_AUDIO_SHAPE,
                (audio_channels, audio_sample_rate, video_duration_ms, width, height, asset_id),
            )
            await connection.execute(
                _KEEP_PROBE, (asset_id, keep.version, keep.tool, keep.body, self._now())
            )

    async def kept_probe(self, asset_id: str) -> bytes | None:
        rows = await self._db.fetch_all(_KEPT_PROBE, (asset_id,))
        return bytes(rows[0]["body"]) if rows and rows[0]["body"] is not None else None

    async def _owe_pictures(self, asset_id: str, shape: Shape) -> None:
        async with self._db.write() as connection:
            await _owe_pictures(connection, asset_id, shape)
            announce(await who_may_see_these_files(connection, [asset_id]), About.LIBRARY)

    async def take_shown_size(self, asset_id: str) -> bool:
        rows = await self._db.fetch_all(_SHOWN_APART_BODY, (asset_id,))
        shape = unequal_shape(bytes(rows[0]["body"])) if rows else None
        if shape is None:
            return False
        async with self._db.write() as connection:
            await _owe_pictures(connection, asset_id, shape)
            await connection.execute(_TAKE_SHOWN_SIZE, (*shape.shown, asset_id))
            announce(await who_may_see_these_files(connection, [asset_id]), About.LIBRARY)
        log.info("content.shown_size", asset_id=asset_id, width=shape.shown[0])
        return True

    async def probe_still_current(self, asset_id: str) -> bool:
        async with self._db.write() as connection:
            marked = await connection.execute_fetchall(
                _PROBE_CURRENT, (PROBE_VERSION, asset_id, PROBE_VERSION_NOT_A_JPEG)
            )
        return bool(marked)

    async def unfingerprinted_among(self, asset_ids: Sequence[str]) -> set[str]:
        if not asset_ids:
            return set()
        sql, params = in_clause(_UNFINGERPRINTED_AMONG, list(asset_ids))
        rows = await self._db.fetch_all(
            sql, [*params, FINGERPRINT_VERSION, VerdictProduct.FINGERPRINTS.value]
        )
        return {str(row["id"]) for row in rows}

    async def unfingerprinted_count(self) -> int:
        (row,) = await self._db.fetch_all(
            _COUNT_UNFINGERPRINTED, (FINGERPRINT_VERSION, VerdictProduct.FINGERPRINTS.value)
        )
        return int(row["total"])
