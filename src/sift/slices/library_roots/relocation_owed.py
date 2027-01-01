# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Iterator, Sequence
from pathlib import Path

from sift.kernel.content.library import LibraryStore
from sift.kernel.content.relocation import NewTimes
from sift.kernel.db import Connection, Database, Row
from sift.kernel.db_writer import PagePacer, timed_writes
from sift.slices.library_roots.relocation_check import FolderCheck

FIRST_PAGE = 200
MOST_PAGE = 5_000

NANOSECONDS = 1_000_000_000

_OWE = """
INSERT INTO library_root_moves_owed
  (change_id, root_id, kind, rel_path, size_bytes, mtime_ns, seen, waiting_id, position)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
"""
_OWED_PAGE = """
SELECT rowid AS seq, change_id, kind, rel_path, size_bytes, mtime_ns, seen, waiting_id, position
  FROM library_root_moves_owed WHERE root_id = ? ORDER BY rowid LIMIT ?
"""
_NEWEST_CHANGE = (
    "SELECT id FROM library_root_moves WHERE root_id = ? ORDER BY moved_at DESC, rowid DESC LIMIT 1"
)
_PAID = "DELETE FROM library_root_moves_owed WHERE root_id = ? AND rowid <= ?"

_ARCHIVE_TIME = (
    "UPDATE scan_archives SET mtime_ns = ? WHERE root_id = ? AND rel_path = ? AND size_bytes = ?"
)
_REFUSED_TIME = (
    "UPDATE scan_rejections SET mtime_ns = ? WHERE root_id = ? AND rel_path = ? AND size_bytes = ?"
)
_HAS_WAITING = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'stash_waiting_files'"
_WAITING = "SELECT waiting_id, position, here FROM stash_waiting_files WHERE here IS NOT NULL"
_WAITING_HERE = "UPDATE stash_waiting_files SET here = ? WHERE waiting_id = ? AND position = ?"

_LOCKS: dict[str, asyncio.Lock] = {}


def under(start: Path, path: Path) -> Path | None:
    wanted = [os.path.normcase(part) for part in start.parts]
    parts = path.parts
    if [os.path.normcase(part) for part in parts[: len(wanted)]] != wanted:
        return None
    return Path(*parts[len(wanted) :])


@contextlib.asynccontextmanager
async def holding(root_ids: Iterable[str]) -> AsyncIterator[None]:
    async with contextlib.AsyncExitStack() as stack:
        for root_id in sorted(set(root_ids)):
            await stack.enter_async_context(_LOCKS.setdefault(root_id, asyncio.Lock()))
        yield


def owed_for(change_id: str, folder: FolderCheck) -> Iterator[tuple[object, ...]]:
    for rel_path, (size, mtime_ns) in folder.seen.items():
        kind = "archive" if rel_path in folder.archives else "file"
        yield (change_id, folder.root_id, kind, rel_path, size, mtime_ns, None, None, None)
    for rel_path, seen in folder.folder_times.items():
        yield (change_id, folder.root_id, "folder", rel_path, None, None, seen, None, None)


async def waiting_owed(
    database: Database, change_id: str, moves: Sequence[tuple[str, Path, Path]]
) -> list[tuple[object, ...]]:
    owed: list[tuple[object, ...]] = []
    has_table = bool(await database.fetch_all(_HAS_WAITING))
    for row in await database.fetch_all(_WAITING) if has_table else []:
        here = Path(str(row["here"]))
        for root_id, old, new in moves:
            below = under(old, here)
            if below is not None:
                now = str(new / below)
                where = (now, None, None, None, row["waiting_id"], row["position"])
                owed.append((change_id, root_id, "waiting", *where))
                break
    return owed


async def write_down(database: Database, rows: Sequence[tuple[object, ...]]) -> None:
    pacer = PagePacer(FIRST_PAGE, most=MOST_PAGE)
    at = 0
    while at < len(rows):
        page = rows[at : at + pacer.size]
        async with database.write() as connection:
            began = time.monotonic()
            await connection.executemany(_OWE, page)
        at += len(page)
        pacer.held((time.monotonic() - began) * 1000)
        await asyncio.sleep(pacer.pause)


async def settle(database: Database, library: LibraryStore, root_ids: Iterable[str]) -> int:
    paid = 0
    for root_id in root_ids:
        async with holding([root_id]):
            paid += await settle_held(database, library, root_id)
    return paid


async def settle_held(database: Database, library: LibraryStore, root_id: str) -> int:
    rows = await database.fetch_all(_OWED_PAGE, (root_id, FIRST_PAGE))
    if not rows:
        return 0
    newest = await database.fetch_all(_NEWEST_CHANGE, (root_id,))
    claimed = str(newest[0]["id"]) if newest else None
    pacer = PagePacer(FIRST_PAGE, most=MOST_PAGE)
    paid = 0
    while rows:
        page = [row for row in rows if row["change_id"] == claimed]
        with timed_writes() as held:
            await library.write_times(
                _times(root_id, page), inside=_taking_out(root_id, page, int(rows[-1]["seq"]))
            )
        pacer.held(held.ms)
        paid += len(page)
        await asyncio.sleep(pacer.pause)
        rows = await database.fetch_all(_OWED_PAGE, (root_id, pacer.size))
    return paid


def _times(root_id: str, page: Sequence[Row]) -> NewTimes:
    def of(kind: str) -> list[Row]:
        return [row for row in page if row["kind"] == kind]

    return NewTimes(
        root_id=root_id,
        files=[
            (str(row["rel_path"]), int(row["size_bytes"]), int(row["mtime_ns"]) // NANOSECONDS)
            for row in of("file")
        ],
        archives=[
            (str(row["rel_path"]), int(row["mtime_ns"]) // NANOSECONDS) for row in of("archive")
        ],
        folders=[(str(row["rel_path"]), row["seen"]) for row in of("folder")],
    )


def _taking_out(
    root_id: str, page: Sequence[Row], last: int
) -> Callable[[Connection], Awaitable[None]]:

    def memory(kind: str) -> list[tuple[int, str, str, int]]:
        return [
            (int(row["mtime_ns"]), root_id, str(row["rel_path"]), int(row["size_bytes"]))
            for row in page
            if row["kind"] == kind
        ]

    async def take_out(connection: Connection) -> None:
        await connection.executemany(_ARCHIVE_TIME, memory("archive"))
        await connection.executemany(_REFUSED_TIME, memory("file"))
        waiting = [
            (str(row["rel_path"]), str(row["waiting_id"]), int(row["position"]))
            for row in page
            if row["kind"] == "waiting"
        ]
        if waiting:
            await connection.executemany(_WAITING_HERE, waiting)
        await connection.execute(_PAID, (root_id, last))

    return take_out
