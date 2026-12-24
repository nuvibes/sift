# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large merge, carried out behind its press.

The press marks the ones going and records the merge; a task then moves their files to the
survivor a paced page per write, and one last write per thing going folds in the rest and removes
it. A page only moves rows early: the last write is the whole merge as a small one makes it, so a
row filed under the one going meanwhile is still carried, and a stop between pages loses nothing.
The grants naming one going are forgotten once its files have moved, never in the press: a grant
costs by the files it reaches.
"""

from __future__ import annotations

import time

from sift.kernel.access import (
    ObjectType,
    Repository,
    Viewer,
    merge_pages,
    merging,
    visibility_refill,
)
from sift.kernel.access.merge_pages import Moved, Paged, paced
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce, telling, who_may_see_this_thing, whoever_sees
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.slices.people import merge, site_merge

log = get_logger(__name__)

PERSON = "person"
SITE = "site"

#: The most files a merge moves while its press waits: about 1.4 ms a file held the writer on a
#: 20,000-file library, so the one write stays under the budget of a press. Past it, a task.
MOST_WHILE_WAITING = 100

#: Rows the first page moves; later pages are sized by `PagePacer` to its background target.
PAGE_FIRST = 20
PAGE_MOST = 1_000


#: The tables of `merge._TABLES` that grow with a person's files, each move bounded to a page.
_PERSON_PAGED: tuple[Paged, ...] = (
    Paged(
        count="SELECT COUNT(*) AS n FROM asset_people WHERE person_id = ?",
        page="SELECT rowid FROM asset_people WHERE person_id = ? LIMIT ?",
        before=(
            "UPDATE asset_people SET source = NULL WHERE person_id = ? AND source IS NOT NULL "
            "AND asset_id IN (SELECT asset_id FROM asset_people WHERE person_id = ? "
            "AND source IS NULL AND rowid IN (?*))"
        ),
        move=(
            "UPDATE OR IGNORE asset_people SET person_id = ? WHERE person_id = ? AND rowid IN (?*)"
        ),
        sweep="DELETE FROM asset_people WHERE person_id = ? AND rowid IN (?*)",
    ),
    Paged(
        count="SELECT COUNT(*) AS n FROM face_tracks WHERE person_id = ?",
        page="SELECT rowid FROM face_tracks WHERE person_id = ? LIMIT ?",
        move="UPDATE face_tracks SET person_id = ? WHERE person_id = ? AND rowid IN (?*)",
    ),
    Paged(
        count="SELECT COUNT(*) AS n FROM face_asset_people WHERE person_id = ?",
        page="SELECT rowid FROM face_asset_people WHERE person_id = ? LIMIT ?",
        move=(
            "UPDATE OR IGNORE face_asset_people SET person_id = ? "
            "WHERE person_id = ? AND rowid IN (?*)"
        ),
        sweep="DELETE FROM face_asset_people WHERE person_id = ? AND rowid IN (?*)",
    ),
)

#: A twin's files, moved onto the username that survives before the twin is folded.
_FILINGS_PAGED = Paged(
    count="SELECT COUNT(*) AS n FROM asset_usernames WHERE username_id = ?",
    page="SELECT rowid FROM asset_usernames WHERE username_id = ? LIMIT ?",
    move=(
        "UPDATE OR IGNORE asset_usernames SET username_id = ? "
        "WHERE username_id = ? AND rowid IN (?*)"
    ),
    sweep="DELETE FROM asset_usernames WHERE username_id = ? AND rowid IN (?*)",
)

#: The next usernames of the Site going that have no twin on the survivor, which simply move.
_MOVE_SOME_USERNAMES = """
UPDATE usernames SET site_id = :keeping
 WHERE id IN (
       SELECT gone.id FROM usernames gone
        WHERE gone.site_id = :losing
          AND NOT EXISTS (
                SELECT 1 FROM usernames keep
                 WHERE keep.site_id = :keeping
                   AND (keep.name = gone.name
                        OR (keep.number IS NOT NULL AND keep.number = gone.number)))
        LIMIT :most)
RETURNING id
"""
_USERNAMES_OF = "SELECT COUNT(*) AS n FROM usernames WHERE site_id = ?"
_GRANTED_AS = {PERSON: ObjectType.PERSON, SITE: ObjectType.SITE}
_STILL_THERE = {
    PERSON: "SELECT 1 FROM people WHERE id = ?",
    SITE: "SELECT 1 FROM sites WHERE id = ?",
}


async def _count(database: Database, statement: str, one: str) -> int:
    # Unpacked: every one is a bare COUNT.
    (row,) = await database.fetch_all(statement, (one,))
    return int(row["n"])


async def rows_of(database: Database, kind: str, one: str) -> int:
    """How many rows the pages have to move off this one: what a merge's bar counts."""
    if kind == PERSON:
        return sum([await _count(database, paged.count, one) for paged in _PERSON_PAGED])
    return await _count(database, _USERNAMES_OF, one)


async def _some_usernames(database: Database, *, losing: str, keeping: str, size: int) -> int:
    """Move the next usernames with no twin onto the surviving Site in one write; how many."""
    bound = {"losing": losing, "keeping": keeping, "most": size}
    async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
        return len(list(await connection.execute_fetchall(_MOVE_SOME_USERNAMES, bound)))


async def _person_pages(
    database: Database, pacer: PagePacer, *, losing: str, keeping: str, moved: Moved
) -> None:
    for paged in _PERSON_PAGED:

        async def page(size: int, paged: Paged = paged) -> int:
            return await merge_pages.page_of(
                database, paged, losing=losing, keeping=keeping, size=size
            )

        await paced(pacer, page, moved)


async def _site_pages(
    database: Database, pacer: PagePacer, *, losing: str, keeping: str, moved: Moved
) -> None:
    async def nothing(_rows: int) -> None:
        return None

    pair = {"losing": losing, "keeping": keeping}
    for twin in await database.fetch_all(site_merge._TWINNED, pair):
        gone, keep = str(twin["gone_id"]), str(twin["keep_id"])

        async def filings(size: int, gone: str = gone, keep: str = keep) -> int:
            return await merge_pages.page_of(
                database, _FILINGS_PAGED, losing=gone, keeping=keep, size=size
            )

        # A twin's files are not counted on the bar, which counts usernames.
        await paced(pacer, filings, nothing)

    async def usernames(_size: int) -> int:
        # One move waits at a time: a second username moved while the first's files are still
        # being settled is decided whole in its own write.
        await visibility_refill.until_no_move_waits(database)
        return await _some_usernames(database, losing=losing, keeping=keeping, size=1)

    # A username moves with all its files, so each is a write of its own.
    await paced(PagePacer(1, most=1), usernames, moved)


async def _finish(database: Database, kind: str, one: merging.Going, *, keeping: str) -> None:
    """The last write for one thing going: the whole merge of what is left, its row, its mark."""
    async with database.write() as connection:
        if kind == PERSON:
            await merge._one_into(connection, losing=one.id, keeping=keeping, name=one.name)
        else:
            await site_merge._one_into(connection, losing=one.id, keeping=keeping, name=one.name)
        await merging.done(connection, kind, one.id)
        # Whoever is shown the one kept reads what it took on.
        announce(await who_may_see_this_thing(connection, kind, keeping), About.LIBRARY)


async def carry_out(
    database: Database, access: Repository, kind: str, keeping: str, *, moved: Moved
) -> int:
    """Finish every merge into `keeping` that is under way, in fold order; how many went.

    Safe to run again after a stop: a page moves only what is still there, and a thing whose last
    write landed has no mark left.
    """
    going = await merging.into(database, kind, keeping)
    if not going:
        return 0
    if await database.fetch_one(_STILL_THERE[kind], (keeping,)) is None:
        async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
            await merging.let_go(connection, kind, keeping)
        log.warning("people.merge_survivor_gone", kind=kind, left=len(going))
        return 0
    pacer = PagePacer(PAGE_FIRST, most=PAGE_MOST)
    pages = _person_pages if kind == PERSON else _site_pages
    for one in going:
        await pages(database, pacer, losing=one.id, keeping=keeping, moved=moved)
        # The row going is what a waiting move's files are read through: its pages end first.
        await visibility_refill.until_no_move_waits(database)
        # While the mark stands, so a stop here is taken up again; it only removes access.
        await access.forget_object(_GRANTED_AS[kind], one.id)
        await _finish(database, kind, one, keeping=keeping)
    log.info("people.merge_carried_out", kind=kind, merged=len(going))
    return len(going)


async def begin_people(
    database: Database,
    *,
    losing: list[str],
    keeping: str,
    actor: Actor,
    viewer: Viewer | None = None,
) -> merge.Weighed | None:
    """The press of a large merge of people: weighed, marked and recorded in one short write."""
    ready = await merge.prepare(database, losing=losing, keeping=keeping, viewer=viewer)
    if ready is None:  # pragma: no cover (the route resolved every id a line before)
        return None
    going = [
        merging.Going(one, ready.names[one], await rows_of(database, PERSON, one))
        for one in ready.going
    ]
    # Whoever is shown one going is offered it no more: their kept answers are read again.
    told = whoever_sees(PERSON, keeping, *ready.going)
    async with telling(database, told, About.LIBRARY) as connection:
        await merging.mark(connection, PERSON, going, keeping=keeping, now=int(time.time()))
        await merge.record_merged(connection, ready, keeping=keeping, actor=actor)
    log.info("people.merge_begun", people=len(going), files=ready.weighed.files)
    return ready.weighed


async def begin_sites(
    database: Database,
    *,
    losing: list[str],
    keeping: str,
    actor: Actor,
    viewer: Viewer | None = None,
) -> site_merge.Weighed | None:
    """The press of a large merge of Sites; `BothHaveALogin` is raised before anything is marked."""
    ready = await site_merge.prepare(database, losing=losing, keeping=keeping, viewer=viewer)
    if ready is None:  # pragma: no cover (the route resolved every id a line before)
        return None
    going = [
        merging.Going(one, ready.names[one], await rows_of(database, SITE, one))
        for one in ready.going
    ]
    told = whoever_sees(SITE, keeping, *ready.going)
    async with telling(database, told, About.LIBRARY) as connection:
        await merging.mark(connection, SITE, going, keeping=keeping, now=int(time.time()))
        await site_merge.record_merged(connection, ready, keeping=keeping, actor=actor)
    log.info("sites.merge_begun", sites=len(going), files=ready.weighed.files)
    return ready.weighed
