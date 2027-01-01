# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from sift.kernel.access.history import Actor
from sift.kernel.access.history_actors import made_by as _made_by
from sift.kernel.access.viewer import Viewer
from sift.kernel.audience import EVERY_VIEW
from sift.kernel.changes import About, telling, whoever_sees
from sift.kernel.db import Connection, Database, PointRead, point_read
from sift.kernel.vocabulary import MADE_VIAS

_MARK_PMV_CREATOR = "UPDATE people SET pmv_creator = 1 WHERE id = ? AND pmv_creator = 0"

_MARK_CREATED_BY_BOX: dict[str, str] = {
    "person": (
        "UPDATE people SET created_by_box_id = ?, created_by_kind = 'box',"
        " created_by_via = 'stash', created_by_user_id = NULL"
        " WHERE id = ? AND created_by_box_id IS NULL"
    ),
    "site": (
        "UPDATE sites SET created_by_box_id = ?, created_by_kind = 'box',"
        " created_by_via = 'stash', created_by_user_id = NULL"
        " WHERE id = ? AND created_by_box_id IS NULL"
    ),
    "tag": (
        "UPDATE tags SET created_by_box_id = ?, created_by_kind = 'box',"
        " created_by_via = 'stash', created_by_user_id = NULL"
        " WHERE id = ? AND created_by_box_id IS NULL"
    ),
}

_MARK_MADE_VIA: dict[str, str] = {
    "person": (
        "UPDATE people SET created_by_via = ? WHERE id = ? AND created_by_kind = 'sift'"
        " AND created_by_via = 'stash' AND created_by_box_id IS NULL"
    ),
    "site": (
        "UPDATE sites SET created_by_via = ? WHERE id = ? AND created_by_kind = 'sift'"
        " AND created_by_via = 'stash' AND created_by_box_id IS NULL"
    ),
    "tag": (
        "UPDATE tags SET created_by_via = ? WHERE id = ? AND created_by_kind = 'sift'"
        " AND created_by_via = 'stash' AND created_by_box_id IS NULL"
    ),
}

_CLEAR_CREATED_BY_BOX: tuple[str, ...] = (
    "UPDATE people SET created_by_box_id = NULL WHERE created_by_box_id = ?",
    "UPDATE sites SET created_by_box_id = NULL WHERE created_by_box_id = ?",
    "UPDATE tags SET created_by_box_id = NULL WHERE created_by_box_id = ?",
)


async def mark_pmv_creator_on(connection: Connection, person_id: str) -> bool:
    return bool((await connection.execute(_MARK_PMV_CREATOR, (person_id,))).rowcount)


async def mark_pmv_creator(db: Database, person_id: str) -> bool:
    async with telling(db, whoever_sees("person", person_id), About.LIBRARY) as connection:
        return await mark_pmv_creator_on(connection, person_id)


async def mark_created_by_box(db: Database, kind: str, local_id: str, box_id: str) -> bool:
    statement = _MARK_CREATED_BY_BOX.get(kind)
    if statement is None or not local_id or not box_id:
        return False
    async with telling(db, whoever_sees(kind, local_id), About.LIBRARY) as connection:
        return bool((await connection.execute(statement, (box_id, local_id))).rowcount)


async def mark_made_via(db: Database, kind: str, local_id: str, via: str) -> bool:
    statement = _MARK_MADE_VIA.get(kind)
    if statement is None or not local_id or via not in MADE_VIAS:
        return False
    async with telling(db, whoever_sees(kind, local_id), About.LIBRARY) as connection:
        return bool((await connection.execute(statement, (via, local_id))).rowcount)


async def clear_created_by_box(db: Database, box_id: str) -> int:
    moved = 0
    async with telling(db, EVERY_VIEW, About.LIBRARY) as connection:
        for statement in _CLEAR_CREATED_BY_BOX:
            moved += (await connection.execute(statement, (box_id,))).rowcount
    return moved


_MADE_BY: Mapping[str, PointRead] = {
    "person": point_read(
        "catalog.person_made_by",
        "SELECT created_by_kind, created_by_via, created_by_user_id, created_by_box_id,"
        " NULL AS created_by_act FROM people WHERE id = ?",
    ),
    "site": point_read(
        "catalog.site_made_by",
        "SELECT created_by_kind, created_by_via, created_by_user_id, created_by_box_id,"
        " NULL AS created_by_act FROM sites WHERE id = ?",
    ),
    "tag": point_read(
        "catalog.tag_made_by",
        "SELECT created_by_kind, created_by_via, created_by_user_id, created_by_box_id,"
        " created_by_act FROM tags WHERE id = ?",
    ),
    "collection": point_read(
        "catalog.collection_made_by",
        "SELECT created_by_kind, created_by_via, created_by_user_id,"
        " NULL AS created_by_box_id, NULL AS created_by_act FROM collections WHERE id = ?",
    ),
    "photo_set": point_read(
        "catalog.photo_set_made_by",
        "SELECT created_by_kind, created_by_via, created_by_user_id,"
        " NULL AS created_by_box_id, NULL AS created_by_act FROM photo_sets WHERE id = ?",
    ),
    "song": point_read(
        "catalog.song_made_by",
        "SELECT created_by_kind, created_by_via, created_by_user_id,"
        " NULL AS created_by_box_id, NULL AS created_by_act FROM songs WHERE id = ?",
    ),
}

MADE_BY_KINDS = tuple(_MADE_BY)

_BOX_NAMED = point_read(
    "catalog.made_by_box_named", "SELECT name, slug FROM stash_boxes WHERE id = ?"
)

_TABLES = "SELECT name FROM sqlite_master WHERE type = 'table'"


@dataclass(frozen=True, slots=True)
class EntityMaker:
    actor: Actor
    via: str | None = None
    act: str | None = None
    box_id: str | None = None
    box_name: str | None = None
    box_slug: str | None = None
    user_name: str | None = None


async def made_by(
    database: Database, viewer: Viewer, kind: str, entity_id: str
) -> EntityMaker | None:
    statement = _MADE_BY.get(kind)
    if statement is None or not entity_id:
        return None
    row = await database.fetch_one(statement, (entity_id,))
    if row is None or row["created_by_kind"] is None:
        return None
    box_id = row["created_by_box_id"]
    name: str | None = None
    slug: str | None = None
    if box_id is not None:
        here = {str(one["name"]) for one in await database.fetch_all(_TABLES)}
        if "stash_boxes" in here:
            found = await database.fetch_one(_BOX_NAMED, (str(box_id),))
            if found is not None:
                name = str(found["name"])
                slug = None if found["slug"] is None else str(found["slug"])
    actor, called = await _made_by(database, viewer, row, boxes=name is not None)
    return EntityMaker(
        actor=actor,
        via=None if row["created_by_via"] is None else str(row["created_by_via"]),
        act=None if row["created_by_act"] is None else str(row["created_by_act"]),
        box_id=None if name is None else str(box_id),
        box_name=name,
        box_slug=slug,
        user_name=str(called) if actor is Actor.ANOTHER_USER and called is not None else None,
    )
