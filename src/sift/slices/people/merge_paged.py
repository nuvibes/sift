# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large merge, carried out behind its press.

The press marks the ones going and records the merge; a task then moves their files to the
survivor a paced page per write, then what else grows with those files and what the record says of
them, and one last write per thing going folds in the rest and removes it. A page only moves rows
early: the last write is the whole merge as a small one makes it, so a row filed under the one going
meanwhile is still carried, and a stop between pages loses nothing. The grants naming one going are
forgotten once its files have moved, never in the press: a grant costs by the files it reaches.
"""

from __future__ import annotations

import time

from sift.kernel.access import (
    ObjectType,
    Repository,
    Viewer,
    gone_from_hidden,
    merge_pages,
    merged,
    merging,
    visibility_refill,
)
from sift.kernel.access.merge_pages import Moved, Paged, paced
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import (
    About,
    announce,
    announce_taken,
    telling,
    who_may_see_this_thing,
    whoever_sees,
)
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice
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
#: The fewest acts a page of the record moves: every page sums the presses its acts were in again,
#: so smaller pages of one long press cost more in all.
ACTS_LEAST = 100


def _filed(table: str, column: str, *, collides: bool = False) -> Paged:
    """A page of one table's rows of the thing going; where they can collide, the survivor's stay."""
    parts = {"TABLE": table, "COLUMN": column}
    # The `+`: found by their rowids, never by a walk of everything the one going has.
    move = "UPDATE{{OR}} {{TABLE}} SET {{COLUMN}} = ? WHERE +{{COLUMN}} = ? AND rowid IN (?*)"
    sweep = "DELETE FROM {{TABLE}} WHERE +{{COLUMN}} = ? AND rowid IN (?*)"
    return Paged(
        count=splice("SELECT COUNT(*) AS n FROM {{TABLE}} WHERE {{COLUMN}} = ?", **parts),
        page=splice("SELECT rowid FROM {{TABLE}} WHERE {{COLUMN}} = ? LIMIT ?", **parts),
        move=splice(move, OR=" OR IGNORE" if collides else "", **parts),
        sweep=splice(sweep, **parts) if collides else None,
    )


#: The tables of `merge._TABLES` a person's files are read by, each move bounded to a page.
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

#: The rest of each kind's tables that grow with its files.
_REST_PAGED: dict[str, tuple[Paged, ...]] = {
    PERSON: (
        _filed("face_references", "person_id", collides=True),
        _filed("face_confirmations", "person_id"),
        _filed("face_rejections", "person_id", collides=True),
        _filed("face_rejected", "person_id"),
        _filed("asset_person_refusals", "person_id", collides=True),
        _filed("downloads", "person_id"),
    ),
    SITE: (
        _filed("watermark_reads", "site_id"),
        _filed("people_links", "site_id"),
        _filed("downloads", "site_id"),
    ),
}

#: A twin's files, moved onto the username that survives before the twin is folded.
_FILINGS_PAGED = Paged(
    count="SELECT COUNT(*) AS n FROM asset_usernames WHERE username_id = ?",
    page="SELECT rowid FROM asset_usernames WHERE username_id = ? LIMIT ?",
    move=(
        "UPDATE OR IGNORE asset_usernames SET username_id = ? "
        "WHERE username_id = ? AND rowid IN (?*)"
    ),
    sweep="DELETE FROM asset_usernames WHERE username_id = ? AND rowid IN (?*)",
    takes=True,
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
_FILINGS_OF = (
    "SELECT COUNT(*) AS n FROM usernames u"
    " CROSS JOIN asset_usernames au ON au.username_id = u.id WHERE u.site_id = ?"
)
_GRANTED_AS = {PERSON: ObjectType.PERSON, SITE: ObjectType.SITE}
#: One being deleted is not there to merge into.
_STILL_THERE = {
    PERSON: splice(
        "SELECT 1 FROM people p WHERE p.id = ? AND {{STAYS}}",
        STAYS=merging.staying("'person'", "p.id"),
    ),
    SITE: splice(
        "SELECT 1 FROM sites s WHERE s.id = ? AND {{STAYS}}",
        STAYS=merging.staying("'site'", "s.id"),
    ),
}


async def _count(database: Database, statement: str, one: str) -> int:
    # Unpacked: every one is a bare COUNT.
    (row,) = await database.fetch_all(statement, (one,))
    return int(row["n"])


async def filed_rows_of(database: Database, kind: str, one: str) -> int:
    """How many rows that grow with its files name this one."""
    counts = [paged.count for paged in _REST_PAGED[kind]]
    counts += [paged.count for paged in _PERSON_PAGED] if kind == PERSON else [_USERNAMES_OF]
    return sum([await _count(database, count, one) for count in counts])


async def rows_of(database: Database, kind: str, one: str) -> int:
    """How many rows the pages have to move off this one."""
    return await filed_rows_of(database, kind, one) + await merged.acts_of(database, kind, one)


async def bar_of(database: Database, kind: str, one: str) -> int:
    """What a merge's bar counts: the rows to move, and a Site's files, which its usernames
    carry."""
    files = await _count(database, _FILINGS_OF, one) if kind == SITE else 0
    return await rows_of(database, kind, one) + files


async def _next_username(database: Database, *, losing: str, keeping: str) -> int | None:
    """Move the next username with no twin onto the surviving Site in one write; how many files it
    carried, or None where none is left."""
    bound = {"losing": losing, "keeping": keeping, "most": 1}
    async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
        gone = list(await connection.execute_fetchall(_MOVE_SOME_USERNAMES, bound))
        if not gone:
            return None
        announce_taken(EVERY_ADMIN)
        (files,) = await connection.execute_fetchall(_FILINGS_PAGED.count, (gone[0]["id"],))
        return int(files["n"])


async def _tables(
    database: Database,
    pacer: PagePacer,
    tables: tuple[Paged, ...],
    *,
    losing: str,
    keeping: str,
    moved: Moved,
) -> None:
    for paged in tables:

        async def page(size: int, paged: Paged = paged) -> int:
            return await merge_pages.page_of(
                database, paged, losing=losing, keeping=keeping, size=size
            )

        await paced(pacer, page, moved)


async def _person_pages(
    database: Database, pacer: PagePacer, *, losing: str, keeping: str, moved: Moved
) -> None:
    await _tables(database, pacer, _PERSON_PAGED, losing=losing, keeping=keeping, moved=moved)


async def _site_pages(
    database: Database, pacer: PagePacer, *, losing: str, keeping: str, moved: Moved
) -> None:
    pair = {"losing": losing, "keeping": keeping}
    for twin in await database.fetch_all(site_merge._TWINNED, pair):
        gone, keep = str(twin["gone_id"]), str(twin["keep_id"])

        async def filings(size: int, gone: str = gone, keep: str = keep) -> int:
            return await merge_pages.page_of(
                database, _FILINGS_PAGED, losing=gone, keeping=keep, size=size
            )

        await paced(pacer, filings, moved)
        await visibility_refill.until_no_move_waits(database)
        async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
            await site_merge.fold_twin(connection, gone=gone, keep=keep)
        await moved(1)

    #: The files of the username moved last, on the bar as they are settled.
    settling = 0

    async def settled(files: int) -> None:
        nonlocal settling
        mine = min(files, settling)
        settling -= mine
        if mine:
            await moved(mine)

    async def usernames(_size: int) -> int:
        nonlocal settling
        # Nobody waits for this move, so the files of the one before are settled first: past the
        # most moves kept, a username's own write would read them all.
        await visibility_refill.until_no_move_waits(database, settled)
        # Those few that waited for no page.
        await settled(settling)
        files = await _next_username(database, losing=losing, keeping=keeping)
        settling = files or 0
        return 0 if files is None else 1

    # A username moves with all its files, so each is a write of its own.
    await paced(PagePacer(1, most=1), usernames, moved)


def _acts_pacer() -> PagePacer:
    return PagePacer(ACTS_LEAST, most=PAGE_MOST, least=ACTS_LEAST, apart=True)


async def _acts(
    database: Database, kind: str, one: merging.Going, *, keeping: str, moved: Moved
) -> None:
    """What the record says of the one going, re-pointed to the survivor a page a write."""

    async def page(size: int) -> int:
        async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
            return await merged.follow_page(
                connection, kind=kind, losing=one.id, keeping=keeping, name=one.name, most=size
            )

    await paced(_acts_pacer(), page, moved)


async def _let_go(database: Database, kind: str, keeping: str, going: list[merging.Going]) -> None:
    """The survivor was deleted: each one going stays, with what the record says of it."""

    async def nothing(_rows: int) -> None:
        return None

    for one in going:

        async def page(size: int, losing: str = one.id) -> int:
            async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
                return await merged.come_back_page(
                    connection, kind=kind, losing=losing, keeping=keeping, most=size
                )

        await paced(_acts_pacer(), page, nothing)
    async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
        await merging.let_go(connection, kind, keeping)


async def _finish(database: Database, kind: str, one: merging.Going, *, keeping: str) -> None:
    """The last write for one thing going: the whole merge of what is left, its row, its mark."""
    async with database.write() as connection:
        if kind == PERSON:
            await merge._one_into(
                connection, losing=one.id, keeping=keeping, name=one.name, covered=True
            )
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
        await _let_go(database, kind, keeping, going)
        log.warning("people.merge_survivor_gone", kind=kind, left=len(going))
        return 0
    pacer = PagePacer(PAGE_FIRST, most=PAGE_MOST)
    pages = _person_pages if kind == PERSON else _site_pages
    for one in going:
        # Before a file or an act of it moves: from here nothing else says whose Hidden held it.
        async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
            await gone_from_hidden.goes(connection, kind, one.id)
        await pages(database, pacer, losing=one.id, keeping=keeping, moved=moved)
        # The row going is what a waiting move's files are read through: its pages end first.
        await visibility_refill.until_no_move_waits(database)
        # While the mark stands, so a stop here is taken up again; it only removes access.
        await access.forget_object(_GRANTED_AS[kind], one.id)
        rest = _REST_PAGED[kind]
        await _tables(database, pacer, rest, losing=one.id, keeping=keeping, moved=moved)
        await _acts(database, kind, one, keeping=keeping, moved=moved)
        if kind == PERSON:
            async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
                await merge.take_cover(connection, losing=one.id, keeping=keeping)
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
        merging.Going(one, ready.names[one], await bar_of(database, PERSON, one))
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
        merging.Going(one, ready.names[one], await bar_of(database, SITE, one))
        for one in ready.going
    ]
    told = whoever_sees(SITE, keeping, *ready.going)
    async with telling(database, told, About.LIBRARY) as connection:
        await merging.mark(connection, SITE, going, keeping=keeping, now=int(time.time()))
        await site_merge.record_merged(connection, ready, keeping=keeping, actor=actor)
    log.info("sites.merge_begun", sites=len(going), files=ready.weighed.files)
    return ready.weighed
