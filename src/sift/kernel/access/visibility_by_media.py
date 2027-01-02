# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
import weakref
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sift.kernel.access import (
    visibility_by_link,
    visibility_by_thing,
    visibility_by_viewed,
    visibility_refill,
    visibility_settled,
)
from sift.kernel.access import visibility_tables as vt
from sift.kernel.db import after_commit, before_commit
from sift.kernel.db_base import OperationalError
from sift.kernel.db_writer import PagePacer
from sift.kernel.log import get_logger

if TYPE_CHECKING:
    from sift.kernel.access.visibility_kinds import Counted
    from sift.kernel.db import Connection, Database, Row

log = get_logger("sift.kernel.access.visibility")

_CREATE = """
CREATE TABLE IF NOT EXISTS <<MARKER>> (
  id   INTEGER PRIMARY KEY CHECK (id = 1),
  upto TEXT NOT NULL,
  done INTEGER NOT NULL
)
"""

_WHOLE = (
    "INSERT INTO <<MARKER>> (id, upto, done) VALUES (1, '', 1)"
    " ON CONFLICT (id) DO UPDATE SET upto = '', done = 1"
)

_UNFILLED = "INSERT INTO <<MARKER>> (id, upto, done) VALUES (1, '', 0) ON CONFLICT (id) DO NOTHING"

_HELD = "SELECT upto, done FROM <<MARKER>> WHERE id = 1"
_HOLDS = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = '<<MARKER>>'"

_WHOLE_NOW = "SELECT done FROM <<MARKER>> WHERE id = 1"

_KEPT = " JOIN <<MARKER>> bm ON bm.done = 1 OR <<ID>> <= bm.upto"

_MOVED = "UPDATE <<MARKER>> SET upto = ? WHERE id = 1"
_FINISHED = "UPDATE <<MARKER>> SET done = 1 WHERE id = 1"

STALE = "!"
_STALED = "UPDATE <<MARKER>> SET upto = '!', done = 0 WHERE id = 1"
_STALE_NOW = "SELECT 1 FROM <<MARKER>> WHERE id = 1 AND upto = '!'"
_TO_CHECK = "UPDATE <<MARKER>> SET upto = '?' WHERE id = 1 AND done = 1"
_TO_CHECK_NOW = "SELECT '<<MARKER>>' AS marker FROM <<MARKER>> WHERE id = 1 AND upto = '?'"
_CHECKED = "UPDATE <<MARKER>> SET upto = '' WHERE id = 1 AND upto = '?'"
_DROPPED_WHOLE = "UPDATE <<MARKER>> SET upto = '' WHERE id = 1 AND upto = '!'"

_SOURCES = {
    "media_person": (
        "(SELECT mp.asset_id, ma.media_type || '/' || mp.person_id AS media_person"
        " FROM asset_people mp JOIN assets ma ON ma.id = mp.asset_id<<KEPT>>)",
        "mp.asset_id",
    ),
    "media_has_people": (
        "(SELECT mh.asset_id, ma.media_type AS media_has_people"
        " FROM asset_people mh JOIN assets ma ON ma.id = mh.asset_id<<KEPT>>)",
        "mh.asset_id",
    ),
}

BY_MEDIA_KINDS = tuple(_SOURCES)

SEPARATOR = "/"

_FILE_SOURCES = {
    "filetype": (
        "(SELECT ft.id AS asset_id, LOWER(ft.container) AS filetype FROM assets ft<<KEPT>>"
        " WHERE ft.container <> '')",
        "ft.id",
    ),
    "filed_site": (
        "(SELECT fs.asset_id, fu.site_id AS filed_site FROM asset_usernames fs"
        " JOIN usernames fu ON fu.id = fs.username_id<<KEPT>> WHERE fu.site_id IS NOT NULL)",
        "fs.asset_id",
    ),
    "media_filetype": (
        "(SELECT mt.id AS asset_id, mt.media_type || '/' || LOWER(mt.container) AS media_filetype"
        " FROM assets mt<<KEPT>> WHERE mt.container <> '')",
        "mt.id",
    ),
    "media_site": (
        "(SELECT ms.asset_id, msa.media_type || '/' || msu.site_id AS media_site"
        " FROM asset_usernames ms JOIN usernames msu ON msu.id = ms.username_id"
        " JOIN assets msa ON msa.id = ms.asset_id<<KEPT>> WHERE msu.site_id IS NOT NULL)",
        "ms.asset_id",
    ),
    "media_has_sites": (
        "(SELECT mhs.asset_id, mhsa.media_type AS media_has_sites FROM asset_usernames mhs"
        " JOIN assets mhsa ON mhsa.id = mhs.asset_id<<KEPT>>)",
        "mhs.asset_id",
    ),
}

BY_FILE_KINDS = tuple(_FILE_SOURCES)


def resolution_band(width: str, height: str) -> str:
    side = f"MIN({width}, {height})"
    return (
        f"CASE WHEN {side} IS NULL THEN NULL"
        f" WHEN {side} >= 4320 THEN '8k'"
        f" WHEN {side} >= 2160 THEN '4k'"
        f" WHEN {side} >= 1440 THEN '1440p'"
        f" WHEN {side} >= 1080 THEN '1080p'"
        f" WHEN {side} >= 720 THEN '720p'"
        f" WHEN {side} >= 480 THEN '480p'"
        " ELSE '360p' END"
    )


def size_band(size: str) -> str:
    # quirk: Only newer SQLite reads a digit separator in a number
    return (
        f"CASE WHEN {size} IS NULL THEN NULL"
        f" WHEN {size} < 1000000 THEN '0..<1mb'"
        f" WHEN {size} < 10000000 THEN '1mb..<10mb'"
        f" WHEN {size} < 100000000 THEN '10mb..<100mb'"
        f" WHEN {size} < 1000000000 THEN '100mb..<1gb'"
        f" WHEN {size} < 5000000000 THEN '1gb..<5gb'"
        " ELSE '5gb+' END"
    )


_MEASURE_SOURCES = {
    "vcodec": (
        "(SELECT mv.id AS asset_id, LOWER(mv.vcodec) AS vcodec FROM assets mv<<KEPT>>"
        " WHERE mv.vcodec <> '')",
        "mv.id",
    ),
    "resolution": (
        "(SELECT mr.id AS asset_id, "  # noqa: S608
        + resolution_band("mr.width", "mr.height")
        + " AS resolution FROM assets mr<<KEPT>> WHERE MIN(mr.width, mr.height) IS NOT NULL)",
        "mr.id",
    ),
    "size": (
        "(SELECT mz.id AS asset_id, "  # noqa: S608
        + size_band("mz.size_bytes")
        + " AS size FROM assets mz<<KEPT>> WHERE mz.size_bytes IS NOT NULL)",
        "mz.id",
    ),
    "media_vcodec": (
        "(SELECT mkv.id AS asset_id, mkv.media_type || '/' || LOWER(mkv.vcodec) AS media_vcodec"
        " FROM assets mkv<<KEPT>> WHERE mkv.vcodec <> '')",
        "mkv.id",
    ),
    "media_resolution": (
        "(SELECT mkr.id AS asset_id, mkr.media_type || '/' || "  # noqa: S608
        + resolution_band("mkr.width", "mkr.height")
        + " AS media_resolution FROM assets mkr<<KEPT>>"
        " WHERE MIN(mkr.width, mkr.height) IS NOT NULL)",
        "mkr.id",
    ),
    "media_size": (
        "(SELECT mkz.id AS asset_id, mkz.media_type || '/' || "  # noqa: S608
        + size_band("mkz.size_bytes")
        + " AS media_size FROM assets mkz<<KEPT>> WHERE mkz.size_bytes IS NOT NULL)",
        "mkz.id",
    ),
}

BY_MEASURE_KINDS = tuple(_MEASURE_SOURCES)


def orientation(width: str, height: str) -> str:
    return (
        f"CASE WHEN {width} IS NULL OR {height} IS NULL THEN NULL"
        f" WHEN {width} > {height} THEN 'landscape'"
        f" WHEN {width} < {height} THEN 'portrait'"
        " ELSE 'square' END"
    )


def nationality(person: str) -> str:
    return f"UPPER({person}.country)"


_COLUMN_SOURCES = {
    "place": (
        "(SELECT pl.asset_id, pf.name AS place FROM asset_locations pl"
        " JOIN folder_ancestry pn ON pn.folder_id = pl.folder_id"
        " JOIN folders pf ON pf.id = pn.ancestor_id<<KEPT>>)",
        "pl.asset_id",
    ),
    "media_place": (
        "(SELECT mpl.asset_id, mpa.media_type || '/' || mpf.name AS media_place"
        " FROM asset_locations mpl JOIN folder_ancestry mpn ON mpn.folder_id = mpl.folder_id"
        " JOIN folders mpf ON mpf.id = mpn.ancestor_id"
        " JOIN assets mpa ON mpa.id = mpl.asset_id<<KEPT>>)",
        "mpl.asset_id",
    ),
    **{kind: visibility_by_thing.SOURCES[kind] for kind in visibility_by_thing.PLACE_KINDS},
    visibility_by_viewed.PLACE: visibility_by_viewed.PLACE_SOURCE,
    "orientation": (
        "(SELECT mo.id AS asset_id, "  # noqa: S608
        + orientation("mo.width", "mo.height")
        + " AS orientation FROM assets mo<<KEPT>>"
        " WHERE mo.width IS NOT NULL AND mo.height IS NOT NULL)",
        "mo.id",
    ),
    "nationality": (
        "(SELECT np.asset_id, "  # noqa: S608
        + nationality("npp")
        + " AS nationality FROM asset_people np JOIN people npp ON npp.id = np.person_id<<KEPT>>"
        " WHERE npp.country <> '')",
        "np.asset_id",
    ),
}

BY_COLUMN_KINDS = tuple(_COLUMN_SOURCES)

_ONCE_A_FILE = (
    frozenset(
        {
            "media_has_people",
            "filed_site",
            "media_site",
            "media_has_sites",
            "place",
            "media_place",
            visibility_by_viewed.PLACE,
            "nationality",
        }
    )
    | visibility_by_thing.KINDS
    | visibility_by_link.ONCE_A_FILE
)

_PEOPLE_KEYS = (("asset_id", "person_id"),)
_FILE_KEYS = (("id",), ("identity",))
_FILED_KEYS = (("asset_id", "username_id"),)
_KEPT_ON: dict[str, tuple[str, str, tuple[tuple[str, ...], ...]]] = {
    "media_person": ("asset_people", "UPDATE", _PEOPLE_KEYS),
    "media_has_people": ("asset_people", "UPDATE", _PEOPLE_KEYS),
    "filetype": ("assets", "UPDATE OF container", _FILE_KEYS),
    "filed_site": ("asset_usernames", "UPDATE", _FILED_KEYS),
    "media_filetype": ("assets", "UPDATE OF media_type, container", _FILE_KEYS),
    "media_site": ("asset_usernames", "UPDATE", _FILED_KEYS),
    "media_has_sites": ("asset_usernames", "UPDATE", _FILED_KEYS),
    "vcodec": ("assets", "UPDATE OF vcodec", _FILE_KEYS),
    "resolution": ("assets", "UPDATE OF width, height", _FILE_KEYS),
    "size": ("assets", "UPDATE OF size_bytes", _FILE_KEYS),
    "media_vcodec": ("assets", "UPDATE OF media_type, vcodec", _FILE_KEYS),
    "media_resolution": ("assets", "UPDATE OF media_type, width, height", _FILE_KEYS),
    "media_size": ("assets", "UPDATE OF media_type, size_bytes", _FILE_KEYS),
    "place": (
        "asset_locations",
        "UPDATE OF asset_id, root_id, folder_id",
        (("id",), ("root_id", "rel_path")),
    ),
    "media_place": (
        "asset_locations",
        "UPDATE OF asset_id, root_id, folder_id",
        (("id",), ("root_id", "rel_path")),
    ),
    visibility_by_viewed.PLACE: (visibility_by_viewed.TABLE, "UPDATE", visibility_by_viewed.KEYS),
    "orientation": ("assets", "UPDATE OF width, height", _FILE_KEYS),
    "nationality": ("asset_people", "UPDATE", _PEOPLE_KEYS),
    **visibility_by_thing.KEPT_ON,
    **visibility_by_link.KEPT_ON,
}


@dataclass(frozen=True)
class Fill:
    marker: str
    sources: dict[str, tuple[str, str]]

    def sql(self, template: str) -> str:
        return template.replace("<<MARKER>>", self.marker)

    def source(self, kind: str, *, kept: bool) -> str:
        template, ident = self.sources[kind]
        held = self.sql(_KEPT).replace("<<ID>>", ident) if kept else ""
        return template.replace("<<KEPT>>", held)


BY_MEDIA = Fill("visibility_by_media", _SOURCES)
BY_FILE = Fill("visibility_by_file", _FILE_SOURCES)
BY_THING = Fill(
    "visibility_by_thing",
    {kind: visibility_by_thing.SOURCES[kind] for kind in visibility_by_thing.THING_KINDS},
)
BY_MEASURE = Fill("visibility_by_measure", _MEASURE_SOURCES)
BY_COLUMN = Fill("visibility_by_column", _COLUMN_SOURCES)
BY_LINK = Fill("visibility_by_link", visibility_by_link.SOURCES)
BY_LINK_PLACE = Fill("visibility_by_link_place", visibility_by_link.PLACE_SOURCES)
BY_SET_NAME = Fill("visibility_by_set_name", visibility_by_link.SET_NAME_SOURCES)
BY_ENRICHED = Fill("visibility_by_enriched", visibility_by_link.ENRICHED_SOURCES)
BY_LINK_FILLS = (BY_LINK, BY_LINK_PLACE, BY_SET_NAME)
FILLS = (BY_MEDIA, BY_FILE, BY_THING, BY_MEASURE, BY_COLUMN, *BY_LINK_FILLS, BY_ENRICHED)
STALED_BY_A_NAME = (BY_COLUMN, BY_LINK_PLACE, BY_SET_NAME, BY_ENRICHED)

CREATE = BY_MEDIA.sql(_CREATE)
WHOLE = BY_MEDIA.sql(_WHOLE)
WHOLE_NOW = BY_MEDIA.sql(_WHOLE_NOW)
FILE_WHOLE_NOW = BY_FILE.sql(_WHOLE_NOW)
THING_WHOLE_NOW = BY_THING.sql(_WHOLE_NOW)
MEASURE_WHOLE_NOW = BY_MEASURE.sql(_WHOLE_NOW)
COLUMN_WHOLE_NOW = BY_COLUMN.sql(_WHOLE_NOW)
_COLUMN_HELD = BY_COLUMN.sql(_HELD)
COLUMN_STALED = BY_COLUMN.sql(_STALED)
_MEASURES_NAMED = ", ".join(f"'{kind}'" for kind in _MEASURE_SOURCES)
MEASURES_STARTED_OVER = (
    "DELETE FROM viewer_entity_counts WHERE user_id IN (SELECT id FROM users)"  # noqa: S608
    f" AND kind IN ({_MEASURES_NAMED})",
    f"DELETE FROM visibility_members WHERE kind IN ({_MEASURES_NAMED})",  # noqa: S608
    BY_MEASURE.sql("UPDATE <<MARKER>> SET upto = '', done = 0 WHERE id = 1"),
)
FOLDER_STALED = (COLUMN_STALED, BY_LINK_PLACE.sql(_STALED))
SET_NAME_STALED = BY_SET_NAME.sql(_STALED)
_ANY_STALE_NOW = " UNION ALL ".join(fill.sql(_STALE_NOW) for fill in STALED_BY_A_NAME)
LINK_WHOLE_NOW = BY_LINK.sql(_WHOLE_NOW)
LINK_PLACE_WHOLE_NOW = BY_LINK_PLACE.sql(_WHOLE_NOW)
SET_NAME_WHOLE_NOW = BY_SET_NAME.sql(_WHOLE_NOW)
ENRICHED_WHOLE_NOW = BY_ENRICHED.sql(_WHOLE_NOW)
ENRICHED_STALED = BY_ENRICHED.sql(_STALED)
_COLUMN_HOLDS = BY_COLUMN.sql(_HOLDS)


def _also_enriched() -> tuple[vt.Watched, ...]:
    ways, first = visibility_by_link.WAYS, _KEPT_ON[visibility_by_link.ENRICHED][0]
    return tuple(ways[table].on for table in sorted(ways) if table != first)


def kinds() -> tuple[Counted, ...]:
    from sift.kernel.access.visibility_kinds import Counted

    return tuple(
        Counted(
            kind,
            fill.source(kind, kept=True),
            kind,
            _KEPT_ON[kind][0],
            _KEPT_ON[kind][1],
            keys=_KEPT_ON[kind][2],
            distinct=kind in _ONCE_A_FILE,
            also=_also_enriched() if kind == visibility_by_link.ENRICHED else (),
        )
        for fill in FILLS
        for kind in fill.sources
    )


FILL_PAGE = 2_000
FILL_FIRST_PAGE = 100

OWED_PAUSE_SECONDS = 1.0

UNSETTLED = (
    "SELECT 1 FROM visibility_refill UNION ALL SELECT 1 FROM visibility_filing UNION ALL "  # noqa: S608
    + visibility_settled.ANY_OWED
)

_STALE_AND_SETTLED = _STALE_NOW + " AND NOT EXISTS (" + UNSETTLED + ")"

_NEXT_UPTO = "SELECT MAX(id) AS upto FROM (SELECT id FROM assets WHERE id > ? ORDER BY id LIMIT ?)"

_FILL_PAGE = (
    "INSERT INTO viewer_entity_counts (user_id, kind, object_id, permitted, concealed,"
    " permitted_bytes, concealed_bytes, permitted_ms, concealed_ms)"
    " SELECT v.user_id, '<<KIND>>', m.<<KIND>>, <<FILES>>, <<CONCEALED>>, 0, 0, 0, 0"
    " FROM <<SOURCE>> m CROSS JOIN users u"
    " CROSS JOIN viewer_assets v ON v.user_id = u.id AND v.asset_id = m.asset_id"
    " WHERE m.asset_id > :after AND m.asset_id <= :upto"
    " GROUP BY v.user_id, m.<<KIND>>"
    " ON CONFLICT (user_id, kind, object_id) DO UPDATE"
    " SET permitted = permitted + excluded.permitted, concealed = concealed + excluded.concealed"
)


def _fill_statements(fill: Fill) -> tuple[str, ...]:
    return tuple(
        vt._filled(
            _FILL_PAGE,
            KIND=kind,
            SOURCE=fill.source(kind, kept=False),
            FILES=(vt._FILES_COUNTED if kind in _ONCE_A_FILE else vt._ROWS_COUNTED)[0],
            CONCEALED=(vt._FILES_COUNTED if kind in _ONCE_A_FILE else vt._ROWS_COUNTED)[1],
        )
        for kind in fill.sources
    )


_FILLED = {fill.marker: _fill_statements(fill) for fill in FILLS}
FILL_STATEMENTS = _FILLED[BY_MEDIA.marker]


def enriched_now() -> Counted:
    visibility_by_link.ENRICHED_SOURCES[visibility_by_link.ENRICHED] = (
        visibility_by_link.enriched_source()
    )
    _FILLED[BY_ENRICHED.marker] = _fill_statements(BY_ENRICHED)
    return next(one for one in kinds() if one.kind == visibility_by_link.ENRICHED)


async def mark_unfilled(connection: Connection, fill: Fill = BY_MEDIA) -> None:
    await connection.execute(fill.sql(_CREATE))
    await connection.execute(fill.sql(_UNFILLED))


_EVERY_USER = "SELECT id FROM users ORDER BY id"
_DROPPED_FOR_ONE = "DELETE FROM viewer_entity_counts WHERE user_id = ? AND kind = ?"


async def restart_columns(connection: Connection) -> None:
    # nosemgrep: sift-no-string-built-sql
    held = next(iter(await connection.execute_fetchall(_COLUMN_HELD)), None)
    if held is not None and held["done"]:
        return
    # nosemgrep: sift-no-string-built-sql
    await connection.execute(COLUMN_STALED)


CHECKED_ONCE = (BY_LINK_PLACE, BY_SET_NAME, BY_ENRICHED)
_ANY_TO_CHECK = " UNION ALL ".join(fill.sql(_TO_CHECK_NOW) for fill in CHECKED_ONCE)


async def check_names_once(connection: Connection) -> None:
    for fill in CHECKED_ONCE:
        # nosemgrep: sift-no-string-built-sql
        await connection.execute(fill.sql(_TO_CHECK))
    log.info("visibility.names_to_check")


async def make_whole(connection: Connection) -> None:
    for fill in FILLS:
        await connection.execute(fill.sql(_CREATE))
        await connection.execute(fill.sql(_WHOLE))


async def fill_page(
    connection: Connection, limit: int = FILL_PAGE, fill: Fill = BY_MEDIA
) -> bool | None:
    held = next(iter(await connection.execute_fetchall(fill.sql(_HELD))), None)
    if held is None or held["done"]:
        return False
    # nosemgrep: sift-no-string-built-sql
    if await connection.execute_fetchall(UNSETTLED):
        return None
    if held["upto"] == STALE:
        return True
    after = str(held["upto"])
    rows = list(await connection.execute_fetchall(_NEXT_UPTO, (after, limit)))
    upto = rows[0]["upto"] if rows else None
    if upto is None:
        await connection.execute(fill.sql(_FINISHED))
        log.info("visibility.by_media_filled", marker=fill.marker)
        return False
    for statement in _FILLED[fill.marker]:
        await connection.execute(statement, {"after": after, "upto": upto})
    await connection.execute(fill.sql(_MOVED), (upto,))
    return True


async def _short_of_whole(database: Database, fill: Fill) -> Row | None:
    if not await database.fetch_all(fill.sql(_HOLDS)):
        return None
    held = await database.fetch_one(fill.sql(_HELD))
    return None if held is None or held["done"] else held


async def fill_owed(database: Database) -> bool:
    return any([await _short_of_whole(database, fill) is not None for fill in FILLS])


async def _drop_stale(database: Database, fill: Fill) -> None:
    # nosemgrep: sift-no-string-built-sql
    if not await database.fetch_all(fill.sql(_STALE_AND_SETTLED)):
        return
    log.info("visibility.by_media_dropping", marker=fill.marker)
    for user in await database.fetch_all(_EVERY_USER):
        for kind in fill.sources:
            async with database.write() as connection:
                if not await connection.execute_fetchall(fill.sql(_STALE_NOW)):
                    return
                await connection.execute(_DROPPED_FOR_ONE, (user["id"], kind))
            await asyncio.sleep(0)
    async with database.write() as connection:
        await connection.execute(fill.sql(_DROPPED_WHOLE))


_FILLS_ONE_AT_A_TIME: weakref.WeakKeyDictionary[Database, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)


async def fill_in_background(database: Database) -> None:
    async with _FILLS_ONE_AT_A_TIME.setdefault(database, asyncio.Lock()):
        await _fill(database)


async def _fill(database: Database) -> None:
    try:
        for fill in FILLS:
            held = await _short_of_whole(database, fill)
            if held is None:
                continue
            log.info("visibility.by_media_filling", marker=fill.marker, upto=str(held["upto"]))
            pacer = PagePacer(FILL_FIRST_PAGE, most=FILL_PAGE)
            while True:
                await _drop_stale(database, fill)
                async with database.write() as connection:
                    began = time.monotonic()
                    more = await fill_page(connection, pacer.size, fill)
                if more is False:
                    break
                if more:
                    pacer.held((time.monotonic() - began) * 1000)
                await asyncio.sleep(pacer.pause if more else OWED_PAUSE_SECONDS)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("visibility.by_media_fill_stopped")


_ASKED: weakref.WeakSet[Database] = weakref.WeakSet()
_FILLING: weakref.WeakKeyDictionary[Database, asyncio.Task[None]] = weakref.WeakKeyDictionary()
RUN_FILLS = True
FILL_TASK = "visibility.columns"


async def wake_columns(connection: Connection) -> None:
    database = visibility_refill.database_of(connection)
    if database is None or not RUN_FILLS:
        return
    try:
        # nosemgrep: sift-no-string-built-sql
        stale = await connection.execute_fetchall(_ANY_STALE_NOW)
    except OperationalError:
        return
    if not stale:
        return
    _ASKED.add(database)
    running = _FILLING.get(database)
    if running is None or running.done():
        after_commit(lambda: _fill_soon(database))


def _fill_soon(database: Database) -> None:
    task = asyncio.get_running_loop().create_task(_fill_while_asked(database), name=FILL_TASK)
    _FILLING[database] = task
    database.stop_on_close(task)


async def _fill_while_asked(database: Database) -> None:
    while database in _ASKED:
        _ASKED.discard(database)
        await fill_in_background(database)


before_commit(wake_columns, waits=_ANY_STALE_NOW)


_APART = (
    "SELECT (SELECT COALESCE(SUM(ABS(one.apart)), 0) FROM (SELECT SUM(side) AS apart FROM ("  # noqa: S608
    "SELECT 1 AS side, user_id, object_id, permitted, concealed FROM (<<ROWS>>)"
    " UNION ALL SELECT -1, user_id, object_id, permitted, concealed FROM viewer_entity_counts"
    " WHERE kind = :kind) GROUP BY user_id, object_id, permitted, concealed) one) AS apart"
    " WHERE NOT EXISTS (" + UNSETTLED + ")"
)


async def columns_whole(database: Database) -> bool:
    return await _short_of_whole(database, BY_COLUMN) is None and bool(
        # nosemgrep: sift-no-string-built-sql
        await database.fetch_all(_COLUMN_HOLDS)
    )


async def _sets_to_check(database: Database) -> list[Fill]:
    # nosemgrep: sift-no-string-built-sql
    if not await database.fetch_all(_COLUMN_HOLDS):
        return []
    # nosemgrep: sift-no-string-built-sql
    once = {str(row["marker"]) for row in await database.fetch_all(_ANY_TO_CHECK)}
    always = [BY_COLUMN] if await columns_whole(database) else []
    return always + [fill for fill in CHECKED_ONCE if fill.marker in once]


async def check_owed(database: Database) -> bool:
    return bool(await _sets_to_check(database))


async def _rows_apart(database: Database, one: Counted) -> int:
    from sift.kernel.access.visibility_kinds import _every_kind_joined
    from sift.kernel.access.visibility_tables import _ENTITY_COUNT_ROWS_ONE

    rows = vt._filled(_every_kind_joined(_ENTITY_COUNT_ROWS_ONE, [one]), SCOPE="")
    asked = vt._filled(_APART, ROWS=rows)
    while True:
        # nosemgrep: sift-no-string-built-sql
        found = await database.sweep_all(
            asked, {"kind": one.kind}, what="the Filter panel's counts"
        )
        if found:
            return int(found[0]["apart"])
        await asyncio.sleep(OWED_PAUSE_SECONDS)


async def check_columns(database: Database) -> None:
    from sift.kernel.access.visibility_kinds import counted

    sets = await _sets_to_check(database)
    by_kind = {one.kind: one for one in counted()}
    apart: list[Fill] = []
    began = time.monotonic()
    longest = 0.0
    for fill in sets:
        for kind in fill.sources:
            asked = time.monotonic()
            differing = await _rows_apart(database, by_kind[kind])
            longest = max(longest, time.monotonic() - asked)
            if differing:
                log.warning("visibility.by_column_out_of_step", kind=kind, rows=differing)
                apart.append(fill)
                break
    if not apart:
        ms = round((time.monotonic() - began) * 1000)
        log.info("visibility.by_column_checked", ms=ms, longest_ms=round(longest * 1000))
    told = [fill for fill in sets if fill in apart or fill in CHECKED_ONCE]
    if not told:
        return
    async with database.write() as connection:
        for fill in told:
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(fill.sql(_STALED if fill in apart else _CHECKED))
    if apart:
        await fill_in_background(database)
