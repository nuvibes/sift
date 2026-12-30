# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a move would hold the writer for is done before it, a page a write, and it is recorded after:
the files it takes from Users taken, and the files earlier moves left waiting read where it cannot
wait beside them.

Its own write takes whatever a User still has of the files it moves, whoever makes it
(`visibility_moving`); for several Users of a large Site that alone holds the writer for a second.
So a press goes through `withdrawn_first`: the files are filed again for those Users before the
first is taken, so a stop, or a move that is not made after all, gives them back in pages. A User
sees less from the first page on, never more, and their screens are told once, by the last page.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from sift.kernel.access import (
    viewer_leftover,
    visibility_moving,
    visibility_owing,
    visibility_refill,
)
from sift.kernel.access import visibility_tables as vt
from sift.kernel.audience import Audience
from sift.kernel.changes import (
    About,
    announce_now,
    announce_taken,
    answers_moved,
    told_whole,
)
from sift.kernel.db_writer import (
    PRESS_FIRST_PAGE,
    PRESS_HOLD_TARGET_MS,
    PRESS_MOST_PAGE,
    PagePacer,
)
from sift.kernel.log import get_logger

if TYPE_CHECKING:
    from sift.kernel.db import Database, Row

log = get_logger("sift.kernel.access.visibility")

SITE, FOLDER = visibility_moving.SITE, visibility_moving.FOLDER

#: The files whose pairs the move's own write is left to take: fewer hold it well inside its budget.
TAKEN_IN_PLACE = 1_000
#: The pairs of a file and a User the first page takes, before any was measured, and the most
#: files one takes.
FIRST_PAIRS = 4_000
MOST_PAGE = 10_000

_PARENT = {
    SITE: "SELECT parent_id AS was FROM sites WHERE id = :id",
    FOLDER: "SELECT parent_id AS was FROM folders WHERE id = :id",
}
_STEP_ROW = re.compile(r"\bNEW\.(id|was|now|kept)\b")


def _bound(text: str) -> str:
    """A step's expression with its row's values bound by name."""
    return _STEP_ROW.sub(r":\1", text)


def _reads(kind: str) -> tuple[str, str, str]:
    """Whom a move tells, the files it takes from any of them, and the filing kept for each."""
    reads = visibility_moving.told_of(kind)
    whom = f"SELECT user_id FROM ({reads.told}) WHERE {reads.quiet}"  # noqa: S608
    files = (
        f"SELECT DISTINCT f.asset_id FROM ({reads.files}) f WHERE EXISTS"  # noqa: S608
        " (SELECT 1 FROM json_each(:users) u CROSS JOIN viewer_assets v"
        " ON v.user_id = u.value AND v.asset_id = f.asset_id) ORDER BY f.asset_id"
    )
    filed = (
        "INSERT INTO visibility_filing (user_id, object_type, object_id)"  # noqa: S608
        f" SELECT value, {reads.filed[0]}, {reads.filed[1]} FROM json_each(:users) WHERE true"
        " ON CONFLICT DO UPDATE SET after = ''"
    )
    return _bound(whom), _bound(files), _bound(filed)


_READS = {kind: _reads(kind) for kind in _PARENT}
_READS_FIRST = {kind: _bound(visibility_moving.reads_first(kind)) for kind in _PARENT}

_USERS = "SELECT value FROM json_each(:users)"
_FILES = "SELECT value FROM json_each(:files)"
_TAKE = (
    *visibility_owing.lost(f"IN ({_USERS})", _FILES, "1", the_thing=True),
    viewer_leftover.leave(f"IN ({_USERS})", _FILES, "1"),
    vt._filled(
        "DELETE FROM viewer_assets WHERE user_id IN (<<USERS>>) AND asset_id IN (<<FILES>>)",
        USERS=_USERS,
        FILES=_FILES,
    ),
)


async def _moves(database: Database, kind: str, asked: dict[str, object]) -> bool:
    """Whether the thing is there under another parent, which is kept in `asked`."""
    held = await database.fetch_one(_PARENT[kind], {"id": asked["id"]})
    if held is None or held["was"] == asked["now"]:
        return False
    asked["was"] = held["was"]
    return True


async def _reads_first(database: Database, kind: str, asked: dict[str, object]) -> bool:
    return await database.fetch_one(_READS_FIRST[kind], asked) is not None


async def _told(database: Database, kind: str, asked: dict[str, object]) -> list[Row]:
    """Users whose answers the move can change, kept in `asked` for the statements after."""
    users = await database.fetch_all(_READS[kind][0], asked)
    asked["users"] = json.dumps([str(row["user_id"]) for row in users])
    return users


async def _take(
    database: Database,
    kind: str,
    asked: dict[str, object],
    users: Sequence[Row],
    files: Sequence[str],
) -> None:
    first = max(FIRST_PAIRS // len(users), 1)
    pacer = PagePacer(first, most=MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
    theirs = Audience.of(users)
    at = 0
    while at < len(files):
        page = files[at : at + pacer.size]
        async with database.write() as connection:
            began = time.monotonic()
            if at == 0:
                await connection.execute(_READS[kind][2], asked)
            bound = {"users": asked["users"], "files": json.dumps(page)}
            bound |= {"kind": kind, "id": asked["id"]}
            for statement in _TAKE:
                # nosemgrep: sift-no-string-built-sql (module constants)
                await connection.execute(statement, bound)
            at += len(page)
            if at < len(files):
                # A screen re-reads on the first ring and holds the rest for seconds: told of a
                # part taken, it draws that part and is late to the whole.
                answers_moved(theirs)
            else:
                announce_taken(theirs)
        pacer.held((time.monotonic() - began) * 1000)
    log.info("visibility.withdrawn", kind=kind, users=len(users), files=len(files))


async def _read_the_waiting(database: Database) -> None:
    pacer = PagePacer(PRESS_FIRST_PAGE, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
    pages, more = 0, True
    while more:
        async with database.write() as connection:
            began = time.monotonic()
            more = await visibility_moving.read_page(connection, pacer.size)
        pacer.held((time.monotonic() - began) * 1000)
        pages += more
    log.info("visibility.waiting_read", pages=pages)


async def waiting_read_first(database: Database) -> None:
    """Before a write a folder or a library folder goes in, which reads every file a move left
    waiting while it holds the writer: they are read here instead, a page a write."""
    if await database.fetch_one(visibility_moving.ANY_WAITING) is not None:
        await _read_the_waiting(database)


@asynccontextmanager
async def withdrawn_first(
    database: Database, kind: str, object_id: str, parent_id: str | None
) -> AsyncIterator[None]:
    """Around the write giving a Site or a folder another parent, once nothing can refuse it: the
    files it takes from Users taken first, then the files other moves left waiting read, and no
    page run meanwhile, which would give the taken ones back."""
    asked: dict[str, object] = {"id": object_id, "now": parent_id, "kept": 1}
    if not await _moves(database, kind, asked) or not (
        await _told(database, kind, asked) or await _reads_first(database, kind, asked)
    ):
        yield
        return
    async with visibility_refill.no_page_runs(database):
        # Read again: another press may have made the same move meanwhile.
        moves = await _moves(database, kind, asked)
        users = await _told(database, kind, asked) if moves else []
        rows = await database.fetch_all(_READS[kind][1], asked) if users else []
        with told_whole(Audience.of(users)):
            if len(rows) >= TAKEN_IN_PLACE:
                await _take(database, kind, asked, users, [str(row["asset_id"]) for row in rows])
            if moves and await _reads_first(database, kind, asked):
                await _read_the_waiting(database)
            yield
        if 0 < len(rows) < TAKEN_IN_PLACE:
            # Taken by the write just made, which names nobody whose files it leaves owed.
            for about in (About.LIBRARY, About.TAKEN):
                announce_now(Audience.of(users), about)
