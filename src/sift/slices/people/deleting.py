# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Final

from sift.kernel.access import ObjectType, Repository, merging, visibility_moving, visibility_refill
from sift.kernel.access.history_events import FEED_FOLD_SHOWN
from sift.kernel.access.merge_pages import Moved, paced
from sift.kernel.access.sites import SITE_REACH
from sift.kernel.access.visibility_withdrawing import withdrawn_first
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_taken, telling, whoever_sees
from sift.kernel.db import Connection, Database, in_clause
from sift.kernel.db_writer import PagePacer
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import Subject, SubjectKind
from sift.slices.people.merge_paged import PERSON, SITE

log = get_logger(__name__)

MOST_WHILE_WAITING: Final = 30
MOST_OTHER_ROWS: Final = 300

PAGE_FIRST: Final = 5
PAGE_MOST: Final = 1_000


@dataclass(frozen=True, slots=True)
class _Rows:
    count: str
    page: str
    go: str
    files: bool = False


def _rows(table: str, column: str, *, stay: bool = False, files: bool = False) -> _Rows:
    go = "UPDATE {{TABLE}} SET {{COLUMN}} = NULL" if stay else "DELETE FROM {{TABLE}}"
    ending = " WHERE +{{COLUMN}} = ? AND rowid IN (?*)" + (" RETURNING asset_id" if files else "")
    parts = {"TABLE": table, "COLUMN": column}
    return _Rows(
        count=splice("SELECT COUNT(*) AS n FROM {{TABLE}} WHERE {{COLUMN}} = ?", **parts),
        page=splice("SELECT rowid FROM {{TABLE}} WHERE {{COLUMN}} = ? LIMIT ?", **parts),
        go=splice(go + ending, **parts),
        files=files,
    )


_PAGED: Final[dict[str, tuple[_Rows, ...]]] = {
    PERSON: (
        _rows("asset_people", "person_id", files=True),
        _rows("face_tracks", "person_id", stay=True),
        _rows("face_asset_people", "person_id"),
        _rows("face_references", "person_id"),
        _rows("face_confirmations", "person_id"),
        _rows("face_rejections", "person_id"),
        _rows("face_rejected", "person_id"),
        _rows("asset_person_refusals", "person_id"),
        _rows("downloads", "person_id", stay=True),
    ),
    SITE: (
        _Rows(
            count="SELECT COUNT(*) AS n FROM asset_usernames au"
            " JOIN usernames u ON u.id = au.username_id WHERE u.site_id = ?",
            page="SELECT au.rowid FROM usernames u"
            " CROSS JOIN asset_usernames au ON au.username_id = u.id WHERE u.site_id = ? LIMIT ?",
            go="DELETE FROM asset_usernames"
            " WHERE +username_id IN (SELECT id FROM usernames WHERE site_id = ?)"
            " AND rowid IN (?*) RETURNING asset_id",
            files=True,
        ),
        _rows("watermark_reads", "site_id", stay=True),
        _rows("people_links", "site_id", stay=True),
        _rows("downloads", "site_id", stay=True),
        _rows("usernames", "site_id"),
    ),
}

_CLEARED: Final = {
    PERSON: (
        "DELETE FROM people_aliases WHERE person_id = ?",
        "DELETE FROM people_links WHERE person_id = ?",
        "DELETE FROM folder_people WHERE person_id = ?",
        "DELETE FROM folder_claims WHERE person_id = ?",
        "DELETE FROM folder_refusals WHERE person_id = ?",
        "DELETE FROM face_pile_proposals WHERE person_id = ?",
        "DELETE FROM face_starter_refusals WHERE person_id = ?",
        "DELETE FROM face_pair_answers WHERE person_id = ?1 OR other_person_id = ?1",
        "UPDATE usernames SET person_id = NULL WHERE person_id = ?",
        "UPDATE people SET cover_by_default = NULL WHERE id = ? AND cover_by_default IS NOT NULL",
    ),
    SITE: (
        "DELETE FROM site_aliases WHERE site_id = ?",
        "DELETE FROM site_links WHERE site_id = ?",
        "DELETE FROM download_sites WHERE site_id = ?",
        "DELETE FROM site_connections WHERE site_id = ?",
    ),
}

_TABLE: Final = {PERSON: "people", SITE: "sites"}
_GRANTED_AS: Final = {PERSON: ObjectType.PERSON, SITE: ObjectType.SITE}
_NAMED_AS: Final[dict[str, SubjectKind]] = {PERSON: "person", SITE: "site"}

_FREE_THE_NAME: Final = {
    kind: splice(
        """
UPDATE {{TABLE}} SET name = rtrim(name) || printf('%*s', 1 + (
         SELECT MAX(length(t.name) - length(rtrim(t.name))) FROM {{TABLE}} t
          WHERE rtrim(t.name) = rtrim({{TABLE}}.name) COLLATE NOCASE), '')
 WHERE id = ?""",
        TABLE=table,
    )
    for kind, table in _TABLE.items()
}
_THERE: Final = {
    kind: splice(
        "SELECT t.name AS name FROM {{TABLE}} t WHERE t.id = ? AND {{NOT_GOING}}",
        TABLE=table,
        NOT_GOING=merging.not_going(f"'{kind}'", "t.id"),
    )
    for kind, table in _TABLE.items()
}
_REMOVE: Final = {
    PERSON: "DELETE FROM people WHERE id = ?",
    SITE: "DELETE FROM sites WHERE id = ?",
}

_FILES_OF: Final = {
    PERSON: "SELECT COUNT(*) AS n FROM asset_people WHERE person_id = ?",
    SITE: "SELECT COUNT(DISTINCT au.asset_id) AS n FROM usernames u"
    " JOIN asset_usernames au ON au.username_id = u.id WHERE u.site_id = ?",
}
_FIRST_FILES = "SELECT asset_id FROM asset_people WHERE person_id = ? ORDER BY asset_id LIMIT ?"
_USERNAMES_OF = "SELECT id FROM usernames WHERE site_id = ?"
_CHILDREN = "SELECT id FROM sites WHERE parent_id = ? ORDER BY id"
_NO_PARENT = "UPDATE sites SET parent_id = NULL WHERE id = ? AND parent_id = ?"
_FILED_AT_ALL: Final = {
    PERSON: "SELECT asset_id FROM asset_people WHERE person_id = ?",
    SITE: "SELECT DISTINCT au.asset_id AS asset_id FROM usernames u"
    " JOIN asset_usernames au ON au.username_id = u.id WHERE u.site_id = ?",
}


_SETTLED: Final = {
    PERSON: "SELECT COUNT(*) AS n FROM (SELECT 1 FROM asset_people WHERE person_id = ? LIMIT ?)",
    SITE: splice(
        "SELECT COUNT(*) AS n FROM (SELECT 1 FROM ({{SITE_REACH}}) reach"
        " CROSS JOIN usernames u ON u.site_id = reach.site_id"
        " CROSS JOIN asset_usernames au ON au.username_id = u.id"
        " WHERE reach.ancestor_id = ? LIMIT ?)",
        SITE_REACH=SITE_REACH,
    ),
}


@dataclass(slots=True)
class LetGo:
    rows: int = 0
    files: set[str] = field(default_factory=set)


async def _count(database: Database, statement: str, one: str) -> int:
    (row,) = await database.fetch_all(statement, (one,))
    return int(row["n"])


async def rows_of(database: Database, kind: str, one: str) -> int:
    return sum([await _count(database, each.count, one) for each in _PAGED[kind]])


async def files_of(database: Database, kind: str, one: str) -> list[str]:
    return [str(row["asset_id"]) for row in await database.fetch_all(_FILED_AT_ALL[kind], (one,))]


async def small(database: Database, kind: str, one: str) -> bool:
    if await database.fetch_one(visibility_moving.ANY_WAITING) is not None:
        return False
    (files,) = await database.fetch_all(_SETTLED[kind], (one, MOST_WHILE_WAITING + 1))
    if int(files["n"]) > MOST_WHILE_WAITING:
        return False
    return await rows_of(database, kind, one) <= MOST_WHILE_WAITING + MOST_OTHER_ROWS


async def _said(connection: Connection, kind: str, one: str) -> str | None:
    (on,) = await connection.execute_fetchall(_FILES_OF[kind], (one,))
    if not int(on["n"]):
        return None
    if kind == SITE:
        return json.dumps({"filed": int(on["n"])})
    first = await connection.execute_fetchall(_FIRST_FILES, (one, FEED_FOLD_SHOWN))
    return json.dumps({"was_on": int(on["n"]), "files": [str(row["asset_id"]) for row in first]})


async def begin(database: Database, kind: str, one: str, *, actor: Actor) -> bool:
    rows = await rows_of(database, kind, one)
    async with telling(database, whoever_sees(kind, one), About.LIBRARY) as connection:
        there = list(await connection.execute_fetchall(_THERE[kind], (one,)))
        if not there:
            return False
        name = str(there[0]["name"])
        payload = await _said(connection, kind, one)
        under = (
            [str(row["id"]) for row in await connection.execute_fetchall(_USERNAMES_OF, (one,))]
            if kind == SITE
            else []
        )
        going = merging.Going(one, name, rows)
        await merging.mark_deleting(connection, kind, going, under=under, now=int(time.time()))
        for statement in _CLEARED[kind]:
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(statement, (one,))
        await connection.execute(_FREE_THE_NAME[kind], (one,))
        await record_event(
            connection,
            actor=actor,
            verb="deleted",
            subject=Subject(kind=_NAMED_AS[kind], id=one, name=name),
            payload=payload,
        )
    log.info("people.delete_begun", kind=kind, id=one, rows=rows)
    return True


async def _page_of(
    database: Database, kind: str, rows: _Rows, one: str, size: int, let_go: LetGo
) -> int:
    async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
        found = await connection.execute_fetchall(rows.page, (one, size))
        keys = [row[0] for row in found]
        if not keys:
            return 0
        sql, values = in_clause(rows.go, keys)
        gone = await connection.execute_fetchall(sql, [one, *values])
        if rows.files:
            let_go.files.update(str(row["asset_id"]) for row in gone)
            announce_taken(EVERY_ADMIN)
    let_go.rows += len(keys)
    return len(keys)


async def _part_from_its_children(database: Database, site_id: str) -> None:
    for row in await database.fetch_all(_CHILDREN, (site_id,)):
        child = str(row["id"])
        await visibility_refill.until_no_move_waits(database)
        async with (
            withdrawn_first(database, SITE, child, None),
            telling(database, EVERY_ADMIN, About.LIBRARY) as connection,
        ):
            await connection.execute(_NO_PARENT, (child, site_id))


async def _remove(database: Database, kind: str, one: str) -> bool:
    async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
        for rows in _PAGED[kind]:
            more = await connection.execute_fetchall(rows.page, (one, PAGE_FIRST + 1))
            if len(list(more)) > PAGE_FIRST:
                return False
        if kind == SITE and list(await connection.execute_fetchall(_CHILDREN, (one,))):
            return False
        await connection.execute(_REMOVE[kind], (one,))
        await merging.deleted(connection, kind, one)
        announce_taken(EVERY_ADMIN)
    return True


async def carry_out(
    database: Database,
    access: Repository,
    kind: str,
    one: str,
    *,
    moved: Moved,
) -> LetGo:
    let_go = LetGo()
    while True:
        if kind == SITE:
            await _part_from_its_children(database, one)
        for rows in _PAGED[kind]:
            if await database.fetch_one(rows.page, (one, 1)) is None:
                continue
            await visibility_refill.until_no_move_waits(database)

            async def page(size: int, rows: _Rows = rows) -> int:
                return await _page_of(database, kind, rows, one, size, let_go)

            await paced(PagePacer(PAGE_FIRST, most=PAGE_MOST), page, moved)
        await access.forget_object(_GRANTED_AS[kind], one)
        await visibility_refill.until_no_move_waits(database)
        if await _remove(database, kind, one):
            log.info("people.deleted", kind=kind, id=one, files=len(let_go.files))
            return let_go
