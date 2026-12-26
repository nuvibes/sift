# SPDX-License-Identifier: AGPL-3.0-or-later
"""The things a group of guests was given, and which of its guests would lose which, by name.

An admin's own Hidden stays shut here: a thing in it is listed by its kind alone while it is locked.
Admin-only at the route.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

from sift.kernel.access import groups
from sift.kernel.access.held_places import FOLDER_HELD, ROOT_HELD
from sift.kernel.access.history_names import names_now
from sift.kernel.access.kept_counts import only_in_hidden
from sift.kernel.access.merging import staying
from sift.kernel.access.viewer import Effect, ObjectType, Viewer
from sift.kernel.db import Database, Row
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.sql_splice import splice

_THINGS = splice(
    """
SELECT object_type, object_id, effect, NULL AS guest, COUNT(*) OVER () AS total
  FROM acl_group_grants
 WHERE group_id = :group AND {{STAYS}}
 ORDER BY object_type, object_id, effect
 LIMIT :limit OFFSET :offset
""",
    STAYS=staying("object_type", "object_id"),
)

#: The one thing of each group that was given only one.
_ONLY = splice(
    """
SELECT group_id, object_type, object_id, effect, NULL AS guest FROM acl_group_grants
 WHERE group_id IN (SELECT value FROM json_each(?)) AND {{STAYS}}
""",
    STAYS=staying("object_type", "object_id"),
)

#: A share only this group gives a guest in it: what `guest_groups._LOST_WITH` counts, by row.
_LOSING = splice(
    """
SELECT given.object_type, given.object_id, 'share' AS effect, u.username AS guest,
       COUNT(*) OVER () AS total
  FROM acl_group_members mine
  JOIN users u ON u.id = mine.user_id
  JOIN acl_group_grants given ON given.group_id = mine.group_id AND given.effect = 'share'
  JOIN acl_grants a ON a.subject_user_id = mine.user_id AND a.object_type = given.object_type
       AND a.object_id IS NULLIF(given.object_id, '') AND a.effect = 'share'
 WHERE mine.group_id = :group
   AND EXISTS (SELECT 1 FROM acl_grants_by_group b WHERE b.grant_id = a.id)
   AND NOT {{ANOTHER_GIVES}} AND {{STAYS}}
 ORDER BY u.username, u.id, given.object_type, given.object_id
 LIMIT :limit OFFSET :offset
""",
    ANOTHER_GIVES=groups.ANOTHER_GROUP_GIVES,
    STAYS=staying("given.object_type", "given.object_id"),
)

#: A library folder's name, and the folder Browse opens for it.
_ROOTS = """
SELECT r.id, r.name, f.id AS place FROM library_roots r
  LEFT JOIN folders f ON f.root_id = r.id AND f.rel_path = ''
 WHERE r.id IN (SELECT value FROM json_each(?))
"""

#: Which of these the viewer hid, or can reach only through Hidden: `[kind, id]` pairs, a file as
#: `item`. A folder is held by one above it too.
_HELD = splice(
    """
WITH wanted AS (
  SELECT json_extract(value, '$[0]') AS kind, json_extract(value, '$[1]') AS id
    FROM json_each(:wanted)
)
SELECT w.kind, w.id FROM wanted w
 WHERE CASE w.kind
   WHEN 'item' THEN EXISTS (SELECT 1 FROM viewer_assets v
         WHERE v.user_id = :viewer AND v.asset_id = w.id AND v.concealed = 1)
     OR EXISTS (SELECT 1 FROM asset_user_state s
         WHERE s.user_id = :viewer AND s.asset_id = w.id AND s.hidden = 1)
   WHEN 'root' THEN {{ROOT_HELD}}
   WHEN 'person' THEN EXISTS (SELECT 1 FROM person_user_state s
         WHERE s.user_id = :viewer AND s.person_id = w.id AND s.hidden = 1)
   WHEN 'tag' THEN EXISTS (SELECT 1 FROM tag_user_state s
         WHERE s.user_id = :viewer AND s.tag_id = w.id AND s.hidden = 1)
   WHEN 'collection' THEN EXISTS (SELECT 1 FROM collection_user_state s
         WHERE s.user_id = :viewer AND s.collection_id = w.id AND s.hidden = 1)
   WHEN 'site' THEN EXISTS (SELECT 1 FROM site_user_state s
         WHERE s.user_id = :viewer AND s.site_id = w.id AND s.hidden = 1)
   WHEN 'photo_set' THEN EXISTS (SELECT 1 FROM photo_set_user_state s
         WHERE s.user_id = :viewer AND s.photo_set_id = w.id AND s.hidden = 1)
   WHEN 'song' THEN EXISTS (SELECT 1 FROM song_user_state s
         WHERE s.user_id = :viewer AND s.song_id = w.id AND s.hidden = 1)
   WHEN 'folder' THEN {{FOLDER_HELD}}
   ELSE 0 END
    OR EXISTS (SELECT 1 FROM {{KEPT}} c
         WHERE c.user_id = :viewer AND c.kind = w.kind AND c.object_id = w.id
           AND c.permitted > 0 AND c.permitted <= c.concealed)
""",
    ROOT_HELD=splice(ROOT_HELD, ROOT="w.id"),
    FOLDER_HELD=splice(FOLDER_HELD, FOLDER="w.id"),
    KEPT=only_in_hidden(reader=":viewer", kind="w.kind", object_id="w.id"),
)


@dataclass(frozen=True, slots=True)
class GroupThing:
    """One thing a group was given. No id, name or place where the admin's Hidden holds it, and
    no name where it is gone."""

    kind: ObjectType
    id: str | None
    effect: Effect
    name: str | None = None
    #: The folder Browse opens for a folder or a library folder.
    place: str | None = None
    #: The guest who would lose it, where that is what was asked.
    guest: str | None = None


@dataclass(frozen=True, slots=True)
class GroupThings:
    total: int
    items: tuple[GroupThing, ...]


async def things_of(
    database: Database, viewer: Viewer, group_id: str, *, limit: int, offset: int
) -> GroupThings:
    """A page of what this group was given, a kind at a time."""
    return await _page(database, viewer, _THINGS, group_id, limit, offset)


async def losing_with(
    database: Database, viewer: Viewer, group_id: str, *, limit: int, offset: int
) -> GroupThings:
    """A page of who would lose what were this group removed, a guest at a time."""
    return await _page(database, viewer, _LOSING, group_id, limit, offset)


async def only_things(
    database: Database, viewer: Viewer, group_ids: Sequence[str]
) -> dict[str, GroupThing]:
    """The one thing each of these groups was given, by the group's id."""
    if not group_ids:
        return {}
    rows = await database.fetch_all(_ONLY, (json.dumps(list(group_ids)),))
    things = await _named(database, viewer, [_bare(row) for row in rows])
    return {str(row["group_id"]): one for row, one in zip(rows, things, strict=True)}


async def _page(
    database: Database, viewer: Viewer, statement: str, group_id: str, limit: int, offset: int
) -> GroupThings:
    rows = await database.fetch_all(
        statement,
        {
            "group": group_id,
            "limit": max(1, min(limit, MAX_PAGE_SIZE)),
            "offset": max(0, offset),
        },
    )
    things = await _named(database, viewer, [_bare(row) for row in rows])
    return GroupThings(total=int(rows[0]["total"]) if rows else 0, items=tuple(things))


def _bare(row: Row) -> GroupThing:
    return GroupThing(
        kind=ObjectType(row["object_type"]),
        id=str(row["object_id"]) or None,
        effect=Effect(row["effect"]),
        guest=None if row["guest"] is None else str(row["guest"]),
    )


async def _named(
    database: Database, viewer: Viewer, things: Sequence[GroupThing]
) -> list[GroupThing]:
    """The same things with their names now, in one read a kind, less what Hidden holds."""
    asked: dict[str, list[str]] = {}
    for one in things:
        if one.id is not None and one.kind is not ObjectType.ROOT:
            asked.setdefault("asset" if one.kind is ObjectType.ITEM else one.kind.value, []).append(
                one.id
            )
    names = await names_now(database, asked) if asked else {}
    roots = await _roots(database, [one.id for one in things if one.kind is ObjectType.ROOT])
    placed = [_with_name(one, names, roots) for one in things]
    wanted = {(one.kind.value, one.id) for one in placed if one.id is not None}
    wanted |= {("folder", one.place) for one in placed if one.place is not None}
    held = await held_from(database, viewer, wanted)
    return [
        replace(one, id=None, name=None, place=None)
        if (one.kind.value, one.id) in held or ("folder", one.place) in held
        else one
        for one in placed
    ]


def _with_name(
    one: GroupThing,
    names: dict[tuple[str, str], str],
    roots: dict[str, tuple[str, str | None]],
) -> GroupThing:
    # The whole library has no id, so nothing is found for it.
    key = one.id or ""
    if one.kind is ObjectType.ROOT:
        name, place = roots.get(key, (None, None))
        return replace(one, name=name, place=place)
    kind = "asset" if one.kind is ObjectType.ITEM else one.kind.value
    place = one.id if one.kind is ObjectType.FOLDER else None
    return replace(one, name=names.get((kind, key)), place=place)


async def _roots(
    database: Database, ids: Sequence[str | None]
) -> dict[str, tuple[str, str | None]]:
    if not ids:
        return {}
    rows = await database.fetch_all(_ROOTS, (json.dumps(ids),))
    return {
        str(row["id"]): (str(row["name"]), None if row["place"] is None else str(row["place"]))
        for row in rows
    }


async def held_from(
    database: Database, viewer: Viewer, things: Iterable[tuple[str, str]]
) -> set[tuple[str, str]]:
    """Which of these, as `(kind, id)`, this viewer's Hidden holds while it is shut; none once it
    is open. The one rule for a list an admin reads about somebody else's grants."""
    wanted = sorted(set(things))
    if viewer.show_hidden or not wanted:
        return set()
    rows = await database.fetch_all(_HELD, {"wanted": json.dumps(wanted), "viewer": viewer.id})
    return {(str(row["kind"]), str(row["id"])) for row in rows}


_EVERY_USER = "SELECT id FROM users"


async def holders_of(
    database: Database, things: Iterable[tuple[str, str]]
) -> dict[tuple[str, str], list[str]]:
    """For each of these, the Users whose Hidden holds it, by `(kind, id)`: for a record that must outlive the thing
    and still be withheld from the same readers."""
    wanted = json.dumps(sorted(set(things)))
    found: dict[tuple[str, str], list[str]] = {}
    if wanted == "[]":
        return found
    for user in await database.fetch_all(_EVERY_USER, ()):
        held = await database.fetch_all(_HELD, {"wanted": wanted, "viewer": str(user["id"])})
        for row in held:
            found.setdefault((str(row["kind"]), str(row["id"])), []).append(str(user["id"]))
    return found
