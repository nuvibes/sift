# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything one User has been granted, as an admin reads it: the grants by kind, and each kind's
things with how many of their files that User can see.

Read from what the visibility triggers already keep (`viewer_stats`, `viewer_entity_counts`,
`viewer_assets`), so nothing here decides a file. Admin-only at the route.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, replace

from sift.kernel.access.group_things import held_from
from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.access.merging import staying
from sift.kernel.access.viewer import Effect, ObjectType, Role, Viewer
from sift.kernel.db import Database
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.sql_splice import splice

#: The most things one page of a kind lists: the ceiling every paged route shares.
MOST_PER_PAGE = MAX_PAGE_SIZE

_USER = splice(
    """
SELECT u.id, u.username, u.role,
       COALESCE(s.permitted, 0) AS permitted, COALESCE(s.concealed, 0) AS concealed
  FROM users u LEFT JOIN {{KEPT}} s ON s.user_id = u.id
 WHERE u.id = ?1""",
    KEPT=kept_counts(CountsOf.LIBRARY, *FILES, reader="?1"),
)

#: What a grant names, less anything being deleted: its grants go once its files have.
_STAYS = staying("g.object_type", "g.object_id")

_BY_KIND = splice(
    """
SELECT g.object_type, g.effect, COUNT(*) AS n FROM acl_grants g
 WHERE g.subject_user_id = ? AND {{STAYS}} GROUP BY g.object_type, g.effect""",
    STAYS=_STAYS,
)

# A share is undone in part by a restrict on the same thing, on a folder inside or above a folder,
# or on everything: a restrict always wins.
_RESTRICTED_EVERYWHERE = """EXISTS (SELECT 1 FROM acl_grants x
         WHERE x.subject_user_id = g.subject_user_id AND x.effect = 'restrict'
           AND (x.object_type = 'global'
                OR (x.object_type = g.object_type AND x.object_id = g.object_id)))"""

# A restrict on a folder inside the shared folder or above it, or on its library folder.
_RESTRICTED_NEAR_FOLDER = """EXISTS (SELECT 1 FROM acl_grants x
         WHERE x.subject_user_id = g.subject_user_id AND x.effect = 'restrict'
           AND ((x.object_type = 'root' AND x.object_id = {{ROOT}})
                OR (x.object_type = 'folder'
                    AND (EXISTS (SELECT 1 FROM folder_ancestry an
                                  WHERE an.folder_id = x.object_id AND an.ancestor_id = {{AT}})
                         OR EXISTS (SELECT 1 FROM folder_ancestry an
                                     WHERE an.folder_id = {{AT}} AND an.ancestor_id = x.object_id)))))"""

# Led by the User's own grants (the unary + keeps the kind's index out), so a page costs what
# that User was granted, never every grant of the kind.
_PAGE = """
SELECT g.object_id AS id, g.created_at, {{NAME}} AS name, {{WITHIN}} AS within,
       {{PLACE}} AS place, {{PERMITTED}} AS permitted, {{CONCEALED}} AS concealed,
       COALESCE(h.hidden, 0) AS hidden,
       CASE WHEN g.effect = 'share' AND ({{RESTRICTED}}) THEN 1 ELSE 0 END AS restricted,
       NOT EXISTS (SELECT 1 FROM acl_grants_by_group b WHERE b.grant_id = g.id) AS direct,
       (SELECT json_group_array(named.name) FROM (
          SELECT gr.name FROM acl_group_members m
            JOIN acl_group_grants gg ON gg.group_id = m.group_id
            JOIN acl_groups gr ON gr.id = gg.group_id
           WHERE m.user_id = g.subject_user_id AND gg.object_type = g.object_type
             AND gg.object_id = g.object_id AND gg.effect = g.effect
           ORDER BY gr.name_folded, gr.id) named) AS through
  FROM acl_grants g{{JOINS}}
  LEFT JOIN {{STATE}} h ON h.{{STATE_KEY}} = g.object_id AND h.user_id = g.subject_user_id
 WHERE g.subject_user_id = :user AND +g.object_type = :kind AND g.effect = :effect
   AND {{STAYS}}
 ORDER BY g.id DESC
 LIMIT :limit OFFSET :offset"""

_COUNTED = splice(
    "\n  LEFT JOIN {{KEPT}} c ON c.user_id = g.subject_user_id"
    " AND c.kind = g.object_type AND c.object_id = g.object_id",
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":user", kind=":kind"),
)


_NAMED_FROM = "\n  LEFT JOIN {{TABLE}} t ON t.id = g.object_id" + _COUNTED


def _entity_page(table: str, state: str, key: str) -> str:
    """One logical kind's page: its name, and its stored count for the User. Each argument is a
    module constant."""
    return splice(
        _PAGE,
        NAME="t.name",
        WITHIN="NULL",
        PLACE="NULL",
        PERMITTED="COALESCE(c.permitted, 0)",
        CONCEALED="COALESCE(c.concealed, 0)",
        RESTRICTED=_RESTRICTED_EVERYWHERE,
        JOINS=splice(_NAMED_FROM, TABLE=table),
        STATE=state,
        STAYS=_STAYS,
        STATE_KEY=key,
    )


_FOLDER_PAGE = splice(
    _PAGE,
    NAME="t.name",
    WITHIN="(SELECT r.name FROM library_roots r WHERE r.id = t.root_id)",
    PLACE="g.object_id",
    PERMITTED="COALESCE(c.permitted, 0)",
    CONCEALED="COALESCE(c.concealed, 0)",
    RESTRICTED=_RESTRICTED_EVERYWHERE
    + " OR "
    + splice(_RESTRICTED_NEAR_FOLDER, ROOT="t.root_id", AT="g.object_id"),
    JOINS="\n  LEFT JOIN folders t ON t.id = g.object_id" + _COUNTED,
    STATE="folder_user_state",
    STAYS=_STAYS,
    STATE_KEY="folder_id",
)

# A library folder is counted as the folder standing for it, under which every one of its files is.
#: A library folder's own row, which a line about it names and opens.
_FOLDER_OF_ROOT = "SELECT id, name FROM folders WHERE root_id = ? AND rel_path = ''"


async def folder_of_root(database: Database, root_id: str) -> tuple[str, str] | None:
    """The folder a whole library folder is, as its id and name; None before its first scan."""
    row = await database.fetch_one(_FOLDER_OF_ROOT, (root_id,))
    return None if row is None else (str(row["id"]), str(row["name"]))


_ROOT_PAGE = splice(
    _PAGE,
    NAME="t.name",
    WITHIN="NULL",
    PLACE="f.id",
    PERMITTED="COALESCE(c.permitted, 0)",
    CONCEALED="COALESCE(c.concealed, 0)",
    RESTRICTED=_RESTRICTED_EVERYWHERE
    + " OR "
    + splice(_RESTRICTED_NEAR_FOLDER, ROOT="g.object_id", AT="f.id"),
    JOINS=splice(
        "\n  LEFT JOIN library_roots t ON t.id = g.object_id"
        "\n  LEFT JOIN folders f ON f.root_id = g.object_id AND f.rel_path = ''"
        "\n  LEFT JOIN {{KEPT}} c ON c.user_id = g.subject_user_id"
        " AND c.kind = 'folder' AND c.object_id = f.id",
        KEPT=kept_counts(CountsOf.THING, *FILES, reader=":user", kind="'folder'"),
    ),
    STATE="root_user_state",
    STAYS=_STAYS,
    STATE_KEY="root_id",
)

_ITEM_PAGE = splice(
    _PAGE,
    NAME="COALESCE(NULLIF(t.title, ''), t.original_filename)",
    WITHIN="NULL",
    PLACE="NULL",
    PERMITTED="CASE WHEN v.asset_id IS NULL THEN 0 ELSE 1 END",
    CONCEALED="COALESCE(v.concealed, 0)",
    RESTRICTED=_RESTRICTED_EVERYWHERE,
    JOINS=(
        "\n  LEFT JOIN assets t ON t.id = g.object_id"
        "\n  LEFT JOIN viewer_assets v ON v.user_id = g.subject_user_id AND v.asset_id = g.object_id"
    ),
    STATE="asset_user_state",
    STAYS=_STAYS,
    STATE_KEY="asset_id",
)

_PAGES: dict[ObjectType, str] = {
    ObjectType.ROOT: _ROOT_PAGE,
    ObjectType.FOLDER: _FOLDER_PAGE,
    ObjectType.ITEM: _ITEM_PAGE,
    ObjectType.PERSON: _entity_page("people", "person_user_state", "person_id"),
    ObjectType.TAG: _entity_page("tags", "tag_user_state", "tag_id"),
    ObjectType.COLLECTION: _entity_page("collections", "collection_user_state", "collection_id"),
    ObjectType.SITE: _entity_page("sites", "site_user_state", "site_id"),
    ObjectType.PHOTO_SET: _entity_page("photo_sets", "photo_set_user_state", "photo_set_id"),
    ObjectType.SONG: _entity_page("songs", "song_user_state", "song_id"),
}

#: The kinds a page lists; a grant on everything names nothing to list.
LISTED_KINDS = frozenset(_PAGES)


@dataclass(frozen=True, slots=True)
class KindCount:
    """How many things of one kind are shared with, and restricted for, one User."""

    kind: ObjectType
    shared: int
    restricted: int


@dataclass(frozen=True, slots=True)
class Granted:
    """What one User has been granted: their role, the files they can see and the kinds."""

    user_id: str
    username: str
    role: Role
    #: Files they can see with their Hidden shut, and the ones their own hides keep back.
    files: int
    hidden_files: int
    kinds: tuple[KindCount, ...]


@dataclass(frozen=True, slots=True)
class GrantedThing:
    """One thing shared with, or restricted for, one User, and what they can see of it. No id,
    name or place where the reader's own Hidden holds it."""

    id: str | None
    name: str | None
    #: The library folder a folder is in.
    within: str | None
    #: The folder Browse opens for a folder or a library folder.
    place: str | None
    created_at: int
    files: int
    hidden_files: int
    #: They hid this thing themselves.
    hidden: bool
    #: A share a restrict takes all or part of.
    restricted: bool
    #: Made to the User themselves, and the groups that give it, by name.
    direct: bool = True
    through: tuple[str, ...] = ()


async def granted_to(database: Database, user_id: str) -> Granted | None:
    """One User's grants counted by kind, and their files; None for no such User."""
    user = await database.fetch_one(_USER, (user_id,))
    if user is None:
        return None
    counts: dict[ObjectType, dict[str, int]] = {}
    for row in await database.fetch_all(_BY_KIND, (user_id,)):
        counts.setdefault(ObjectType(row["object_type"]), {})[str(row["effect"])] = int(row["n"])
    permitted, concealed = int(user["permitted"]), int(user["concealed"])
    return Granted(
        user_id=str(user["id"]),
        username=str(user["username"]),
        role=Role(user["role"]),
        files=permitted - concealed,
        hidden_files=concealed,
        kinds=tuple(
            KindCount(
                kind=kind,
                shared=counts[kind].get(Effect.SHARE.value, 0),
                restricted=counts[kind].get(Effect.RESTRICT.value, 0),
            )
            for kind in ObjectType
            if kind in counts
        ),
    )


async def granted_things(
    database: Database,
    reader: Viewer,
    user_id: str,
    kind: ObjectType,
    effect: Effect,
    *,
    limit: int,
    offset: int,
) -> list[GrantedThing]:
    """One page of the things of one kind granted to one User, newest grant first, as `reader`
    may be told of them."""
    statement = _PAGES.get(kind)
    if statement is None:
        return []
    rows = await database.fetch_all(
        statement,
        {
            "user": user_id,
            "kind": kind.value,
            "effect": effect.value,
            "limit": max(1, min(limit, MOST_PER_PAGE)),
            "offset": max(0, offset),
        },
    )
    things = [
        GrantedThing(
            id=str(row["id"]),
            name=None if row["name"] is None else str(row["name"]),
            within=None if row["within"] is None else str(row["within"]),
            place=None if row["place"] is None else str(row["place"]),
            created_at=int(row["created_at"]),
            files=int(row["permitted"]) - int(row["concealed"]),
            hidden_files=int(row["concealed"]),
            hidden=bool(row["hidden"]),
            restricted=bool(row["restricted"]),
            direct=bool(row["direct"]),
            through=tuple(str(name) for name in json.loads(row["through"])),
        )
        for row in rows
    ]
    # The counts are the User's own and stay said; what the thing is does not.
    wanted = {(kind.value, str(one.id)) for one in things}
    wanted |= {("folder", one.place) for one in things if one.place is not None}
    held = await held_from(database, reader, wanted)
    return [
        replace(one, id=None, name=None, within=None, place=None)
        if (kind.value, one.id) in held or ("folder", one.place) in held
        else one
        for one in things
    ]


# What each of some files holds for one guest that was made to them and not by a group alone.
_HELD_ON_FILES = (
    "SELECT g.object_id AS file, g.effect AS effect FROM json_each(:files) f"
    " CROSS JOIN acl_grants g ON g.object_type = 'item' AND g.object_id = f.value"
    " AND g.subject_user_id = :guest"
    " WHERE NOT EXISTS (SELECT 1 FROM acl_grants_by_group b WHERE b.grant_id = g.id)"
)


async def held_on_files(
    database: Database, files: Sequence[str], guest_id: str
) -> dict[str, set[str]]:
    """The effects each of these files holds for one guest by a grant of its own."""
    held: dict[str, set[str]] = {}
    asked = {"files": json.dumps(list(files)), "guest": guest_id}
    for row in await database.fetch_all(_HELD_ON_FILES, asked):
        held.setdefault(str(row["file"]), set()).add(str(row["effect"]))
    return held
