# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a large loss still owes the counts, added up by thing.

The files owed are read a batch at a time on a reader and added up (`read_batch`), and a short
write keeps the sums in place of the files (`write_batch`). A read of a count then takes off one
row a thing, and not every file owed (`visibility_due`). Once no file is left to add up, the sums
move into the counts a page a write (`move_page`). The library total of a reader named in
`visibility_owing` is never owed, so it is added up for the others alone.

A batch is thrown away where another write took one of its files meanwhile. Files somebody is newly
shown (a share) are added up in batches of their own, whose sums go straight into the counts as a
fold's do: so a kept sum never adds a file, and every thing with one has its row of counts.
"""

from __future__ import annotations

import functools
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from sift.kernel.access import visibility_tables as vt
from sift.kernel.access.visibility_newest import _ID_FROM, _ORDER, COLUMNS
from sift.kernel.audience import Audience

if TYPE_CHECKING:
    from sift.kernel.access.visibility_kinds import Counted
    from sift.kernel.db import Connection, Database, Row

THINGS: Final = "visibility_summed_things"
PAIRS: Final = "visibility_summed_pairs"
LIBRARY: Final = "visibility_summed_library"

TABLES: Final = (
    """
CREATE TABLE IF NOT EXISTS visibility_summed_things (
  user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind            TEXT NOT NULL,
  object_id       TEXT NOT NULL,
  permitted       INTEGER NOT NULL,
  concealed       INTEGER NOT NULL,
  permitted_bytes INTEGER NOT NULL,
  concealed_bytes INTEGER NOT NULL,
  permitted_ms    INTEGER NOT NULL,
  concealed_ms    INTEGER NOT NULL,
  PRIMARY KEY (user_id, kind, object_id)
) WITHOUT ROWID
""",
    """
CREATE TABLE IF NOT EXISTS visibility_summed_pairs (
  user_id   TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind_a    TEXT NOT NULL,
  id_a      TEXT NOT NULL,
  kind_b    TEXT NOT NULL,
  id_b      TEXT NOT NULL,
  permitted INTEGER NOT NULL,
  concealed INTEGER NOT NULL,
  PRIMARY KEY (user_id, kind_a, id_a, kind_b, id_b)
) WITHOUT ROWID
""",
    "CREATE INDEX IF NOT EXISTS ix_visibility_summed_pairs_b"
    " ON visibility_summed_pairs(user_id, kind_b, id_b)",
    """
CREATE TABLE IF NOT EXISTS visibility_summed_library (
  user_id         TEXT NOT NULL PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  permitted       INTEGER NOT NULL,
  concealed       INTEGER NOT NULL,
  permitted_bytes INTEGER NOT NULL,
  concealed_bytes INTEGER NOT NULL
) WITHOUT ROWID
""",
)
_EACH: Final = (THINGS, PAIRS, LIBRARY)
# nosemgrep: sift-no-string-built-sql (module constants)
CLEARED: Final = tuple(f"DELETE FROM {table}" for table in _EACH)  # noqa: S608
#: A User whose counts start again owes none of these.
DROPPED_FOR: Final = tuple(f"{one} WHERE user_id = NEW.user_id" for one in CLEARED)
#: Whether any sum is still to be moved into the counts.
ANY: Final = " UNION ALL ".join(f"SELECT 1 FROM {table}" for table in _EACH)  # noqa: S608
#: `{user}` has a sum left.
LEFT_FOR: Final = " OR ".join(
    f"EXISTS (SELECT 1 FROM {table} s WHERE s.user_id = {{user}})"  # noqa: S608
    for table in _EACH
)

#: The table of kept counts each table of sums belongs to, its key, and what it holds.
_NUMBERS: Final = (
    "permitted",
    "concealed",
    "permitted_bytes",
    "concealed_bytes",
    "permitted_ms",
    "concealed_ms",
)
_OF: Final = {
    "viewer_entity_counts": (THINGS, ("user_id", "kind", "object_id"), _NUMBERS),
    "viewer_pair_counts": (
        PAIRS,
        ("user_id", "kind_a", "id_a", "kind_b", "id_b"),
        _NUMBERS[:2],
    ),
    "viewer_stats": (LIBRARY, ("user_id",), _NUMBERS[:4]),
}


def emptied(counts: str, same: str) -> str:
    """The sum of a row of counts that reached nought, dropped with it. No file is held under the
    row then, so the two cancel out: kept, the sum would be taken off the thing's next row."""
    return f"DELETE FROM {_OF[counts][0]} WHERE {same}"  # noqa: S608


# --- a batch ------------------------------------------------------------------------------------

#: The least pairs owed worth adding up: fewer are folded.
SUMMED_FROM = 1_000
#: The most files in one batch.
BATCH = 5_000
FIRST_BATCH = 500
#: What a batch's write aims to hold the writer for, and its read to last.
HOLD_MS = 100.0
LOOK_MS = 1_000.0
#: The same of a batch of files gained, whose write moves the counts themselves.
GAINED_HOLD_MS = 50.0
#: Batches thrown away in a row before the fold takes its turn, and the pages it then runs.
THROWN_AWAY = 3
FOLDS_BETWEEN = 8

MANY_OWED = (
    "SELECT 1 WHERE (SELECT COUNT(*) FROM (SELECT 1 FROM visibility_owed WHERE owed = 1"
    " LIMIT :from)) >= :from"
)

_BATCH: Final = "temp.visibility_summing"
# On the connection's own side: a reader's copy goes with its transaction, the writer's is emptied.
_CREATE_BATCH = (
    "CREATE TEMP TABLE IF NOT EXISTS visibility_summing (asset_id TEXT NOT NULL,"
    " user_id TEXT NOT NULL, was INTEGER, now INTEGER, dn INTEGER NOT NULL,"
    " dc INTEGER NOT NULL, size INTEGER NOT NULL, time INTEGER NOT NULL, added INTEGER NOT NULL,"
    " PRIMARY KEY (asset_id, user_id)) WITHOUT ROWID"
)
_WAITS = (
    "EXISTS (SELECT 1 FROM visibility_members m WHERE m.asset_id = {file})"
    " OR EXISTS (SELECT 1 FROM visibility_move_files w WHERE w.asset_id = {file})"
)
# Whole files, none read before it changed or waiting on a move.
_FILL = (
    "INSERT INTO temp.visibility_summing (asset_id, user_id, was, now, dn, dc, size, time, added)"  # noqa: S608
    " SELECT o.asset_id, o.user_id, o.concealed, v.concealed,"
    " (v.asset_id IS NOT NULL) - (o.concealed IS NOT NULL),"
    " COALESCE(v.concealed, 0) - COALESCE(o.concealed, 0), COALESCE(a.size_bytes, 0),"
    " COALESCE(a.duration_ms, 0), a.added_at FROM (SELECT f.asset_id FROM visibility_owed f"
    " WHERE f.owed = 1 AND NOT (" + _WAITS.format(file="f.asset_id") + ")"
    " GROUP BY f.asset_id<<HAVING>> LIMIT ?) f"
    " CROSS JOIN visibility_owed o ON o.asset_id = f.asset_id"
    " LEFT JOIN viewer_assets v ON v.user_id = o.user_id AND v.asset_id = o.asset_id"
    " CROSS JOIN assets a ON a.id = o.asset_id"
)
# Those no pair of which is without an answer, or any.
_FILL_LOST = _FILL.replace("<<HAVING>>", " HAVING COUNT(f.concealed) = COUNT(*)")
_FILL_ANY = _FILL.replace("<<HAVING>>", "")
_LISTED = (
    "SELECT asset_id, user_id, was, now, dn, dc, size, time, added FROM temp.visibility_summing"
)
_KEEP_BATCH = (
    "INSERT INTO temp.visibility_summing (asset_id, user_id, was, now, dn, dc, size, time, added)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_CLEAR_BATCH = "DELETE FROM temp.visibility_summing"
# The pairs still owed as they were when the batch was read, of files with the same import time.
_STILL_OWED = (
    "SELECT COUNT(*) FROM temp.visibility_summing b CROSS JOIN visibility_owed o"
    " ON o.asset_id = b.asset_id AND o.user_id = b.user_id AND o.owed = 1 AND o.concealed IS b.was"
    " CROSS JOIN assets a ON a.id = b.asset_id AND a.added_at = b.added"
)
# And with the answer they had, no member changed since: nobody is named for a file gained, so one
# taken back meanwhile and counted would read as still theirs. Nor of anybody whose files are being
# counted from the first: that count takes them.
_STILL_GAINED = (
    _STILL_OWED  # noqa: S608
    + " LEFT JOIN viewer_assets v ON v.user_id = b.user_id AND v.asset_id = b.asset_id"
    " WHERE v.concealed IS b.now AND NOT (" + _WAITS.format(file="b.asset_id") + ")"
    " AND NOT EXISTS (SELECT 1 FROM visibility_refill r WHERE r.user_id = b.user_id)"
)
_LET_GO = (
    "DELETE FROM visibility_owed WHERE (asset_id, user_id) IN ("  # noqa: S608
    "SELECT b.asset_id, b.user_id FROM temp.visibility_summing b LEFT JOIN viewer_assets v"
    " ON v.user_id = b.user_id AND v.asset_id = b.asset_id WHERE v.concealed IS b.now"
    " AND NOT (" + _WAITS.format(file="b.asset_id") + "))"
)
# One answered again since, or read before it changed: owed from what the sums now hold.
_OWED_FROM_HERE = (
    "UPDATE visibility_owed SET concealed = b.now FROM temp.visibility_summing b"
    " WHERE visibility_owed.asset_id = b.asset_id AND visibility_owed.user_id = b.user_id"
)


# A folder's newest that a batch lets go of, and one a file shown again is newer than.
_WENT = (
    "SELECT c.user_id, c.object_id FROM viewer_entity_counts c WHERE c.kind = 'folder'"
    " AND c.{column} IN (SELECT asset_id FROM temp.visibility_summing) AND EXISTS (SELECT 1"
    " FROM temp.visibility_summing b WHERE b.asset_id = c.{column} AND b.user_id = c.user_id"
    " AND {gone})"
)
_CAME = (
    "SELECT DISTINCT b.user_id, an.ancestor_id FROM temp.visibility_summing b"  # noqa: S608
    " CROSS JOIN assets a ON a.id = b.asset_id"
    " CROSS JOIN asset_locations l ON l.asset_id = b.asset_id"
    " CROSS JOIN folder_ancestry an ON an.folder_id = l.folder_id"
    " CROSS JOIN viewer_entity_counts c ON c.user_id = b.user_id AND c.kind = 'folder'"
    " AND c.object_id = an.ancestor_id LEFT JOIN assets h ON h.id = c.newest_shown"
    " WHERE b.was = 1 AND b.now = 0 AND c.newest_shown IS NOT ''"
    f" AND (h.id IS NULL OR {_ORDER.format(file='a')} > {_ORDER.format(file='h')})"
)
_FOLDERS: Final = {
    "newest": (_WENT.format(column="newest", gone="b.now IS NULL"),),
    "newest_shown": (_WENT.format(column="newest_shown", gone="b.now IS NOT 0"), _CAME),
}
# The newest file of a folder that a batch shows somebody, taken as a fold takes it.
_BEST = (
    "SELECT b.user_id, an.ancestor_id, MAX(<<ORDER>>) FROM temp.visibility_summing b"
    " CROSS JOIN assets a ON a.id = b.asset_id"
    " CROSS JOIN asset_locations l ON l.asset_id = b.asset_id"
    " CROSS JOIN folder_ancestry an ON an.folder_id = l.folder_id"
    " WHERE b.now IS NOT NULL AND b.now IS NOT b.was<<HELD>> GROUP BY 1, 2"
).replace("<<ORDER>>", _ORDER.format(file="a"))
_NEWEST: Final = {
    "newest": _BEST.replace("<<HELD>>", ""),
    "newest_shown": _BEST.replace("<<HELD>>", " AND b.now = 0"),
}
_NEWER: Final = {
    column: f"UPDATE viewer_entity_counts SET {column} = substr(:best, {_ID_FROM})"  # noqa: S608
    f" WHERE user_id = :user AND kind = 'folder' AND object_id = :folder AND {column} IS NOT ''"
    f" AND ({column} IS NULL OR :best > (SELECT {_ORDER.format(file='h')} FROM assets h"
    f" WHERE h.id = viewer_entity_counts.{column}))"
    for column in COLUMNS
}
_TO_BE_FOUND: Final = {
    column: f"UPDATE viewer_entity_counts SET {column} = ''"  # noqa: S608
    " WHERE user_id = ? AND kind = 'folder' AND object_id = ?"
    for column in COLUMNS
}


_COUNTS_MOVED_ONLY = "SUM(d.dn) != 0 OR SUM(d.dc) != 0"
_BYTES_MOVED = _COUNTS_MOVED_ONLY + " OR SUM(d.dn * d.size) != 0 OR SUM(d.dc * d.size) != 0"
_SUMS_MOVED = _BYTES_MOVED + " OR SUM(d.dn * d.time) != 0 OR SUM(d.dc * d.time) != 0"
# A kind that sums no size moves by its counts alone.
_COUNTS_ONLY = {"B": "0", "CB": "0", "MS": "0", "CMS": "0"}
_SIZES = {
    "B": "SUM(d.dn * d.size)",
    "CB": "SUM(d.dc * d.size)",
    "MS": "SUM(d.dn * d.time)",
    "CMS": "SUM(d.dc * d.time)",
}
_KIND_SUMMED = (
    " SELECT d.user_id, '<<KIND>>', d.object_id, SUM(d.dn), SUM(d.dc), <<B>>, <<CB>>, <<MS>>,"
    " <<CMS>> FROM (SELECT <<DISTINCT>>d.user_id, d.asset_id, d.dn, d.dc, d.size, d.time,"
    " m.<<COLUMN>> AS object_id FROM <<ANSWER_MOVED>> d CROSS JOIN <<SOURCE>> m"
    " ON m.asset_id = d.asset_id) d WHERE 1 = 1"
    " GROUP BY d.user_id, d.object_id HAVING <<SUMS_MOVED>>"
)
_PAIR_SUMMED = (
    " SELECT d.user_id, '<<KIND_A>>', ma.<<COLUMN_A>>, '<<KIND_B>>', mb.<<COLUMN_B>>,"
    " SUM(d.dn), SUM(d.dc)"
    " FROM <<ANSWER_MOVED>> d CROSS JOIN <<TABLE_A>> ma ON ma.asset_id = d.asset_id"
    " CROSS JOIN <<TABLE_B>> mb ON mb.asset_id = d.asset_id"
    " WHERE 1 = 1 GROUP BY d.user_id, ma.<<COLUMN_A>>, mb.<<COLUMN_B>>"
    " HAVING SUM(d.dn) != 0 OR SUM(d.dc) != 0"
)
_FILE_SUMMED = (
    " SELECT d.user_id, SUM(d.dn), SUM(d.dc), SUM(d.dn * d.size), SUM(d.dc * d.size)"
    " FROM <<ANSWER_MOVED>> d WHERE 1 = 1"
    " GROUP BY d.user_id HAVING <<SUMS_MOVED>>"
)


def answers_summed(
    kinds: Sequence[Counted],
    pairs: Sequence[tuple[Counted, Counted]],
    moved: str,
    *,
    file: bool = True,
) -> list[tuple[str, str]]:
    """Per kind, pair and the totals (not with `file` False): the table of counts, and what each
    pair's answer in `moved` adds to it."""
    made = []
    for one in kinds:
        made.append(
            vt._filled(
                _KIND_SUMMED,
                ANSWER_MOVED=moved,
                SUMS_MOVED=_SUMS_MOVED if one.sized else _COUNTS_MOVED_ONLY,
                DISTINCT="DISTINCT " if one.distinct else "",
                KIND=one.kind,
                COLUMN=one.column,
                SOURCE=one.source,
                **(_SIZES if one.sized else _COUNTS_ONLY),
            )
        )
    for a, b in pairs:
        made.append(
            vt._filled(
                _PAIR_SUMMED,
                ANSWER_MOVED=moved,
                KIND_A=a.kind,
                COLUMN_A=a.column,
                TABLE_A=a.source,
                KIND_B=b.kind,
                COLUMN_B=b.column,
                TABLE_B=b.source,
            )
        )
    if file:
        made.append(vt._filled(_FILE_SUMMED, ANSWER_MOVED=moved, SUMS_MOVED=_BYTES_MOVED))
    tables = ["viewer_entity_counts"] * len(kinds) + ["viewer_pair_counts"] * len(pairs)
    return list(zip([*tables, *["viewer_stats"] * file], made, strict=True))


@functools.cache
def _reads(kinds: tuple[Counted, ...]) -> dict[str, tuple[str, ...]]:
    """What adds a batch up, by the table of counts it is owed to."""
    from sift.kernel.access.visibility_kinds import PAIRED

    by_kind = {one.kind: one for one in kinds}
    pairs = [(by_kind[a], by_kind[b]) for a, b in PAIRED]
    found: dict[str, list[str]] = {table: [] for table in _OF}
    for table, text in answers_summed(kinds, pairs, _BATCH):
        found[table].append(text)
    return {table: tuple(texts) for table, texts in found.items()}


def _added(table: str, counts: str) -> str:
    _sums, key, numbers = _OF[counts]
    names = (*key, *numbers)
    return (
        f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})"  # noqa: S608
        f" ON CONFLICT ({', '.join(key)}) DO UPDATE SET "
        + ", ".join(f"{one} = {one} + excluded.{one}" for one in numbers)
    )


_NAMED: Final = "SELECT user_id FROM visibility_owing"
_ADDED: Final = {counts: _added(of[0], counts) for counts, of in _OF.items()}
_COUNTED: Final = {counts: _added(counts, counts) for counts in _OF}


@dataclass(frozen=True)
class Batch:
    """The pairs read, what each table of sums gains, and the folders whose newest file one was.
    `gained`: somebody is newly shown one, and `newest` is each folder's newest of those."""

    pairs: Sequence[Row]
    sums: dict[str, list[Row]]
    folders: dict[str, list[Row]]
    ms: float
    gained: bool = False
    newest: dict[str, list[Row]] = field(default_factory=dict)

    @property
    def theirs(self) -> Audience:
        """Whose counts it moves."""
        return Audience.of(self.pairs)


#: The files folded since each batch under way began to be read: one owed again meanwhile would
#: look as it did, its members others.
_FOLDED: Final[list[set[str]]] = []
_FOLDING = "SELECT DISTINCT asset_id FROM visibility_owed WHERE owed = 0"


async def folding(connection: Connection) -> None:
    """Before a write folds the files it touched: they are in no batch any more."""
    if _FOLDED:
        files = {str(row[0]) for row in await connection.execute_fetchall(_FOLDING)}
        for one in _FOLDED:
            one |= files


@contextmanager
def reading() -> Iterator[set[str]]:
    """Held from before a batch is read until it is written: the files folded meanwhile."""
    folded: set[str] = set()
    _FOLDED.append(folded)
    try:
        yield folded
    finally:
        # By identity: two sets that hold the same files are equal.
        _FOLDED[:] = [one for one in _FOLDED if one is not folded]


async def read_batch(database: Database, limit: int, gained_limit: int = 0) -> Batch | None:
    """The next `limit` files owed, those only lost first, added up from one picture of the library;
    None where none can be. `gained_limit`: the most of files somebody gains, where it is another.
    Only the reader's own temporary table is written, and rolled back."""
    from sift.kernel.access.visibility_kinds import counted

    began = time.monotonic()
    async with database.read() as connection:
        await connection.execute(_CREATE_BATCH)
        try:
            gained = False
            # nosemgrep: sift-no-string-built-sql (module constants)
            await connection.execute(_FILL_LOST, (limit,))
            pairs = list(await connection.execute_fetchall(_LISTED))
            if not pairs:
                gained = True
                # nosemgrep: sift-no-string-built-sql (module constants)
                await connection.execute(_FILL_ANY, (gained_limit or limit,))
                pairs = list(await connection.execute_fetchall(_LISTED))
            if not pairs:
                return None
            sums: dict[str, list[Row]] = {}
            for table, texts in _reads(counted()).items():
                rows = sums.setdefault(table, [])
                for text in texts:
                    # nosemgrep: sift-no-string-built-sql (module constants)
                    rows += await connection.execute_fetchall(text)
            folders: dict[str, list[Row]] = {}
            for column, texts in _FOLDERS.items():
                rows = folders.setdefault(column, [])
                for text in texts:
                    # nosemgrep: sift-no-string-built-sql (module constants)
                    rows += await connection.execute_fetchall(text)
            newest = {
                # nosemgrep: sift-no-string-built-sql (module constants)
                column: list(await connection.execute_fetchall(text))
                for column, text in (_NEWEST.items() if gained else ())
            }
        finally:
            await connection.rollback()
    ms = (time.monotonic() - began) * 1000
    return Batch(pairs, sums, folders, ms, gained, newest)


async def write_batch(connection: Connection, batch: Batch, folded: set[str]) -> bool:
    """The sums kept and the files let go, or nothing where another write took one of them. A
    folder is marked in the write that lets go of its newest file, so none keeps a hidden one. The
    sums of files gained go into the counts themselves: a thing may have no row of them yet."""
    from sift.kernel.access import visibility_owing

    if folded and any(str(pair["asset_id"]) in folded for pair in batch.pairs):
        return False
    await connection.execute(_CREATE_BATCH)
    await connection.execute(_CLEAR_BATCH)
    await connection.executemany(_KEEP_BATCH, batch.pairs)
    # nosemgrep: sift-no-string-built-sql (module constants)
    there = list(await connection.execute_fetchall(_STILL_GAINED if batch.gained else _STILL_OWED))
    if there[0][0] == len(batch.pairs):
        named = {str(row[0]) for row in await connection.execute_fetchall(_NAMED)}
        added = _COUNTED if batch.gained else _ADDED
        for counts, rows in batch.sums.items():
            if counts == "viewer_stats":
                rows = [row for row in rows if str(row["user_id"]) not in named]
            await connection.executemany(added[counts], rows)
        for column, rows in batch.folders.items():
            await connection.executemany(_TO_BE_FOUND[column], rows)
        for column, rows in batch.newest.items():
            named_by = [{"user": row[0], "folder": row[1], "best": row[2]} for row in rows]
            await connection.executemany(_NEWER[column], named_by)
        # nosemgrep: sift-no-string-built-sql (module constants)
        await connection.execute(_LET_GO)
        await connection.execute(_OWED_FROM_HERE)
        if batch.gained:
            await connection.execute(visibility_owing.PAID)
    await connection.execute(_CLEAR_BATCH)
    return bool(there[0][0] == len(batch.pairs))


# --- the sums moved into the counts ---------------------------------------------------------------

#: The most sums one write moves.
MOVE_PAGE = 1_000


def _moving(counts: str) -> tuple[str, str, str, str]:
    """The key a page ends at, whose sums it moves, the counts moved by them, and them let go. By
    the key and not by how many: a row emptied takes its sum with it."""
    table, key, numbers = _OF[counts]
    listed, asked = ", ".join(key), ", ".join("?" * len(key))
    page = f"({listed}) <= ({asked})"
    # nosemgrep: sift-no-string-built-sql (module constants)
    return (
        f"SELECT {listed} FROM {table} ORDER BY {listed} LIMIT 1 OFFSET ?",  # noqa: S608
        f"SELECT DISTINCT user_id FROM {table} WHERE {page}",  # noqa: S608
        f"UPDATE {counts} SET "  # noqa: S608
        + ", ".join(f"{one} = {counts}.{one} + s.{one}" for one in numbers)
        # The limit keeps the page a table of its own: led by the counts, each would be read.
        + f" FROM (SELECT * FROM {table} WHERE {page} LIMIT -1 OFFSET 0) s WHERE "  # noqa: S608
        + " AND ".join(f"{counts}.{one} = s.{one}" for one in key),
        f"DELETE FROM {table} WHERE {page}",  # noqa: S608
    )


_MOVING: Final = {counts: _moving(counts) for counts in _OF}
_LAST: Final = {
    counts: f"SELECT {', '.join(key)} FROM {table}"  # noqa: S608
    f" ORDER BY {', '.join(one + ' DESC' for one in key)} LIMIT 1"
    for counts, (table, key, _numbers) in _OF.items()
}


async def move_page(connection: Connection, limit: int = MOVE_PAGE) -> Audience:
    """Up to `limit` sums of one table moved into the counts, and whose they were. A reader with
    none left, and no file owed, is read from their counts alone again."""
    from sift.kernel.access import visibility_owing

    for counts, (ends, whose, moved, gone) in _MOVING.items():
        # nosemgrep: sift-no-string-built-sql (module constants)
        end = list(await connection.execute_fetchall(ends, (limit - 1,)))
        # nosemgrep: sift-no-string-built-sql (module constants)
        end = end or list(await connection.execute_fetchall(_LAST[counts]))
        if not end:
            continue
        upto = tuple(end[0])
        # nosemgrep: sift-no-string-built-sql (module constants)
        users = Audience.of(await connection.execute_fetchall(whose, upto))
        # nosemgrep: sift-no-string-built-sql (module constants)
        await connection.execute(moved, upto)
        # nosemgrep: sift-no-string-built-sql (module constants)
        await connection.execute(gone, upto)
        await connection.execute(visibility_owing.PAID)
        return users
    return Audience.of([])
