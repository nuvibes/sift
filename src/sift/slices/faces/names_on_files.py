# SPDX-License-Identifier: AGPL-3.0-or-later
"""The faces that put somebody on a file, un-named and named again inside another feature's write.

A name left on a face goes on saying she is in the file, and the next pass over it puts her back,
so taking her off the file takes these names too. Works with recognition switched off, since the
names it found stand either way.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence

from sift.kernel.attribution import FacesUnnamed
from sift.kernel.db import Connection, Row
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobQueue
from sift.kernel.log import get_logger
from sift.slices.faces.jobs import ask_for_rematching
from sift.slices.faces.models import Attribution
from sift.slices.faces.service_base import _standing
from sift.slices.faces.store import Store, now_ms
from sift.slices.faces.store_pack_removal import _kept, _value, kept_reference
from sift.slices.faces.store_records import _NAMES_THE_FILE, _giver, named_by_of

log = get_logger(__name__)

_NAMED_IN = (
    "SELECT person_id, COUNT(*) AS faces FROM face_tracks"
    " WHERE asset_id = ? AND person_id IS NOT NULL AND attribution IN (?, ?) GROUP BY person_id"
)
_HERS = (
    "SELECT id, asset_id, person_id, confidence, attribution, attributed_at, asked_by,"
    " named_by"
    " FROM face_tracks WHERE asset_id IN (SELECT value FROM json_each(?))"
    " AND person_id = ? AND attribution IN (?, ?) ORDER BY id"
)
_TRACK_COLUMNS = ("confidence", "attribution", "attributed_at", "asked_by", "named_by")

_REFUSE = (
    "INSERT INTO face_rejections (track_id, person_id, created_at)"
    " SELECT value, ?, ? FROM json_each(?) WHERE true"
    " ON CONFLICT(track_id, person_id) DO NOTHING RETURNING track_id"
)
#: Each face's clearest description, which a name and a refusal are both remembered by.
_CLEAREST = (
    "SELECT t.id AS id, t.asset_id AS asset_id, d.embedding AS embedding,"
    " (SELECT s.recognizer FROM face_scans AS s WHERE s.asset_id = t.asset_id) AS recognizer"
    " FROM json_each(?) AS j JOIN face_tracks AS t ON t.id = j.value"
    " JOIN face_detections AS d ON d.id = (SELECT best.id FROM face_detections AS best"
    "  WHERE best.track_id = t.id ORDER BY best.quality DESC, best.id LIMIT 1)"
)
_REMEMBER_REFUSED = (
    "INSERT INTO face_rejected (id, asset_id, person_id, embedding, recognizer, created_at)"
    " VALUES (?, ?, ?, ?, ?, ?)"
)
#: `store_records._RETIRE_STARTERS`, naming the ones it retired.
_RETIRE = (
    "UPDATE face_references SET retired_at = ?"
    " WHERE person_id = ? AND origin = 'seed' AND retired_at IS NULL RETURNING id"
)

_CONFIRMATION_COLUMNS = ("id", "embedding", "recognizer", "created_at")
#: `+person_id` keeps the search on the files, not on every face she has ever been confirmed on.
_FORGET_CONFIRMED = (
    "DELETE FROM face_confirmations WHERE +person_id = ?"
    " AND asset_id IN (SELECT value FROM json_each(?)) RETURNING *"
)
_PICTURES_OF = (
    "SELECT track_id, crop_digest FROM face_detections"
    " WHERE track_id IN (SELECT value FROM json_each(?)) ORDER BY id"
)
_DROP_PICTURES = (
    "DELETE FROM face_references WHERE person_id = ?"
    " AND crop_digest IN (SELECT value FROM json_each(?)) RETURNING *"
)
_UNNAME = (
    "UPDATE face_tracks SET person_id = NULL, confidence = NULL, attribution = NULL,"
    " named_by = NULL"
    " WHERE id IN (SELECT value FROM json_each(?))"
)
_UNCLAIM = (
    "DELETE FROM face_asset_people WHERE person_id = ?"
    " AND asset_id IN (SELECT value FROM json_each(?)) RETURNING asset_id, created_at"
)

_FOUND_AS = (
    "SELECT track_id, successor_id FROM face_successors"
    " WHERE track_id IN (SELECT value FROM json_each(?))"
)
#: Only a face nobody has named since: a newer answer stands.
_NAME_AGAIN = (
    "UPDATE face_tracks SET person_id = ?, confidence = ?, attribution = ?, attributed_at = ?,"
    " asked_by = ?, named_by = ? WHERE id = ? AND person_id IS NULL RETURNING id"
)
_FORGET_REFUSED = (
    "DELETE FROM face_rejected WHERE +person_id = ?1 AND asset_id IN"
    " (SELECT t.asset_id FROM face_tracks AS t JOIN json_each(?2) AS j ON j.value = t.id)"
    " AND embedding IN"
    " (SELECT d.embedding FROM face_detections AS d JOIN json_each(?2) AS j ON j.value = d.track_id)"
)
_UNREFUSE = (
    "DELETE FROM face_rejections WHERE person_id = ?"
    " AND track_id IN (SELECT value FROM json_each(?))"
)
_CONFIRM_AGAIN = (
    "INSERT OR IGNORE INTO face_confirmations"
    " (id, asset_id, person_id, embedding, recognizer, created_at) VALUES (?, ?, ?, ?, ?, ?)"
)
_CLAIM_AGAIN = (
    "INSERT OR IGNORE INTO face_asset_people (asset_id, person_id, created_at) VALUES (?, ?, ?)"
)


class NamesOnFiles:
    """`kernel.seams.FileFacesSeam`, over the face tables."""

    def __init__(self, store: Store, *, queue: JobQueue) -> None:
        self._store = store
        self._queue = queue

    async def named_in(self, asset_id: str) -> dict[str, int]:
        """How many faces in this file name each person."""
        rows = await self._store.database.fetch_all(_NAMED_IN, (asset_id, *_NAMES_THE_FILE))
        return {str(row["person_id"]): int(row["faces"]) for row in rows}

    async def unname_on(
        self, connection: Connection, person_id: str, asset_ids: Sequence[str]
    ) -> FacesUnnamed:
        """Refuse every face naming this person in these files, as a No on each face would, and
        answer what went, whole, for `name_again_on`."""
        out = FacesUnnamed()
        files = json.dumps(list(asset_ids))
        hers = list(await connection.execute_fetchall(_HERS, (files, person_id, *_NAMES_THE_FILE)))
        file_of = {str(row["id"]): str(row["asset_id"]) for row in hers}
        faces = json.dumps(list(file_of))
        clearest = {
            str(row["id"]): row for row in await connection.execute_fetchall(_CLEAREST, (faces,))
        }
        for row in hers:
            out.files.append(str(row["asset_id"]))
            out.keep(_kept("face_tracks", row, _TRACK_COLUMNS), row["asset_id"], row["id"])
        out.starters.extend(await self._refuse_on(connection, person_id, faces, clearest))
        # Every name remembered for her in these files, or the next scan puts one back.
        face_of = {
            (str(row["asset_id"]), bytes(row["embedding"])): face for face, row in clearest.items()
        }
        for row in await connection.execute_fetchall(_FORGET_CONFIRMED, (person_id, files)):
            face = face_of.get((str(row["asset_id"]), bytes(row["embedding"])))
            out.keep(_kept("face_confirmations", row, _CONFIRMATION_COLUMNS), row["asset_id"], face)
        # A picture is hers by its digest, so one filed by hand from the same picture goes too.
        shown: dict[str, str] = {}
        for row in await connection.execute_fetchall(_PICTURES_OF, (faces,)):
            shown.setdefault(str(row["crop_digest"]), str(row["track_id"]))
        for row in await connection.execute_fetchall(
            _DROP_PICTURES, (person_id, json.dumps(list(shown)))
        ):
            face = shown[str(row["crop_digest"])]
            out.keep(kept_reference(row), file_of[face], face)
        await connection.execute(_UNNAME, (faces,))
        for row in await connection.execute_fetchall(_UNCLAIM, (person_id, files)):
            out.keep(_kept("face_asset_people", row, ("created_at",)), row["asset_id"], None)
        return out

    async def _refuse_on(
        self, connection: Connection, person_id: str, faces: str, clearest: Mapping[str, Row]
    ) -> list[str]:
        """The refusals and their memory by description. The starters a No retires."""
        when = now_ms()
        rows = await connection.execute_fetchall(_REFUSE, (person_id, when, faces))
        written = [clearest[one] for row in rows if (one := str(row["track_id"])) in clearest]
        if not written:
            return []
        await connection.executemany(
            _REMEMBER_REFUSED,
            [
                (new_id(), row["asset_id"], person_id, row["embedding"], row["recognizer"], when)
                for row in written
            ],
        )
        retired = await connection.execute_fetchall(_RETIRE, (when, person_id))
        return [str(row["id"]) for row in retired]

    async def name_again_on(
        self,
        connection: Connection,
        person_id: str,
        kept: Sequence[Mapping[str, object]],
        *,
        claiming: Collection[str],
    ) -> tuple[int, int]:
        """Put back what `unname_on` kept, on every face nobody has named since: how many faces
        and names remembered with no face, and how many of her pictures. `kept` is of
        files still in the library, and `claiming` those whose filing goes back too."""
        tracks = {str(one["face"]): one for one in kept if one["table"] == "face_tracks"}
        now_as = {one: one for one in tracks}
        for row in await connection.execute_fetchall(_FOUND_AS, (json.dumps(list(tracks)),)):
            now_as[str(row["track_id"])] = str(row["successor_id"])
        back: dict[str, str] = {}
        for face, one in tracks.items():
            held = _row_of(one)
            how = held.get("attribution")
            held["named_by"] = _giver(
                named_by_of(held.get("named_by")),
                person_id,
                None if how is None else Attribution(str(how)),
            )
            landed = await connection.execute_fetchall(
                _NAME_AGAIN,
                (person_id, *(held.get(column) for column in _TRACK_COLUMNS), now_as[face]),
            )
            if landed:
                back[face] = now_as[face]
        live = json.dumps(list(back.values()))
        await connection.execute(_FORGET_REFUSED, (person_id, live))
        await connection.execute(_UNREFUSE, (person_id, live))
        found_again: list[str] = []
        lone = 0
        for one in kept:
            was, held = one["face"], _row_of(one)
            if one["table"] == "face_asset_people" and one["asset"] in claiming:
                await connection.execute(
                    _CLAIM_AGAIN, (one["asset"], person_id, held.get("created_at"))
                )
            if one["table"] != "face_confirmations" or (was is not None and was not in back):
                continue
            if was is not None and back[str(was)] != was:
                # A rescan described the face anew, so the name is remembered by that.
                found_again.append(back[str(was)])
                continue
            put = await connection.execute(
                _CONFIRM_AGAIN,
                (
                    held.get("id"),
                    one["asset"],
                    person_id,
                    *(held.get(column) for column in _CONFIRMATION_COLUMNS[1:]),
                ),
            )
            if was is None:
                lone += put.rowcount or 0
        await self._store.remember_confirmations_on(connection, found_again)
        pictures = await self._store.put_references_back_on(
            connection,
            person_id,
            [one for one in kept if one["table"] == "face_references"],
            back,
        )
        return len(back) + lone, pictures

    async def settled(self, asset_ids: Sequence[str]) -> None:
        """After either write: where each file stands, and its People beside its faces."""
        held = await self._store.tracks_in_files(asset_ids)
        await self._store.set_statuses({one: _standing(tracks) for one, tracks in held.items()})
        await self._store.reconcile_people_of(asset_ids)

    async def pictures_back(self, person_id: str, starters: Sequence[str]) -> None:
        """After an Undo that put faces back: her starters where they are all Sift has of her, and
        the re-match a gallery that gained pictures asks for."""
        await self._store.bring_back_starters(person_id, starters)
        await ask_for_rematching(self._queue)
        log.info("faces.names_on_files.put_back", person_id=person_id)


def _row_of(one: Mapping[str, object]) -> dict[str, object]:
    """One kept row's columns, its bytes as bytes."""
    held = one["row"]
    return {name: _value(value) for name, value in held.items()} if isinstance(held, dict) else {}
