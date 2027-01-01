# SPDX-License-Identifier: AGPL-3.0-or-later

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

MOST_WHILE_WAITING = 100

PAGE_FIRST = 20
PAGE_MOST = 1_000
ACTS_LEAST = 100


def _filed(table: str, column: str, *, collides: bool = False) -> Paged:
    parts = {"TABLE": table, "COLUMN": column}
    move = "UPDATE{{OR}} {{TABLE}} SET {{COLUMN}} = ? WHERE +{{COLUMN}} = ? AND rowid IN (?*)"
    sweep = "DELETE FROM {{TABLE}} WHERE +{{COLUMN}} = ? AND rowid IN (?*)"
    return Paged(
        count=splice("SELECT COUNT(*) AS n FROM {{TABLE}} WHERE {{COLUMN}} = ?", **parts),
        page=splice("SELECT rowid FROM {{TABLE}} WHERE {{COLUMN}} = ? LIMIT ?", **parts),
        move=splice(move, OR=" OR IGNORE" if collides else "", **parts),
        sweep=splice(sweep, **parts) if collides else None,
    )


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
    (row,) = await database.fetch_all(statement, (one,))
    return int(row["n"])


async def filed_rows_of(database: Database, kind: str, one: str) -> int:
    counts = [paged.count for paged in _REST_PAGED[kind]]
    counts += [paged.count for paged in _PERSON_PAGED] if kind == PERSON else [_USERNAMES_OF]
    return sum([await _count(database, count, one) for count in counts])


async def rows_of(database: Database, kind: str, one: str) -> int:
    return await filed_rows_of(database, kind, one) + await merged.acts_of(database, kind, one)


async def bar_of(database: Database, kind: str, one: str) -> int:
    files = await _count(database, _FILINGS_OF, one) if kind == SITE else 0
    return await rows_of(database, kind, one) + files


async def _next_username(database: Database, *, losing: str, keeping: str) -> int | None:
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

    settling = 0

    async def settled(files: int) -> None:
        nonlocal settling
        mine = min(files, settling)
        settling -= mine
        if mine:
            await moved(mine)

    async def usernames(_size: int) -> int:
        nonlocal settling
        await visibility_refill.until_no_move_waits(database, settled)
        await settled(settling)
        files = await _next_username(database, losing=losing, keeping=keeping)
        settling = files or 0
        return 0 if files is None else 1

    await paced(PagePacer(1, most=1), usernames, moved)


def _acts_pacer() -> PagePacer:
    return PagePacer(ACTS_LEAST, most=PAGE_MOST, least=ACTS_LEAST, apart=True)


async def _acts(
    database: Database, kind: str, one: merging.Going, *, keeping: str, moved: Moved
) -> None:

    async def page(size: int) -> int:
        async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
            return await merged.follow_page(
                connection, kind=kind, losing=one.id, keeping=keeping, name=one.name, most=size
            )

    await paced(_acts_pacer(), page, moved)


async def _let_go(database: Database, kind: str, keeping: str, going: list[merging.Going]) -> None:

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
    async with database.write() as connection:
        if kind == PERSON:
            await merge._one_into(
                connection, losing=one.id, keeping=keeping, name=one.name, covered=True
            )
        else:
            await site_merge._one_into(connection, losing=one.id, keeping=keeping, name=one.name)
        await merging.done(connection, kind, one.id)
        announce(await who_may_see_this_thing(connection, kind, keeping), About.LIBRARY)


async def carry_out(
    database: Database, access: Repository, kind: str, keeping: str, *, moved: Moved
) -> int:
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
        async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
            await gone_from_hidden.goes(connection, kind, one.id)
        await pages(database, pacer, losing=one.id, keeping=keeping, moved=moved)
        await visibility_refill.until_no_move_waits(database)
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
    ready = await merge.prepare(database, losing=losing, keeping=keeping, viewer=viewer)
    if ready is None:  # pragma: no cover
        return None
    going = [
        merging.Going(one, ready.names[one], await bar_of(database, PERSON, one))
        for one in ready.going
    ]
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
    ready = await site_merge.prepare(database, losing=losing, keeping=keeping, viewer=viewer)
    if ready is None:  # pragma: no cover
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
