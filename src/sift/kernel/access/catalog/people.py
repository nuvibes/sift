# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections.abc import Sequence

from sift.kernel.access.alias_sources import alias_held, reader
from sift.kernel.access.catalog.made import Made
from sift.kernel.access.viewer import Viewer
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.sorting import sort_key
from sift.kernel.sql_splice import splice
from sift.kernel.text import clean_stored_text, clean_token_text

_PEOPLE_NAMED = splice(
    """
SELECT id FROM people WHERE name = :term COLLATE NOCASE
UNION
SELECT al.person_id FROM people_aliases al
 WHERE al.alias = :term COLLATE NOCASE AND NOT {{HELD}}
""",
    HELD=alias_held("person", "al"),
)

_INSERT_PERSON = (
    "INSERT INTO people"
    " (id, name, name_sort, created_at, created_by_kind, created_by_via, created_by_user_id)"
    " VALUES (?, ?, ?, ?, ?, ?, ?)"
)

_GIVE_PERSON_A_COVER = (
    "UPDATE people SET cover_asset_id = ? "
    "WHERE id = ? AND cover_asset_id IS NULL AND cover_upload_id IS NULL"
)

_REFUSE_PERSON = (
    "INSERT INTO asset_person_refusals (asset_id, person_id, refused_at) VALUES (?, ?, ?) "
    "ON CONFLICT(asset_id, person_id) DO UPDATE SET refused_at = excluded.refused_at"
)

_UNREFUSE_PERSON = "DELETE FROM asset_person_refusals WHERE asset_id = ? AND person_id = ?"

_REFUSED_FOR_PERSON = "SELECT asset_id FROM asset_person_refusals WHERE person_id = ?"
_REFUSED_ON_FILES = (
    "SELECT r.asset_id, r.person_id FROM json_each(?) f"
    " CROSS JOIN asset_person_refusals r ON r.asset_id = f.value"
)

_LINK_ASSET_PERSON = (
    "INSERT INTO asset_people (asset_id, person_id, source, decided_at, box_id)"
    " VALUES (?, ?, ?, ?, ?) "
    "ON CONFLICT(asset_id, person_id) DO NOTHING"
)


_INSERT_ALIAS = (
    "INSERT INTO people_aliases (id, person_id, alias, alias_sort, added_at)"
    " VALUES (?, ?, ?, ?, ?) "
    "ON CONFLICT(person_id, alias COLLATE NOCASE) DO NOTHING"
)

_LINK_USERNAME_PERSON = "UPDATE usernames SET person_id = ? WHERE id = ? AND person_id IS NULL"

_UNLINK_ASSET_PERSON = "DELETE FROM asset_people WHERE asset_id = ? AND person_id = ?"
_REMOVE_ALIAS = "DELETE FROM people_aliases WHERE person_id = ? AND alias = ? COLLATE NOCASE"
_UNLINK_USERNAME_PERSON = "UPDATE usernames SET person_id = NULL WHERE id = ? AND person_id = ?"
_REMOVE_PERSON = "DELETE FROM people WHERE id = ?"

_PERSON_HAS_FILES = "SELECT COUNT(*) AS total FROM asset_people WHERE person_id = ?"
_PERSON_HAS_ALIASES = "SELECT COUNT(*) AS total FROM people_aliases WHERE person_id = ?"
_PERSON_HAS_USERNAMES = "SELECT COUNT(*) AS total FROM usernames WHERE person_id = ?"


async def people_named(db: Database, term: str, viewer: Viewer | None = None) -> list[str]:
    cleaned = clean_token_text(term).strip()
    if not cleaned:
        return []
    rows = await db.fetch_all(_PEOPLE_NAMED, {**reader(viewer), "term": cleaned})
    return [str(row["id"]) for row in rows]


async def attribute_to_person(
    db: Database,
    *,
    asset_id: str,
    name: str,
    username_id: str | None = None,
    create_if_unknown: bool = False,
    made: Made,
) -> str | None:
    found = await people_named(db, name)
    if len(found) > 1:
        return None
    if not found and not create_if_unknown:
        return None

    if found:
        person_id = found[0]
    else:
        person_id = new_id()
        person_name = clean_stored_text(name).strip()
        if not person_name:
            return None

    async with telling(db, EVERY_ADMIN, About.LIBRARY) as connection:
        if not found:
            await connection.execute(
                _INSERT_PERSON,
                (
                    person_id,
                    person_name,
                    sort_key(person_name),
                    int(time.time()),
                    made.kind,
                    made.via,
                    made.user_id,
                ),
            )
        await connection.execute(
            _LINK_ASSET_PERSON, (asset_id, person_id, None, int(time.time()), None)
        )
        if username_id is not None:
            await connection.execute(_LINK_USERNAME_PERSON, (person_id, username_id))
    return person_id


async def people_named_on(
    connection: Connection, term: str, viewer: Viewer | None = None
) -> list[str]:
    cleaned = clean_token_text(term).strip()
    if not cleaned:
        return []
    bound = {**reader(viewer), "term": cleaned}
    rows = await (await connection.execute(_PEOPLE_NAMED, bound)).fetchall()
    return [str(row["id"]) for row in rows]


async def create_person_on(connection: Connection, name: str, *, made: Made) -> str | None:
    cleaned = clean_stored_text(name).strip()
    if not cleaned:
        return None
    person_id = new_id()
    await connection.execute(
        _INSERT_PERSON,
        (
            person_id,
            cleaned,
            sort_key(cleaned),
            int(time.time()),
            made.kind,
            made.via,
            made.user_id,
        ),
    )
    return person_id


async def give_person_a_cover_on(connection: Connection, *, person_id: str, asset_id: str) -> bool:
    if not person_id or not asset_id:
        return False
    cursor = await connection.execute(_GIVE_PERSON_A_COVER, (asset_id, person_id))
    return bool(cursor.rowcount)


async def attribute_assets_on(
    connection: Connection,
    *,
    asset_ids: Sequence[str],
    person_id: str,
    source: str | None = None,
) -> int:
    return len(
        await attribute_assets_recording_on(
            connection, asset_ids=asset_ids, person_id=person_id, source=source
        )
    )


async def attribute_assets_recording_on(
    connection: Connection,
    *,
    asset_ids: Sequence[str],
    person_id: str,
    source: str | None = None,
    box_id: str | None = None,
) -> list[str]:
    decided_at = int(time.time())
    written: list[str] = []
    for asset_id in asset_ids:
        cursor = await connection.execute(
            _LINK_ASSET_PERSON, (asset_id, person_id, source, decided_at, box_id)
        )
        if cursor.rowcount:
            written.append(asset_id)
    return written


async def detach_person_on(
    connection: Connection, *, asset_ids: Sequence[str], person_id: str
) -> int:
    removed = 0
    for asset_id in asset_ids:
        cursor = await connection.execute(_UNLINK_ASSET_PERSON, (asset_id, person_id))
        removed += int(cursor.rowcount or 0)
    return removed


async def remove_alias_on(connection: Connection, *, person_id: str, alias: str) -> bool:
    cleaned = clean_token_text(alias).strip()
    if not cleaned:
        return False
    cursor = await connection.execute(_REMOVE_ALIAS, (person_id, cleaned))
    return bool(cursor.rowcount)


async def unlink_username_from_person_on(
    connection: Connection, *, username_id: str, person_id: str
) -> bool:
    cursor = await connection.execute(_UNLINK_USERNAME_PERSON, (username_id, person_id))
    return bool(cursor.rowcount)


async def person_is_bare_on(connection: Connection, person_id: str) -> bool:
    for statement in (_PERSON_HAS_FILES, _PERSON_HAS_ALIASES, _PERSON_HAS_USERNAMES):
        row = await (await connection.execute(statement, (person_id,))).fetchone()
        if row is not None and int(row["total"]):
            return False
    return True


async def remove_person_on(connection: Connection, person_id: str) -> bool:
    cursor = await connection.execute(_REMOVE_PERSON, (person_id,))
    return bool(cursor.rowcount)


async def refuse_person_on(
    connection: Connection, *, asset_id: str, person_id: str, now: int
) -> None:
    await connection.execute(_REFUSE_PERSON, (asset_id, person_id, now))


async def clear_refusal_on(connection: Connection, *, asset_id: str, person_id: str) -> None:
    await connection.execute(_UNREFUSE_PERSON, (asset_id, person_id))


async def refused_for(database: Database, person_id: str, asset_ids: Sequence[str]) -> set[str]:
    if not asset_ids:
        return set()
    rows = await database.fetch_all(_REFUSED_FOR_PERSON, (person_id,))
    refused = {str(row["asset_id"]) for row in rows}
    return refused & set(asset_ids)


async def refused_people_on(
    connection: Connection, asset_ids: Sequence[str]
) -> set[tuple[str, str]]:
    rows = await connection.execute_fetchall(_REFUSED_ON_FILES, (json.dumps(list(asset_ids)),))
    return {(str(row["asset_id"]), str(row["person_id"])) for row in rows}


async def add_alias_on(connection: Connection, *, person_id: str, alias: str) -> bool:
    cleaned = clean_token_text(alias).strip()
    if not cleaned:
        return False
    cursor = await connection.execute(
        _INSERT_ALIAS, (new_id(), person_id, cleaned, sort_key(cleaned), int(time.time()))
    )
    return bool(cursor.rowcount)


async def link_username_to_person(
    connection: Connection, *, username_id: str, person_id: str
) -> bool:
    cursor = await connection.execute(_LINK_USERNAME_PERSON, (person_id, username_id))
    return bool(cursor.rowcount)
