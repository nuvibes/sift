# SPDX-License-Identifier: AGPL-3.0-or-later
"""A User's kept counts refilled after their press, a page of their files at a time.

A press that takes every file a User has (an admin made a guest) drops every count kept for them
and marks them here at `after` ''; one that takes many leaves the counts and owes them the files
(`visibility_owing`); once the filings leave such a User no file at all, their counts are dropped
the same way. A marked User's counts hold exactly their files up to `after`: no write records a pair
past it (`visibility_settled._RECORD`), and each page owes the next of their files as counted
nowhere, so the fold of that write counts them. Until the last page their counts show less, never
more.

The pages owed after a press (a filing, a refill, a fold of owed files, a folder's newest file found
again) run in the background, one write each, started by any write that leaves one owed.
"""

from __future__ import annotations

import asyncio
import json
import math
import time
import weakref
from bisect import bisect_right
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sift.kernel import foreground
from sift.kernel.access import viewer_leftover
from sift.kernel.access import visibility_deferred as vd
from sift.kernel.access import visibility_moving as vm
from sift.kernel.access import visibility_newest as vn
from sift.kernel.access import visibility_owing as vo
from sift.kernel.access import visibility_settled as vs
from sift.kernel.access import visibility_sums as vsum
from sift.kernel.audience import Audience
from sift.kernel.db import Connection, Row, after_commit, before_commit
from sift.kernel.db_writer import PAGE_HOLD_TARGET_MS, PAGE_PAUSE_SHARE, PagePacer
from sift.kernel.log import get_logger

if TYPE_CHECKING:
    from sift.kernel.db import Database

log = get_logger("sift.kernel.access.visibility")

CREATE = """
CREATE TABLE IF NOT EXISTS visibility_refill (
  user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  after   TEXT NOT NULL DEFAULT ''
) WITHOUT ROWID
"""
CLEAR = "DELETE FROM visibility_refill"

#: The step a press calls, by `call`.
STEP = "refill"

#: Their refill started over, every count kept for the User dropped and nothing owed for them. The
#: marker comes first: a count dropped at `after` '' moves no wall total, dropped whole after it.
STEP_BODY = (
    "INSERT INTO visibility_refill (user_id, after) VALUES (NEW.user_id, '')"
    " ON CONFLICT (user_id) DO UPDATE SET after = ''",
    "DELETE FROM visibility_owed WHERE user_id = NEW.user_id",
    "DELETE FROM visibility_owing WHERE user_id = NEW.user_id",
    *vsum.DROPPED_FOR,
    "DELETE FROM viewer_entity_counts WHERE user_id = NEW.user_id",
    "DELETE FROM viewer_wall_totals WHERE user_id = NEW.user_id",
    "DELETE FROM viewer_pair_counts WHERE user_id = NEW.user_id",
    "DELETE FROM viewer_stats WHERE user_id = NEW.user_id",
)


def call(user: str, when: str = "1") -> str:
    """The step called for the User `user` where `when` holds, both trigger expressions."""
    return "INSERT INTO visibility_step_refill (user_id) SELECT " + user + " WHERE " + when


_NEXT = "SELECT user_id, after FROM visibility_refill ORDER BY user_id LIMIT 1"
_PAGE = (
    "SELECT asset_id FROM viewer_assets WHERE user_id = ? AND asset_id > ?"
    " ORDER BY asset_id LIMIT ?"
)
# Members a fold left behind for a file nothing is owed on, read as the counts hold it otherwise.
_UNREAD = (
    "DELETE FROM visibility_members WHERE asset_id IN (SELECT value FROM json_each(?))"
    " AND NOT EXISTS (SELECT 1 FROM visibility_owed o WHERE o.asset_id = visibility_members.asset_id)"
)
_OWED_NOWHERE = (
    "INSERT INTO visibility_owed (asset_id, user_id, concealed, owed)"
    " SELECT value, ?, NULL, 0 FROM json_each(?) WHERE true"
    " ON CONFLICT (asset_id, user_id) DO UPDATE SET concealed = NULL, owed = 0"
)
# A fold takes a file whole, so what other Users are owed on these files is folded with them.
_DUE = (
    "UPDATE visibility_owed SET owed = 0"
    " WHERE owed = 1 AND asset_id IN (SELECT value FROM json_each(?))"
)
_DUE_BACK = vo.gives_back("SELECT value FROM json_each(?)")
_MOVED_ON = "UPDATE visibility_refill SET after = ? WHERE user_id = ?"
_DONE = "DELETE FROM visibility_refill WHERE user_id = ?"


async def refill_page(connection: Connection, limit: int = vs.OWED_FOLD_PAGE) -> str | None:
    """The next `limit` files of the first User being refilled, counted by this write's fold; the
    User, or None when nobody is."""
    marker = next(iter(await connection.execute_fetchall(_NEXT)), None)
    if marker is None:
        return None
    user = str(marker["user_id"])
    rows = await connection.execute_fetchall(_PAGE, (user, str(marker["after"]), limit))
    files = [str(row["asset_id"]) for row in rows]
    if files:
        named = json.dumps(files)
        await connection.execute(_UNREAD, (named,))
        await connection.execute(_OWED_NOWHERE, (user, named))
        await connection.execute(_DUE_BACK, (named,))
        await connection.execute(_DUE, (named,))
        await connection.execute(_MOVED_ON, (files[-1], user))
    if len(files) < limit:
        await connection.execute(_DONE, (user,))
        log.info("visibility.refilled", user_id=user)
    return user


_NOTHING_THEIRS = "NOT EXISTS (SELECT 1 FROM viewer_assets v WHERE v.user_id = <<WHO>>)"
# Counts past the most are folded a page at a time until few enough are left.
_EMPTIED = (
    "SELECT g.user_id FROM visibility_owing g WHERE "  # noqa: S608
    + _NOTHING_THEIRS.replace("<<WHO>>", "g.user_id")
    + " AND (SELECT COUNT(*) FROM (SELECT 1 FROM viewer_entity_counts c"
    " WHERE c.user_id = g.user_id LIMIT ?)) < ? LIMIT 1"
)
_DROP_THEIRS = call(":user", _NOTHING_THEIRS.replace("<<WHO>>", ":user"))
#: A total of none, as a fold of their last file leaves it: a read with no row has no answer.
_TOTAL_OF_NONE = "INSERT INTO viewer_stats (user_id) VALUES (:user) ON CONFLICT DO NOTHING"


async def _drop_emptied(database: Database, paced: Paced) -> bool:
    """The counts of a User left with no file dropped in one write, and what they were owed with
    them: folding it takes each file from every count it was in, to end at none. Whether any was."""
    from sift.kernel.changes import About, announce

    # nosemgrep: sift-no-string-built-sql (module constants)
    emptied = await database.fetch_one(_EMPTIED, (vo.COUNTS_DROPPED + 1, vo.COUNTS_DROPPED + 1))
    if emptied is None:
        return False
    user = str(emptied["user_id"])
    async with database.write() as connection:
        began = time.monotonic()
        # nosemgrep: sift-no-string-built-sql (module constants)
        await connection.execute(_DROP_THEIRS, {"user": user})
        await connection.execute(_TOTAL_OF_NONE, {"user": user})
        announce(Audience.of_user(user), About.LIBRARY)
    paced.held(paced.emptied, began)
    return True


#: The first page of each kind in a run of pages: grown from there by what each one held.
FIRST_PAGE = 50
#: Things whose default cover the first page after a filing picks again: each pick reads down the
#: thing's files to the first nobody hides.
FIRST_COVERS = 5
#: Folders whose newest file the first page finds again: each reads the files directly in it.
FIRST_FOLDERS = 5


class Paced:
    """The pages of one run, each kind sized by what its last page held the writer for
    (`db_writer.PagePacer`), and the pause after the latest."""

    def __init__(self) -> None:
        self.filing = PagePacer(FIRST_PAGE, most=vd.FILING_PAGE, apart=True)
        self.covers = PagePacer(FIRST_COVERS, most=vd.FILING_PAGE, apart=True)
        self.emptied = PagePacer(1, most=1, least=1, apart=True)
        self.leftover = PagePacer(FIRST_PAGE, most=viewer_leftover.PAGE, apart=True)
        self.refill = PagePacer(FIRST_PAGE, most=vs.OWED_FOLD_PAGE, apart=True)
        self.fold = PagePacer(FIRST_PAGE, most=vs.OWED_FOLD_PAGE, apart=True)
        self.newest = PagePacer(FIRST_FOLDERS, most=vn.FIND_PAGE, apart=True)
        self.sums = PagePacer(vsum.FIRST_BATCH, most=vsum.BATCH, target_ms=vsum.HOLD_MS)
        self.moved = PagePacer(FIRST_PAGE, most=vsum.MOVE_PAGE, apart=True)
        self.gained = PagePacer(vsum.FIRST_BATCH, most=vsum.BATCH, target_ms=vsum.GAINED_HOLD_MS)
        #: Batches thrown away in a row, and the pages of files to fold before another is read.
        self.thrown, self.folds_first = 0, 0
        self.newest_within_ms = PAGE_HOLD_TARGET_MS
        self.pause = 0.0

    @classmethod
    def largest(cls) -> Paced:
        """Every page the largest of its kind, whatever it held: the same pages on any machine."""
        paced = cls()
        filing, owed, left = vd.FILING_PAGE, vs.OWED_FOLD_PAGE, viewer_leftover.PAGE
        paced.filing = PagePacer(filing, most=filing, least=filing)
        paced.covers = PagePacer(filing, most=filing, least=filing)
        paced.leftover = PagePacer(left, most=left, least=left)
        paced.refill = PagePacer(owed, most=owed, least=owed)
        paced.fold = PagePacer(owed, most=owed, least=owed)
        paced.newest = PagePacer(vn.FIND_PAGE, most=vn.FIND_PAGE, least=vn.FIND_PAGE)
        paced.sums = PagePacer(vsum.BATCH, most=vsum.BATCH, least=vsum.BATCH)
        paced.gained = PagePacer(vsum.BATCH, most=vsum.BATCH, least=vsum.BATCH)
        paced.moved = PagePacer(vsum.MOVE_PAGE, most=vsum.MOVE_PAGE, least=vsum.MOVE_PAGE)
        paced.newest_within_ms = math.inf
        return paced

    def held(self, pacer: PagePacer, began: float) -> None:
        pacer.held((time.monotonic() - began) * 1000)
        self.pause = pacer.pause


#: The files a filing reads ahead of its pages: a page read by itself sorts every file of a library
#: folder to find its own few.
READ_AHEAD = 50_000


@dataclass(frozen=True)
class _Ahead:
    """A filing's files past `after`, in order; `whole` where they are the rest of them."""

    of: tuple[str, str, str]
    after: str
    files: list[str]
    whole: bool


_AHEAD: weakref.WeakKeyDictionary[Database, _Ahead] = weakref.WeakKeyDictionary()


async def _files_past(database: Database, filing: Row, limit: int) -> list[str]:
    sql, values = vd.filing_page(filing, limit)
    return [str(row["asset_id"]) for row in await database.fetch_all(sql, values)]


async def _page_of(database: Database, filing: Row, limit: int) -> list[str]:
    """The filing's next `limit` files, off the files read ahead. A filing at its start, which a
    press may have started again, is read by itself, and what was read ahead let go."""
    after = str(filing["after"])
    if after == "":
        _AHEAD.pop(database, None)
        return await _files_past(database, filing, limit)
    of = (str(filing["user_id"]), str(filing["object_type"]), str(filing["object_id"]))
    held = _AHEAD.get(database)
    if held is not None and held.of == of and held.after <= after:
        at = bisect_right(held.files, after)
        page = held.files[at : at + limit]
        if held.whole or len(page) == limit:
            return page
    files = await _files_past(database, filing, READ_AHEAD)
    _AHEAD[database] = _Ahead(of, after, files, whole=len(files) < READ_AHEAD)
    return files[:limit]


async def _filing_page(database: Database, filing: Row, paced: Paced) -> None:
    """One page of a filing: its next files decided, or, past the last, the covers they moved."""
    from sift.kernel.access import default_covers
    from sift.kernel.changes import About, announce

    if filing["after"] == vd.FILES_DONE:
        _AHEAD.pop(database, None)
        due, limit = await default_covers.due(database), paced.covers.size
        async with database.write() as connection:
            began = time.monotonic()
            await default_covers.pick_these(connection, due[:limit])
            if len(due) <= limit:
                await vd.filed(connection, filing)
            announce(Audience.of_user(str(filing["user_id"])), About.LIBRARY)
        paced.held(paced.covers, began)
        return
    limit = paced.filing.size
    # Somebody is waiting to see these files: the page's read and write go before the jobs'.
    with foreground.for_a_person():
        files = await _page_of(database, filing, limit)
        async with database.write() as connection:
            began = time.monotonic()
            await vd.file_page(connection, filing, files, limit)
            announce(Audience.of_user(str(filing["user_id"])), About.LIBRARY)
    paced.held(paced.filing, began)


_ONE_PAGE_AT_A_TIME: weakref.WeakKeyDictionary[Database, asyncio.Lock] = weakref.WeakKeyDictionary()


def no_page_runs(database: Database) -> asyncio.Lock:
    """Held, no page of this database runs. Never asked for inside a write: a page writes."""
    return _ONE_PAGE_AT_A_TIME.setdefault(database, asyncio.Lock())


async def next_page(database: Database, paced: Paced | None = None) -> bool:
    """One page of what a press left owed, in its own write: a filing first, so a refill reads
    rows already decided, then the counts of a User left with no file, then the keys and words of
    files taken, then a refill, then many files owed added up, then a fold, then their sums moved,
    then the folders whose newest file went.
    False when nothing is owed. Without `paced` each page is the largest of its kind. A press's
    own run and the background's take turns, so the files read ahead are one filing's."""
    paced = paced or Paced.largest()
    if await _adds_up(database, paced) and await _add_up(database, paced):
        return True
    async with no_page_runs(database):
        return await _next_page(database, paced)


_BEFORE_THE_SUMS = (
    "SELECT 1 WHERE EXISTS (" + vd.ANY_FILING + ") OR EXISTS (" + viewer_leftover.ANY + ")"  # noqa: S608
    " OR EXISTS (SELECT 1 FROM visibility_refill)"
)


async def _adds_up(database: Database, paced: Paced) -> bool:
    """Whether enough files are owed to add up, and nothing that goes before them is."""
    if paced.folds_first:
        paced.folds_first -= 1
        return False
    # nosemgrep: sift-no-string-built-sql (module constants)
    many = await database.fetch_one(vsum.MANY_OWED, {"from": vsum.SUMMED_FROM})
    # nosemgrep: sift-no-string-built-sql (module constants)
    return many is not None and await database.fetch_one(_BEFORE_THE_SUMS) is None


async def _add_up(database: Database, paced: Paced, *, alone: bool = False) -> bool:
    """One batch of owed files read and added up, then its sums kept in one write. Read while no
    page is kept waiting: a file taken meanwhile throws it away. False where the fold takes them.
    `alone` where the caller holds `no_page_runs`."""
    from sift.kernel.changes import About, announce

    with vsum.reading() as folded:
        batch = await vsum.read_batch(database, paced.sums.size, paced.gained.size)
        if batch is None:
            paced.folds_first = vsum.FOLDS_BETWEEN
            return False
        turn = nullcontext() if alone else no_page_runs(database)
        async with turn, database.write() as connection:
            began = time.monotonic()
            kept = await vsum.write_batch(connection, batch, folded)
            if kept and batch.gained:
                announce(batch.theirs, About.LIBRARY)
        held_ms = (time.monotonic() - began) * 1000
    pacer, aim = (paced.gained, vsum.GAINED_HOLD_MS) if batch.gained else (paced.sums, vsum.HOLD_MS)
    if kept:
        paced.thrown = 0
        # Of a loss nobody is told: what is read is the same.
        pacer.held(max(held_ms, batch.ms * aim / vsum.LOOK_MS))
    else:
        paced.thrown += 1
        # Half as many: the shorter it is read, the less is written meanwhile.
        pacer.held(2 * aim)
        if paced.thrown >= vsum.THROWN_AWAY:
            paced.thrown, paced.folds_first = 0, vsum.FOLDS_BETWEEN
    # What it held the writer for, not what it read beside it.
    paced.pause = held_ms * PAGE_PAUSE_SHARE / 1000
    return True


_REFILLED = "SELECT 1 FROM visibility_refill LIMIT 1"


async def settle_what_is_owed(database: Database) -> None:
    """The pages run here, past every filing, until no file is owed to a count: for work that
    holds `no_page_runs` and gives the files' own filing back only if it stops."""
    from sift.kernel.changes import About, announce

    paced = PACED()
    # nosemgrep: sift-no-string-built-sql (module constants)
    while await database.fetch_one(vs.ANY_FILE_OWED) is not None:
        if await _drop_emptied(database, paced):
            await asyncio.sleep(paced.pause)
            continue
        refilled = await database.fetch_one(_REFILLED) is not None
        if paced.folds_first:
            paced.folds_first -= 1
        elif (
            not refilled
            and await database.fetch_one(vsum.MANY_OWED, {"from": vsum.SUMMED_FROM})
            and await _add_up(database, paced, alone=True)
        ):
            await asyncio.sleep(paced.pause)
            continue
        pacer = paced.refill if refilled else paced.fold
        async with database.write() as connection:
            began = time.monotonic()
            if refilled and (user := await refill_page(connection, pacer.size)) is not None:
                announce(Audience.of_user(user), About.LIBRARY)
            else:
                announce(await vs.fold_owed(connection, pacer.size), About.LIBRARY)
        paced.held(pacer, began)
        await asyncio.sleep(paced.pause)


async def _next_page(database: Database, paced: Paced) -> bool:
    from sift.kernel.changes import About, announce

    filing = await database.fetch_one(vd.NEXT_FILING)
    if filing is not None:
        await _filing_page(database, filing, paced)
        return True
    if await _drop_emptied(database, paced):
        return True
    if await database.fetch_one(viewer_leftover.ANY) is not None:
        # After the filings, which give some of the files back. Nobody is told: a reader joins the
        # verdict, so no answer moves.
        async with database.write() as connection:
            began = time.monotonic()
            await viewer_leftover.clear_page(connection, paced.leftover.size)
        paced.held(paced.leftover, began)
        return True
    pacer, more = paced.refill, True
    async with database.write() as connection:
        began = time.monotonic()
        user = await refill_page(connection, paced.refill.size)
        if user is not None:
            announce(Audience.of_user(user), About.LIBRARY)
        elif moved := await vs.fold_owed(connection, paced.fold.size):
            pacer = paced.fold
            announce(moved, About.LIBRARY)
        elif moved := await vsum.move_page(connection, paced.moved.size):
            pacer = paced.moved
            announce(moved, About.LIBRARY)
        else:
            # Nobody is told: a reader walks a folder still to be found, so no answer moves.
            pacer = paced.newest
            more = bool(await vn.find_page(connection, paced.newest.size, paced.newest_within_ms))
    paced.held(pacer, began)
    return more


async def until_no_move_waits(
    database: Database, settled: Callable[[int], Awaitable[None]] | None = None
) -> None:
    """The pages run here until no move waits. For a task of many writes whose next one would
    read every waiting file in its own write: a move past the most kept, or the Site or folder a
    move left going. `settled` is told of the files each page read out."""
    paced = PACED()
    waited = 0 if settled is None else await _waiting(database)
    while await database.fetch_one(vm.ANY_WAITING) is not None:
        # A move with no file left is let go by its page, so this ends.
        await next_page(database, paced)
        if settled is not None:
            left = await _waiting(database)
            if left < waited:
                await settled(waited - left)
            waited = left
        await asyncio.sleep(paced.pause)


async def _waiting(database: Database) -> int:
    (row,) = await database.fetch_all(vd.FILES_WAITING)
    return int(row["n"])


#: Off in a test that drives the pages itself, one at a time.
RUN_PAGES = True

#: How a run of background pages is sized: `Paced.largest` where they must not depend on timing.
PACED: Callable[[], Paced] = Paced

ANY_PAGE = (
    "SELECT 1 WHERE EXISTS (SELECT 1 FROM visibility_refill)"  # noqa: S608
    " OR EXISTS (SELECT 1 FROM visibility_filing) OR EXISTS (SELECT 1 FROM visibility_owed"
    " WHERE owed = 1) OR EXISTS (" + vsum.ANY + ") OR EXISTS (SELECT 1 FROM visibility_move)"
    " OR EXISTS (" + viewer_leftover.ANY + ")"
    " OR EXISTS (" + vn.ANY_TO_FIND + ")"
)
_HOLDS = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'visibility_refill'"

#: Each writer's database, held weakly too: a connection's own thread holds the connection a moment
#: past its close, and would hold the closed database with it.
_DATABASES: weakref.WeakKeyDictionary[Connection, weakref.ref[Database]] = (
    weakref.WeakKeyDictionary()
)
_RUNNING: weakref.WeakKeyDictionary[Database, asyncio.Task[None]] = weakref.WeakKeyDictionary()
_ASKED: weakref.WeakSet[Database] = weakref.WeakSet()
#: Where a request's write left a page owed: somebody is waiting to see what the pages settle, so
#: they run as a request's work until none is owed.
_PRESSED: weakref.WeakSet[Database] = weakref.WeakSet()


async def holds_pages(database: Database) -> bool:
    """Asked by the start: whether this library keeps pages at all, so `remember` behind it never
    reads the schema."""
    return bool(await database.fetch_all(_HOLDS))


def database_of(connection: Connection) -> Database | None:
    """The database a write is on, once the start has finished; None before."""
    known = _DATABASES.get(connection)
    return None if known is None else known()


async def remember(database: Database) -> None:
    """After start-up: the writer known, so a write that leaves a page owed starts the pages, and
    what a stop left owed is taken up by this write's own check."""
    async with database.write() as connection:
        _DATABASES[connection] = weakref.ref(database)


async def wake(connection: Connection) -> None:
    """Before a write commits: the pages started once it has, when it left one owed."""
    database = database_of(connection)
    if database is None or not RUN_PAGES:
        return
    # nosemgrep: sift-no-string-built-sql (module constants)
    if not await connection.execute_fetchall(ANY_PAGE):
        return
    _ASKED.add(database)
    if foreground.serving():
        _PRESSED.add(database)
    running = _RUNNING.get(database)
    if running is None or running.done():
        after_commit(lambda: _start(database))


#: How often a run measures how far it is, in seconds.
MEASURED_EVERY = 1.0


async def _measure(database: Database, last: float) -> float:
    """How far a large press's pages are, measured again once a moment for Activity; when it was."""
    from sift.kernel.audience import EVERY_ADMIN
    from sift.kernel.changes import About, announce_now

    now = time.monotonic()
    if now - last < MEASURED_EVERY:
        return last
    if await vd.measure(database):
        announce_now(EVERY_ADMIN, About.JOBS)
    return now


def _measured(database: Database) -> None:
    from sift.kernel.audience import EVERY_ADMIN
    from sift.kernel.changes import About, announce_now

    if vd.ended(database):
        announce_now(EVERY_ADMIN, About.JOBS)


#: The name of the task that runs the pages.
PAGES_TASK = "visibility.pages"


def as_the_press(database: Database) -> AbstractContextManager[None]:
    """A request's work while pages a press left owed run or wait: around each page, and around any
    write that keeps them waiting (`no_page_runs`)."""
    return foreground.for_a_person() if database in _PRESSED else nullcontext()


async def _a_page(database: Database, paced: Paced) -> bool:
    """The next page, as a request's work where a press left it owed."""
    with as_the_press(database):
        return await next_page(database, paced)


def _start(database: Database) -> None:
    _RUNNING[database] = asyncio.get_running_loop().create_task(_run(database), name=PAGES_TASK)


async def _run(database: Database) -> None:
    # Started by whichever write left a page owed: a request's context would make every page its.
    foreground.in_the_background()
    paced = PACED()
    measured = -math.inf
    try:
        while database in _ASKED:
            _ASKED.discard(database)
            measured = await _measure(database, measured)
            more = await _a_page(database, paced)
            while more:
                measured = await _measure(database, measured)
                await asyncio.sleep(paced.pause)
                more = await _a_page(database, paced)
        _PRESSED.discard(database)
    except Exception as failure:
        # Taken up again by the next write that leaves a page owed, or the next start; a database
        # closed under the pages ends them the same way.
        log.warning("visibility.pages_stopped", error=repr(failure))
    finally:
        _measured(database)


before_commit(wake)
