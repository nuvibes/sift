# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from asyncio import sleep
from collections.abc import Sequence
from typing import Any

from sift.kernel.access.filter_parts import ALIAS_OF_A_PERSON_ON, ALIAS_OF_A_SITE_ON
from sift.kernel.access.merging import staying
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PRESS_FIRST_PAGE, PagePacer
from sift.kernel.forgetting import register_forgetting
from sift.kernel.sql_splice import splice

BATCH = 500

NAMED_FIRST_PAGE = PRESS_FIRST_PAGE

SWEEP_FIRST_PAGE = 5_000
SWEEP_MOST_PAGE = 100_000


INDEXED_RECORD_FIELDS: frozenset[str] = frozenset({"title", "music"})

_TEXT_OF_ASSETS = """
SELECT a.id AS asset_id,
       COALESCE(a.title, '') AS title,
       COALESCE(a.music, '') AS music,
       COALESCE(a.original_filename, '') AS filename,
       COALESCE((SELECT group_concat(l.rel_path, ' ')
                   FROM asset_locations l WHERE l.asset_id = a.id), '') AS path,
       COALESCE((SELECT group_concat(words.name, ' ') FROM (
                   SELECT DISTINCT t.name AS name
                     FROM asset_tags at JOIN tags t ON t.id = at.tag_id
                    WHERE at.asset_id = a.id
                   UNION
                   SELECT DISTINCT ta.alias AS name
                     FROM asset_tags at JOIN tag_aliases ta ON ta.tag_id = at.tag_id
                    WHERE at.asset_id = a.id) AS words), '') AS tags,
       COALESCE((SELECT group_concat(names.name, ' ') FROM (
                   SELECT p.name AS name
                     FROM asset_people ap JOIN people p ON p.id = ap.person_id
                    WHERE ap.asset_id = a.id AND {{PERSON_STAYS}}
                    UNION
                   SELECT al.alias
                     FROM {{OF_A_PERSON}}
                    WHERE ap.asset_id = a.id) AS names), '') AS people,
       COALESCE((SELECT group_concat(named.name, ' ') FROM (
                   SELECT u.name AS name
                     FROM asset_usernames au JOIN usernames u ON u.id = au.username_id
                    WHERE au.asset_id = a.id AND {{USERNAME_STAYS}}
                    UNION
                   SELECT u.display_name
                     FROM asset_usernames au JOIN usernames u ON u.id = au.username_id
                    WHERE au.asset_id = a.id AND u.display_name IS NOT NULL
                      AND {{USERNAME_STAYS}}) AS named), '')
         AS usernames,
       COALESCE((SELECT group_concat(c.name, ' ')
                   FROM collection_items ci JOIN collections c ON c.id = ci.collection_id
                  WHERE ci.asset_id = a.id
                    AND NOT EXISTS (SELECT 1 FROM users cu
                                     WHERE cu.id = c.owner_id AND cu.role <> 'admin')), '')
         AS collections,
       COALESCE((SELECT group_concat(sites.name, ' ') FROM (
                   SELECT DISTINCT pl.name AS name
                     FROM asset_usernames aa
                     JOIN usernames ac ON ac.id = aa.username_id
                     JOIN sites pl ON pl.id = ac.site_id
                    WHERE aa.asset_id = a.id AND {{SITE_STAYS}}
                   UNION
                   SELECT DISTINCT pa.alias AS name
                     FROM {{OF_A_SITE}}
                    WHERE aa.asset_id = a.id) AS sites), '') AS sites
  FROM assets a
 WHERE {{WHICH}}
"""


def _text_of(which: str) -> str:
    return splice(
        _TEXT_OF_ASSETS,
        OF_A_PERSON=ALIAS_OF_A_PERSON_ON,
        OF_A_SITE=ALIAS_OF_A_SITE_ON,
        PERSON_STAYS=staying("'person'", "p.id"),
        USERNAME_STAYS=staying("'username'", "u.id"),
        SITE_STAYS=staying("'site'", "pl.id"),
        WHICH=which,
    )


_TEXT_OF_NAMED = _text_of("a.id IN (SELECT value FROM json_each(:asset_ids)) ORDER BY a.id")
_TEXT_AFTER = _text_of("a.id > :after ORDER BY a.id LIMIT :limit")

_DELETE_ROWS = """
DELETE FROM assets_fts
 WHERE rowid IN (SELECT fts_rowid FROM assets_fts_rows
                  WHERE asset_id IN (SELECT value FROM json_each(?)))
"""
_FORGET_ROWS = "DELETE FROM assets_fts_rows WHERE asset_id IN (SELECT value FROM json_each(?))"
_REMEMBER_ROWS = """
INSERT INTO assets_fts_rows (asset_id, fts_rowid)
SELECT json_extract(value, '$[0]'), json_extract(value, '$[1]') FROM json_each(?)
"""

_INSERT_ROW = """
INSERT INTO assets_fts
       (asset_id, title, filename, path, tags, people, usernames, collections, sites, music)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

_UNINDEXED_COUNT = "SELECT n FROM search_unindexed WHERE id = 1"

_NOT_YET_INDEXED = """
SELECT a.id FROM assets a
 WHERE NOT EXISTS (SELECT 1 FROM assets_fts_rows m WHERE m.asset_id = a.id)
 LIMIT :limit
"""

# quirk: NOT IN matches nothing when its list holds one NULL
_DELETE_ORPHANS = """
DELETE FROM assets_fts
 WHERE rowid IN (SELECT m.fts_rowid FROM assets_fts_rows m
                  WHERE NOT EXISTS (SELECT 1 FROM assets a WHERE a.id = m.asset_id))
"""

_FORGET_ORPHANS = """
DELETE FROM assets_fts_rows
 WHERE NOT EXISTS (SELECT 1 FROM assets a WHERE a.id = assets_fts_rows.asset_id)
"""

_WINDOW_END = """
SELECT MAX(at) AS last FROM (SELECT m.rowid AS at FROM assets_fts_rows m
                              WHERE m.rowid > :after ORDER BY m.rowid LIMIT :limit)
"""

_ORPHANS_IN = """
SELECT m.asset_id AS asset_id FROM assets_fts_rows m
 WHERE m.rowid > :after AND m.rowid <= :last
   AND NOT EXISTS (SELECT 1 FROM assets a WHERE a.id = m.asset_id)
"""


async def index_assets(
    database: Database,
    *,
    asset_id: str | None = None,
    asset_ids: Sequence[str] | None = None,
    rebuild: bool = False,
) -> int:
    if rebuild:
        return await _rebuild(database)
    if asset_id is not None or asset_ids is not None:
        named = [asset_id] if asset_id is not None else list(dict.fromkeys(asset_ids or ()))
        return await _index_named(database, named)
    async with database.write() as connection:
        written = await _write_every(connection)
        await _sweep_orphans(connection)
    return written


async def _index_named(database: Database, named: Sequence[str]) -> int:
    pacer = PagePacer(NAMED_FIRST_PAGE, most=BATCH)
    written = 0
    at = 0
    while at < len(named):
        page = named[at : at + pacer.size]
        at += len(page)
        async with database.write() as connection:
            began = time.monotonic()
            written += await _write_named(connection, page)
        pacer.held((time.monotonic() - began) * 1000)
        if at < len(named):
            await sleep(pacer.pause)
    return written


async def _rebuild(database: Database) -> int:
    pacer = PagePacer(NAMED_FIRST_PAGE, most=BATCH)
    written = 0
    after = ""
    while True:
        limit = pacer.size
        async with database.write() as connection:
            began = time.monotonic()
            rows = await _read_after(connection, after, limit)
            await _write_page(connection, rows)
        written += len(rows)
        if len(rows) < limit:
            break
        after = str(rows[-1]["asset_id"])
        pacer.held((time.monotonic() - began) * 1000)
        await sleep(pacer.pause)
    await sweep_orphans(database)
    return written


async def index_on(connection: Connection, asset_ids: Sequence[str]) -> int:
    written = 0
    for at in range(0, len(asset_ids), BATCH):
        written += await _write_named(connection, asset_ids[at : at + BATCH])
    return written


async def _write_named(connection: Connection, asset_ids: Sequence[str]) -> int:
    rows = await _read_named(connection, asset_ids)
    await _write_page(connection, rows, named=asset_ids)
    return len(rows)


async def _read_named(connection: Connection, asset_ids: Sequence[str]) -> list[Any]:
    named = {"asset_ids": json.dumps(list(asset_ids))}
    return list(await connection.execute_fetchall(_TEXT_OF_NAMED, named))


async def _read_after(connection: Connection, after: str, limit: int) -> list[Any]:
    page = {"after": after, "limit": limit}
    return list(await connection.execute_fetchall(_TEXT_AFTER, page))


async def _write_every(connection: Connection) -> int:
    written = 0
    after = ""
    while True:
        rows = await _read_after(connection, after, BATCH)
        await _write_page(connection, rows)
        written += len(rows)
        if len(rows) < BATCH:
            return written
        after = str(rows[-1]["asset_id"])


async def sweep_orphans(database: Database) -> None:
    pacer = PagePacer(SWEEP_FIRST_PAGE, most=SWEEP_MOST_PAGE)
    after = 0
    while True:
        async with database.write() as connection:
            began = time.monotonic()
            ends = list(
                await connection.execute_fetchall(
                    _WINDOW_END, {"after": after, "limit": pacer.size}
                )
            )
            last = ends[0]["last"] if ends else None
            if last is None:
                return
            gone = await connection.execute_fetchall(_ORPHANS_IN, {"after": after, "last": last})
            await _write_page(connection, [], named=[str(r["asset_id"]) for r in gone])
        after = int(last)
        pacer.held((time.monotonic() - began) * 1000)
        await sleep(pacer.pause)


async def _sweep_orphans(connection: Connection) -> None:
    await connection.execute(_DELETE_ORPHANS)
    await connection.execute(_FORGET_ORPHANS)


async def _write_page(
    connection: Connection, rows: Sequence[Any], *, named: Sequence[str] = ()
) -> None:
    # quirk: FTS5 flushes its pending rows each time a trigger writes between two of its inserts
    if rows or named:
        ids = json.dumps(list(named) or [str(row["asset_id"]) for row in rows])
        await connection.execute(_DELETE_ROWS, (ids,))
        await connection.execute(_FORGET_ROWS, (ids,))
    rowids: list[tuple[str, int]] = []
    for row in rows:
        cursor = await connection.execute(
            _INSERT_ROW,
            (
                row["asset_id"],
                row["title"],
                row["filename"],
                row["path"],
                row["tags"],
                row["people"],
                row["usernames"],
                row["collections"],
                row["sites"],
                row["music"],
            ),
        )
        rowids.append((str(row["asset_id"]), int(cursor.lastrowid or 0)))
    if rowids:
        await connection.execute(_REMEMBER_ROWS, (json.dumps(rowids),))


async def unindexed_count(database: Database) -> int:
    rows = await database.fetch_all(_UNINDEXED_COUNT)
    return max(0, int(rows[0]["n"])) if rows else 0


async def anything_unindexed(database: Database) -> bool:
    return await unindexed_count(database) > 0


async def index_new_assets(database: Database, *, limit: int = 2_000) -> int:
    rows = await database.fetch_all(_NOT_YET_INDEXED, {"limit": limit})
    return await _index_named(database, [str(row["id"]) for row in rows])


class _ForgetFromSearch:
    name = "search-index"

    tables = ("assets_fts", "assets_fts_rows")

    def __init__(self, database: Database) -> None:
        self._database = database

    async def forget(self, asset_ids: Sequence[str]) -> int:
        await index_assets(self._database, asset_ids=list(asset_ids))
        return len(asset_ids)


register_forgetting(_ForgetFromSearch.name, _ForgetFromSearch.tables, _ForgetFromSearch)
