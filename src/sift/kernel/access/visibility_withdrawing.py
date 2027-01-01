# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator, Iterable, Iterator, Sequence
from contextlib import AbstractContextManager, asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sift.kernel.access import (
    gone_from_hidden,
    viewer_leftover,
    visibility_deferred,
    visibility_moving,
    visibility_owing,
    visibility_refill,
    visibility_settled,
)
from sift.kernel.access import visibility_tables as vt
from sift.kernel.audience import NOBODY, Audience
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
    from sift.kernel.db import Connection, Database, Row

log = get_logger("sift.kernel.access.visibility")

SITE, FOLDER = visibility_moving.SITE, visibility_moving.FOLDER

TAKEN_IN_PLACE = 1_000
FIRST_PAIRS = 4_000
MOST_PAGE = 10_000

_PARENT = {
    SITE: "SELECT parent_id AS was FROM sites WHERE id = :id",
    FOLDER: "SELECT parent_id AS was FROM folders WHERE id = :id",
}
_STEP_ROW = re.compile(r"\bNEW\.(id|was|now|kept)\b")


def _bound(text: str) -> str:
    return _STEP_ROW.sub(r":\1", text)


def _reads(kind: str) -> tuple[str, str, str]:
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
    held = await database.fetch_one(_PARENT[kind], {"id": asked["id"]})
    if held is None or held["was"] == asked["now"]:
        return False
    asked["was"] = held["was"]
    return True


async def _reads_first(database: Database, kind: str, asked: dict[str, object]) -> bool:
    return await database.fetch_one(_READS_FIRST[kind], asked) is not None


async def _told(database: Database, kind: str, asked: dict[str, object]) -> list[Row]:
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
                # nosemgrep: sift-no-string-built-sql
                await connection.execute(statement, bound)
            at += len(page)
            if at < len(files):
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
    if await database.fetch_one(visibility_moving.ANY_WAITING) is not None:
        await _read_the_waiting(database)


@asynccontextmanager
async def withdrawn_first(
    database: Database, kind: str, object_id: str, parent_id: str | None
) -> AsyncIterator[None]:
    asked: dict[str, object] = {"id": object_id, "now": parent_id, "kept": 1}
    if not await _moves(database, kind, asked) or not (
        await _told(database, kind, asked) or await _reads_first(database, kind, asked)
    ):
        yield
        return
    async with visibility_refill.no_page_runs(database):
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
            for about in (About.LIBRARY, About.TAKEN):
                announce_now(Audience.of(users), about)


_THERE = (
    "SELECT DISTINCT l.asset_id AS asset_id, EXISTS (SELECT 1 FROM asset_locations e"
    " WHERE e.asset_id = l.asset_id AND e.root_id <> :id) AS elsewhere"
    " FROM asset_locations l WHERE l.root_id = :id ORDER BY l.asset_id"
)
_READ_FIRST = (
    vt._CLEAR_PENDING,
    "INSERT INTO visibility_pending (user_id, asset_id) SELECT u.id, f.value"
    " FROM json_each(:files) f CROSS JOIN assets a ON a.id = f.value CROSS JOIN users u",
    visibility_settled.RUN.replace("<<STEP>>", visibility_settled.TOUCH),
    visibility_settled.RUN.replace("<<STEP>>", visibility_settled.OWE),
    vt._CLEAR_PENDING,
)
_WHO_HAS_ANY = (
    "SELECT u.id AS user_id FROM users u WHERE EXISTS (SELECT 1 FROM json_each(:files) f"
    " CROSS JOIN viewer_assets v ON v.user_id = u.id AND v.asset_id = f.value)"
)
_TOP_FOLDER = "SELECT id FROM folders WHERE root_id = :id AND rel_path = ''"
_FILE_THE_ROOT = (
    "INSERT INTO visibility_filing (user_id, object_type, object_id)"
    " SELECT value, 'root', :root FROM json_each(:users) WHERE true"
    " ON CONFLICT DO UPDATE SET after = ''"
)


async def _take_the_root(
    database: Database, root_id: str, files: Sequence[str], users: Sequence[Row]
) -> None:
    top = await database.fetch_one(_TOP_FOLDER, {"id": root_id})
    whom = json.dumps([str(row["user_id"]) for row in users])
    asked = {"users": whom, "kind": FOLDER, "id": None if top is None else str(top["id"])}
    first = max(FIRST_PAIRS // len(users), 1)
    pacer = PagePacer(first, most=MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
    theirs = Audience.of(users)
    at = 0
    while at < len(files):
        page = files[at : at + pacer.size]
        async with database.write() as connection:
            began = time.monotonic()
            if at == 0:
                await connection.execute(_FILE_THE_ROOT, {"users": whom, "root": root_id})
            named = json.dumps(page)
            bound = asked | {"files": named}
            await gone_from_hidden.keep_files(connection, named)
            for statement in _TAKE:
                # nosemgrep: sift-no-string-built-sql
                await connection.execute(statement, bound)
            at += len(page)
            answers_moved(theirs)
        pacer.held((time.monotonic() - began) * 1000)


async def _read_first(database: Database, files: Sequence[str]) -> None:
    pacer = PagePacer(PRESS_FIRST_PAGE, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
    at = 0
    while at < len(files):
        page = {"files": json.dumps(files[at : at + pacer.size])}
        at += pacer.size
        async with database.write() as connection:
            began = time.monotonic()
            for statement in _READ_FIRST:
                # nosemgrep: sift-no-string-built-sql
                await connection.execute(statement, page if ":files" in statement else {})
        pacer.held((time.monotonic() - began) * 1000)


@asynccontextmanager
async def root_taken_first(database: Database, root_id: str) -> AsyncIterator[None]:
    async with visibility_refill.no_page_runs(database):
        if await database.fetch_one(visibility_moving.ANY_WAITING) is not None:
            await _read_the_waiting(database)
        rows = await database.fetch_all(_THERE, {"id": root_id})
        files = [str(row["asset_id"]) for row in rows if not row["elsewhere"]]
        users = await database.fetch_all(_WHO_HAS_ANY, {"files": json.dumps(files)})
        with told_whole(Audience.of(users)):
            if users:
                await _take_the_root(database, root_id, files, users)
                await visibility_refill.settle_what_is_owed(database)
                log.info("visibility.root_taken", users=len(users), files=len(files))
            await _read_first(database, [str(row["asset_id"]) for row in rows if row["elsewhere"]])
            yield
            for about in (About.LIBRARY, About.TAKEN):
                announce_now(Audience.of(users), about)


def taking_from(*user_ids: str) -> AbstractContextManager[None]:
    users = NOBODY
    for user_id in user_ids:
        users |= Audience.of_user(user_id)
    return told_whole(users)


async def takes_later(connection: Connection, user_id: str) -> bool:
    left = await connection.execute_fetchall(visibility_deferred.IS_TAKEN_FROM, (user_id,))
    return bool(left)


@asynccontextmanager
async def pressed(database: Database, user_id: str) -> AsyncIterator[Connection]:
    with taking_from(user_id):
        async with database.write() as connection:
            await connection.execute(visibility_deferred.MAY_DEFER)
            await connection.execute(visibility_deferred.MAY_PAGE)
            yield connection
            await connection.execute(visibility_deferred.NO_DEFER)
            if not await takes_later(connection, user_id):
                announce_taken(Audience.of_user(user_id))
        await finish_taking(database)


@dataclass
class Left:
    users: frozenset[str] = frozenset()


_LEFT: ContextVar[Left | None] = ContextVar("sift_taking_left", default=None)


@contextmanager
def left_to_a_task() -> Iterator[Left]:
    left = Left()
    token = _LEFT.set(left)
    try:
        yield left
    finally:
        _LEFT.reset(token)


async def finish_taking(database: Database, users: Iterable[str] = ()) -> None:
    if (left := _LEFT.get()) is not None:
        theirs = Audience.of(await database.fetch_all(visibility_deferred.WHO_IS_TAKEN_FROM))
        left.users |= theirs.users
        return
    told = NOBODY
    for user_id in users:
        told |= Audience.of_user(user_id)
    if not told and await database.fetch_one(visibility_deferred.NEXT_TAKING) is None:
        return
    async with visibility_refill.no_page_runs(database):
        began, pages = time.monotonic(), 0
        theirs = told | Audience.of(await database.fetch_all(visibility_deferred.WHO_IS_TAKEN_FROM))
        paced = visibility_refill.PACED()
        with told_whole(theirs):
            while (filing := await database.fetch_one(visibility_deferred.NEXT_TAKING)) is not None:
                await visibility_refill._filing_page(database, filing, paced)
                pages += 1
                await asyncio.sleep(paced.pause)
            for about in (About.LIBRARY, About.TAKEN):
                announce_now(theirs, about)
    ms = round((time.monotonic() - began) * 1000)
    log.info("visibility.grants_taken", users=len(theirs.users), pages=pages, ms=ms)
