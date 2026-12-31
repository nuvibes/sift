# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Filter panel's counts of people per kind of file, so a column under one kind (Theater's
people) reads the kind's stored rows rather than every file of it;
of each file's type and Site, whole and per kind of file (`BY_FILE`); and of its video codec,
resolution and size, whole and per kind (`BY_MEASURE`); of the folder column by subtree, every
way it is kept, each file's orientation and the nationalities of its people (`BY_COLUMN`); and of
the sets in `visibility_by_link`.

Kept by the same triggers and fold as every other count. A library that had none is filled after
start-up, a page of files per write in the order of their ids: the counts hold every file up to
`upto`, the kinds' sources read no file past it, so a write meanwhile moves exactly what is counted,
and a column reads them only once `done` (`whole`). Each set of kinds keeps its own marker, so a
set added later is filled while the others are read.

`visibility` reads these kinds while it loads, so its names are imported where they are used.
"""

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

#: How far the counts of a set of kinds hold the library: every file whose id is at most `upto`, or
#: every file once `done`. One row, in a table named for the set.
_CREATE = """
CREATE TABLE IF NOT EXISTS <<MARKER>> (
  id   INTEGER PRIMARY KEY CHECK (id = 1),
  upto TEXT NOT NULL,
  done INTEGER NOT NULL
)
"""

# A library made from nothing, or rebuilt: every count is made whole by the rebuild.
_WHOLE = (
    "INSERT INTO <<MARKER>> (id, upto, done) VALUES (1, '', 1)"
    " ON CONFLICT (id) DO UPDATE SET upto = '', done = 1"
)

# A library that had none of these counts: none held yet, so the fill starts from the first file.
_UNFILLED = "INSERT INTO <<MARKER>> (id, upto, done) VALUES (1, '', 0) ON CONFLICT (id) DO NOTHING"

_HELD = "SELECT upto, done FROM <<MARKER>> WHERE id = 1"
_HOLDS = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = '<<MARKER>>'"

# Whether the counts hold every file, for a column deciding whether to read them.
_WHOLE_NOW = "SELECT done FROM <<MARKER>> WHERE id = 1"

# The files the counts hold so far, over the membership row's file `<<ID>>`.
_KEPT = " JOIN <<MARKER>> bm ON bm.done = 1 OR <<ID>> <= bm.upto"

_MOVED = "UPDATE <<MARKER>> SET upto = ? WHERE id = 1"
_FINISHED = "UPDATE <<MARKER>> SET done = 1 WHERE id = 1"

#: `upto` where a set's rows are of another moment (a folder renamed, a recount that differed):
#: nothing is held, and the rows are dropped before the fill starts over. Below every file id.
STALE = "!"
_STALED = "UPDATE <<MARKER>> SET upto = '!', done = 0 WHERE id = 1"
_STALE_NOW = "SELECT 1 FROM <<MARKER>> WHERE id = 1 AND upto = '!'"
_DROPPED_WHOLE = "UPDATE <<MARKER>> SET upto = '' WHERE id = 1 AND upto = '!'"

# Each kind's memberships, a file's kind before the thing it is counted under. `<<KEPT>>` is the
# files the counts hold, or nothing for the fill.
_SOURCES = {
    "media_person": (
        "(SELECT mp.asset_id, ma.media_type || '/' || mp.person_id AS media_person"
        " FROM asset_people mp JOIN assets ma ON ma.id = mp.asset_id<<KEPT>>)",
        "mp.asset_id",
    ),
    # The files of a kind carrying any person, for the people column's Has row.
    "media_has_people": (
        "(SELECT mh.asset_id, ma.media_type AS media_has_people"
        " FROM asset_people mh JOIN assets ma ON ma.id = mh.asset_id<<KEPT>>)",
        "mh.asset_id",
    ),
}

#: The kinds' names, in the order the kernel's list carries them.
BY_MEDIA_KINDS = tuple(_SOURCES)

#: Where a kind of file ends and the thing it is counted under begins, in an `object_id`.
SEPARATOR = "/"

# A file's own type and the Sites it is filed under, whole and per kind of file, as the `filetype`
# and `sites` columns read them: a type lowered, never empty; a Site by id, a file once under it.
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
    # The files of a kind filed under any username, for the Sites column's Has row.
    "media_has_sites": (
        "(SELECT mhs.asset_id, mhsa.media_type AS media_has_sites FROM asset_usernames mhs"
        " JOIN assets mhsa ON mhsa.id = mhs.asset_id<<KEPT>>)",
        "mhs.asset_id",
    ),
}

#: The second set's names, in the order the kernel's list carries them.
BY_FILE_KINDS = tuple(_FILE_SOURCES)


def resolution_band(width: str, height: str) -> str:
    """The `resolution` column's band of a file, by its shorter side; NULL when never measured."""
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
    """The `size` column's band of a file, in the thousands `size:` counts in; full digits, as a
    digit separator parses only on newer SQLite than Sift runs on."""
    return (
        f"CASE WHEN {size} IS NULL THEN NULL"
        f" WHEN {size} < 1000000 THEN '0..<1mb'"
        f" WHEN {size} < 10000000 THEN '1mb..<10mb'"
        f" WHEN {size} < 100000000 THEN '10mb..<100mb'"
        f" WHEN {size} < 1000000000 THEN '100mb..<1gb'"
        f" WHEN {size} < 5000000000 THEN '1gb..<5gb'"
        " ELSE '5gb+' END"
    )


# A file's measures, whole and per kind of file, as the columns read them: a codec lowered and
# never empty, a band never NULL.
_MEASURE_SOURCES = {
    "vcodec": (
        "(SELECT mv.id AS asset_id, LOWER(mv.vcodec) AS vcodec FROM assets mv<<KEPT>>"
        " WHERE mv.vcodec <> '')",
        "mv.id",
    ),
    "resolution": (
        "(SELECT mr.id AS asset_id, "  # noqa: S608 (constant bands)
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

#: The third set's names, in the order the kernel's list carries them.
BY_MEASURE_KINDS = tuple(_MEASURE_SOURCES)


def orientation(width: str, height: str) -> str:
    """The word `orientation:` takes for a file; NULL when never measured."""
    return (
        f"CASE WHEN {width} IS NULL OR {height} IS NULL THEN NULL"
        f" WHEN {width} > {height} THEN 'landscape'"
        f" WHEN {width} < {height} THEN 'portrait'"
        " ELSE 'square' END"
    )


def nationality(person: str) -> str:
    """The `nationality` value of the person aliased `person`."""
    return f"UPPER({person}.country)"


# A file once under the name of each folder above any copy of it, as `in:` takes a name's folders
# with their subtrees: whole, per kind of file, under each Site and person and per viewer of what
# they viewed; its orientation; and once under each nationality of the people on it.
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
        "(SELECT mo.id AS asset_id, "  # noqa: S608 (constant words)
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

#: The fourth set's names, in the order the kernel's list carries them.
BY_COLUMN_KINDS = tuple(_COLUMN_SOURCES)

# The kinds counted per file, not per row: a file reaches one Site through two usernames.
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

# What each kind is kept on: its table, the columns an update moves it by, and the table's keys.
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
    """One set of kinds filled after start-up, and the marker saying how far it holds."""

    marker: str
    sources: dict[str, tuple[str, str]]

    def sql(self, template: str) -> str:
        return template.replace("<<MARKER>>", self.marker)

    def source(self, kind: str, *, kept: bool) -> str:
        template, ident = self.sources[kind]
        held = self.sql(_KEPT).replace("<<ID>>", ident) if kept else ""
        return template.replace("<<KEPT>>", held)


#: Theater's people.
BY_MEDIA = Fill("visibility_by_media", _SOURCES)
#: Every file's type and Sites, whole and per kind.
BY_FILE = Fill("visibility_by_file", _FILE_SOURCES)
#: The panel's columns under one Site or person (`visibility_by_thing`).
BY_THING = Fill(
    "visibility_by_thing",
    {kind: visibility_by_thing.SOURCES[kind] for kind in visibility_by_thing.THING_KINDS},
)
#: Every file's video codec, resolution and size, whole and per kind.
BY_MEASURE = Fill("visibility_by_measure", _MEASURE_SOURCES)
#: The folder column by subtree, whole, per kind, under each thing and of what each user viewed;
#: each file's orientation, its people's nationalities.
BY_COLUMN = Fill("visibility_by_column", _COLUMN_SOURCES)
#: The columns over the files carrying any person or username, and the rest of that set.
BY_LINK = Fill("visibility_by_link", visibility_by_link.SOURCES)
#: The folder column by name over the same files.
BY_LINK_PLACE = Fill("visibility_by_link_place", visibility_by_link.PLACE_SOURCES)
#: Photo Sets by name.
BY_SET_NAME = Fill("visibility_by_set_name", visibility_by_link.SET_NAME_SOURCES)
#: How each file came to be enriched.
BY_ENRICHED = Fill("visibility_by_enriched", visibility_by_link.ENRICHED_SOURCES)
#: The sets the version 40 step added.
BY_LINK_FILLS = (BY_LINK, BY_LINK_PLACE, BY_SET_NAME)
FILLS = (BY_MEDIA, BY_FILE, BY_THING, BY_MEASURE, BY_COLUMN, *BY_LINK_FILLS, BY_ENRICHED)
#: The sets a rename makes stale: each keeps counts by a name.
STALED_BY_A_NAME = (BY_COLUMN, BY_LINK_PLACE, BY_SET_NAME, BY_ENRICHED)

CREATE = BY_MEDIA.sql(_CREATE)
WHOLE = BY_MEDIA.sql(_WHOLE)
WHOLE_NOW = BY_MEDIA.sql(_WHOLE_NOW)
#: Whether the counts of each file's type and Sites hold every file.
FILE_WHOLE_NOW = BY_FILE.sql(_WHOLE_NOW)
#: Whether the counts under each Site and person hold every file.
THING_WHOLE_NOW = BY_THING.sql(_WHOLE_NOW)
#: Whether the counts of each file's measures hold every file.
MEASURE_WHOLE_NOW = BY_MEASURE.sql(_WHOLE_NOW)
#: Whether the counts of the fourth set hold every file.
COLUMN_WHOLE_NOW = BY_COLUMN.sql(_WHOLE_NOW)
_COLUMN_HELD = BY_COLUMN.sql(_HELD)
#: A trigger's statement: the fourth set made stale, in a write of any size.
COLUMN_STALED = BY_COLUMN.sql(_STALED)
_MEASURES_NAMED = ", ".join(f"'{kind}'" for kind in _MEASURE_SOURCES)
#: The measures at nothing held, for the step that moves a band's cut: no row of the cuts before is
#: left to be read, or taken from by a file still owed to the counts.
MEASURES_STARTED_OVER = (
    "DELETE FROM viewer_entity_counts WHERE user_id IN (SELECT id FROM users)"  # noqa: S608
    f" AND kind IN ({_MEASURES_NAMED})",
    f"DELETE FROM visibility_members WHERE kind IN ({_MEASURES_NAMED})",  # noqa: S608
    BY_MEASURE.sql("UPDATE <<MARKER>> SET upto = '', done = 0 WHERE id = 1"),
)
#: What a folder renamed, and a Photo Set renamed, makes stale.
FOLDER_STALED = (COLUMN_STALED, BY_LINK_PLACE.sql(_STALED))
SET_NAME_STALED = BY_SET_NAME.sql(_STALED)
_ANY_STALE_NOW = " UNION ALL ".join(fill.sql(_STALE_NOW) for fill in STALED_BY_A_NAME)
#: Whether each set of `visibility_by_link` holds every file.
LINK_WHOLE_NOW = BY_LINK.sql(_WHOLE_NOW)
LINK_PLACE_WHOLE_NOW = BY_LINK_PLACE.sql(_WHOLE_NOW)
SET_NAME_WHOLE_NOW = BY_SET_NAME.sql(_WHOLE_NOW)
ENRICHED_WHOLE_NOW = BY_ENRICHED.sql(_WHOLE_NOW)
#: What a word a file is enriched under changing or going makes stale.
ENRICHED_STALED = BY_ENRICHED.sql(_STALED)
_COLUMN_HOLDS = BY_COLUMN.sql(_HOLDS)


def _also_enriched() -> tuple[vt.Watched, ...]:
    """The tables the enriched kind reads beside the one it is kept on."""
    ways, first = visibility_by_link.WAYS, _KEPT_ON[visibility_by_link.ENRICHED][0]
    return tuple(ways[table].on for table in sorted(ways) if table != first)


def kinds() -> tuple[Counted, ...]:
    """Every kind of both sets, each over the files its counts hold so far."""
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


# --- the fill --------------------------------------------------------------------------------

#: The most files counted per write, and the first page's size: the background fill sizes each
#: page by what the last one held the writer for (`db_writer.PagePacer`), since a page of files
#: costs several times more in a library with more people and folders on each file.
FILL_PAGE = 2_000
FILL_FIRST_PAGE = 100

#: The pause while a share's counts are owed past its press: those files are folded first.
OWED_PAUSE_SECONDS = 1.0

#: Whether the counts are of another moment than the rows: some are owed, or a User is still being
#: filed or counted for the first time, whose pages would count again what is counted here.
UNSETTLED = (
    "SELECT 1 FROM visibility_refill UNION ALL SELECT 1 FROM visibility_filing UNION ALL "  # noqa: S608
    + visibility_settled.ANY_OWED
)

# The last file of the next page, in id order; NULL when nothing is left.
_NEXT_UPTO = "SELECT MAX(id) AS upto FROM (SELECT id FROM assets WHERE id > ? ORDER BY id LIMIT ?)"

# One kind's counts of the page's files, added to what the counts hold. Users first, so each file
# is a seek on the verdict's key.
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
    """The enriched kind over every way known now, and its fill with it."""
    visibility_by_link.ENRICHED_SOURCES[visibility_by_link.ENRICHED] = (
        visibility_by_link.enriched_source()
    )
    _FILLED[BY_ENRICHED.marker] = _fill_statements(BY_ENRICHED)
    return next(one for one in kinds() if one.kind == visibility_by_link.ENRICHED)


async def mark_unfilled(connection: Connection, fill: Fill = BY_MEDIA) -> None:
    """A step's first half, safe to run again: the set's marker, at nothing held unless a rebuild
    already made its counts whole (`BY_MEDIA` version 21, `BY_FILE` 23, `BY_THING` 25,
    `BY_MEASURE` 31, `BY_COLUMN` 34, `BY_LINK_FILLS` 40, `BY_ENRICHED` 41)."""
    await connection.execute(fill.sql(_CREATE))
    await connection.execute(fill.sql(_UNFILLED))


_EVERY_USER = "SELECT id FROM users ORDER BY id"
_DROPPED_FOR_ONE = "DELETE FROM viewer_entity_counts WHERE user_id = ? AND kind = ?"


async def restart_columns(connection: Connection) -> None:
    """The version 34 step's last half, safe to run again: unless a rebuild in the same upgrade
    made them whole, the fourth set made stale, so its rows are dropped and filled again behind
    the start. Its folder kinds counted a folder's own files before."""
    # nosemgrep: sift-no-string-built-sql (module constants filled with module constants)
    held = next(iter(await connection.execute_fetchall(_COLUMN_HELD)), None)
    if held is not None and held["done"]:
        return
    # nosemgrep: sift-no-string-built-sql (module constants filled with module constants)
    await connection.execute(COLUMN_STALED)


async def make_whole(connection: Connection) -> None:
    """Every set's marker at whole, for a rebuild that counts every file."""
    for fill in FILLS:
        await connection.execute(fill.sql(_CREATE))
        await connection.execute(fill.sql(_WHOLE))


async def fill_page(
    connection: Connection, limit: int = FILL_PAGE, fill: Fill = BY_MEDIA
) -> bool | None:
    """Count the next `limit` files of one set in this write. True when more is left, False when
    its counts are whole, None while this page waits for the counts to settle (`UNSETTLED`)."""
    held = next(iter(await connection.execute_fetchall(fill.sql(_HELD))), None)
    if held is None or held["done"]:
        return False
    if held["upto"] == STALE:
        # Its rows go first (`_drop_stale`): nothing is counted on top of them.
        return True
    # nosemgrep: sift-no-string-built-sql (module constants)
    if await connection.execute_fetchall(UNSETTLED):
        return None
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
    """The set's marker where its counts are not yet whole, else None."""
    if not await database.fetch_all(fill.sql(_HOLDS)):
        return None
    held = await database.fetch_one(fill.sql(_HELD))
    return None if held is None or held["done"] else held


async def fill_owed(database: Database) -> bool:
    """Asked by the start: whether any set's counts are short of whole. A library whose counts
    are whole starts no fill, so nothing behind the start reads the schema for it."""
    return any([await _short_of_whole(database, fill) is not None for fill in FILLS])


async def _drop_stale(database: Database, fill: Fill) -> None:
    """A stale set's rows dropped, a User and kind per write, then its fill started over. A write
    that finds the set stale no longer stops: another run finished the drop."""
    if not await database.fetch_all(fill.sql(_STALE_NOW)):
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
    """Each set's counts filled a page per write until whole, one run at a time. A stop leaves
    `upto` where the last write put it, and the next start goes on from there."""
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
        # Left where the last write put it: the next start goes on from there.
        log.exception("visibility.by_media_fill_stopped")


# --- a set made stale by a write, filled again behind it ------------------------------------------

_ASKED: weakref.WeakSet[Database] = weakref.WeakSet()
_FILLING: weakref.WeakKeyDictionary[Database, asyncio.Task[None]] = weakref.WeakKeyDictionary()
#: Off in a test that drives the fill itself.
RUN_FILLS = True
#: The name of the task that fills a stale set again.
FILL_TASK = "visibility.columns"


async def wake_columns(connection: Connection) -> None:
    """Before a write commits: where it left a set stale, its drop and fill start once the write
    has landed."""
    database = visibility_refill.database_of(connection)
    if database is None or not RUN_FILLS:
        return
    try:
        # nosemgrep: sift-no-string-built-sql (module constants filled with module constants)
        stale = await connection.execute_fetchall(_ANY_STALE_NOW)
    except OperationalError:
        # No such set: a write must never fail on this question.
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


before_commit(wake_columns)


# --- the fourth set held to a recount after start-up --------------------------------------------

# How many rows of one kind the facts give and the counts lack, or the other way round. No row while
# the counts are `UNSETTLED`: asked in the same read, so a write that lands meanwhile is no fault.
_APART = (
    "SELECT (SELECT COALESCE(SUM(ABS(one.apart)), 0) FROM (SELECT SUM(side) AS apart FROM ("  # noqa: S608
    "SELECT 1 AS side, user_id, object_id, permitted, concealed FROM (<<ROWS>>)"
    " UNION ALL SELECT -1, user_id, object_id, permitted, concealed FROM viewer_entity_counts"
    " WHERE kind = :kind) GROUP BY user_id, object_id, permitted, concealed) one) AS apart"
    " WHERE NOT EXISTS (" + UNSETTLED + ")"
)


async def columns_whole(database: Database) -> bool:
    """Asked by the start: whether the fourth set's counts hold every file, so there is a recount
    to hold them to."""
    return await _short_of_whole(database, BY_COLUMN) is None and bool(
        # nosemgrep: sift-no-string-built-sql (module constants)
        await database.fetch_all(_COLUMN_HOLDS)
    )


async def _rows_apart(database: Database, one: Counted) -> int:
    """The rows of one kind out of step with a recount, asked once the counts are settled."""
    from sift.kernel.access.visibility_kinds import _every_kind_joined
    from sift.kernel.access.visibility_tables import _ENTITY_COUNT_ROWS_ONE

    rows = vt._filled(_every_kind_joined(_ENTITY_COUNT_ROWS_ONE, [one]), SCOPE="")
    asked = vt._filled(_APART, ROWS=rows)
    while True:
        # nosemgrep: sift-no-string-built-sql (module constants filled with module constants)
        found = await database.sweep_all(
            asked, {"kind": one.kind}, what="the Filter panel's counts"
        )
        if found:
            return int(found[0]["apart"])
        await asyncio.sleep(OWED_PAUSE_SECONDS)


async def check_columns(database: Database) -> None:
    """After start-up, off the writer: the fourth set's counts against a recount from the facts, a
    kind a read. A kind out of step makes the set stale: its counts are dropped and filled again,
    and no column reads them meanwhile."""
    from sift.kernel.access.visibility_kinds import counted

    began = time.monotonic()
    longest = 0.0
    for one in [one for one in counted() if one.kind in BY_COLUMN_KINDS]:
        asked = time.monotonic()
        differing = await _rows_apart(database, one)
        longest = max(longest, time.monotonic() - asked)
        if differing:
            log.warning("visibility.by_column_out_of_step", kind=one.kind, rows=differing)
            break
    else:
        ms = round((time.monotonic() - began) * 1000)
        log.info("visibility.by_column_checked", ms=ms, longest_ms=round(longest * 1000))
        return
    async with database.write() as connection:
        # nosemgrep: sift-no-string-built-sql (module constants filled with module constants)
        await connection.execute(COLUMN_STALED)
    await fill_in_background(database)
