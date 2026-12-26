# SPDX-License-Identifier: AGPL-3.0-or-later
"""The groups of guests as the sharing screens read them, and a group's own name. Every route that
reaches these is an admin's."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sift.kernel.access import groups
from sift.kernel.access.merging import staying
from sift.kernel.access.repository.core import RepositoryCore
from sift.kernel.access.viewer import Effect, ObjectType
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.db import Connection, IntegrityError
from sift.kernel.ids import new_id
from sift.kernel.sql_splice import splice

#: The longest name a group may carry.
MAX_NAME = 60

_GROUPS = splice(
    """
SELECT g.id, g.name,
       (SELECT COUNT(*) FROM acl_group_members m WHERE m.group_id = g.id) AS members,
       (SELECT COUNT(*) FROM acl_group_grants gg
         WHERE gg.group_id = g.id AND {{STAYS}}) AS things
  FROM acl_groups g
 WHERE :group IS NULL OR g.id = :group
 ORDER BY g.name_folded, g.id
""",
    STAYS=staying("gg.object_type", "gg.object_id"),
)

_MEMBERS = """
SELECT u.id, u.username FROM acl_group_members m
  JOIN users u ON u.id = m.user_id
 WHERE m.group_id = ?
 ORDER BY u.username, u.id
"""

_CREATE = "INSERT INTO acl_groups (id, name, name_folded, created_at) VALUES (?, ?, ?, ?)"
_RENAME = "UPDATE acl_groups SET name = ?, name_folded = ? WHERE id = ? RETURNING id"
_NAMED = "SELECT name FROM acl_groups WHERE id = ?"

#: The groups one thing was given to, or kept from.
_GROUPS_ON = """
SELECT g.id, g.name, gg.effect,
       (SELECT COUNT(*) FROM acl_group_members m WHERE m.group_id = g.id) AS members
  FROM acl_group_grants gg
  JOIN acl_groups g ON g.id = gg.group_id
 WHERE gg.object_type = ? AND gg.object_id = ?
 ORDER BY g.name_folded, g.id
"""

#: Why each user holds each grant on one thing: made to them, and the groups that give it.
_REASONS_ON = """
SELECT a.subject_user_id AS user_id, a.effect,
       NOT EXISTS (SELECT 1 FROM acl_grants_by_group b WHERE b.grant_id = a.id) AS direct,
       g.id AS group_id, g.name AS group_name
  FROM acl_grants a
  LEFT JOIN acl_group_members m ON m.user_id = a.subject_user_id
  LEFT JOIN acl_group_grants gg ON gg.group_id = m.group_id
        AND gg.object_type = a.object_type AND gg.object_id = COALESCE(a.object_id, '')
        AND gg.effect = a.effect
  LEFT JOIN acl_groups g ON g.id = gg.group_id
 WHERE a.object_type = ? AND a.object_id IS ?
 ORDER BY a.id, g.name_folded, g.id
"""

#: What removing a group takes from its members: a share only that group gives them.
_LOST_WITH = splice(
    """
SELECT COUNT(DISTINCT a.subject_user_id) AS guests,
       COUNT(DISTINCT a.object_type || ':' || COALESCE(a.object_id, '')) AS things
  FROM acl_group_members mine
  JOIN acl_group_grants given ON given.group_id = mine.group_id AND given.effect = 'share'
  JOIN acl_grants a ON a.subject_user_id = mine.user_id AND a.object_type = given.object_type
       AND a.object_id IS NULLIF(given.object_id, '') AND a.effect = 'share'
 WHERE mine.group_id = :group AND (:user IS NULL OR mine.user_id = :user)
   AND EXISTS (SELECT 1 FROM acl_grants_by_group b WHERE b.grant_id = a.id)
   AND NOT {{ANOTHER_GIVES}} AND {{STAYS}}
""",
    ANOTHER_GIVES=groups.ANOTHER_GROUP_GIVES,
    STAYS=staying("given.object_type", "given.object_id"),
)


class GroupNameTaken(ValueError):
    """Another group already goes by that name, whatever its case."""


@dataclass(frozen=True, slots=True)
class GuestGroup:
    id: str
    name: str
    members: int
    things: int


@dataclass(frozen=True, slots=True)
class GroupMember:
    user_id: str
    username: str


@dataclass(frozen=True, slots=True)
class GroupGrant:
    """One group a thing was given to or kept from, and how many guests are in it."""

    group_id: str
    name: str
    effect: Effect
    members: int


@dataclass(frozen=True, slots=True)
class GrantReason:
    """Why one user holds one grant: made to them, and each group that gives it, by name."""

    user_id: str
    effect: Effect
    direct: bool
    groups: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class Lost:
    """How many guests lose a shared thing, and how many things, were a group removed."""

    guests: int
    things: int


def folded(name: str) -> str:
    """A group's name as two are compared: trimmed, spaces run together, case folded."""
    return " ".join(name.split()).casefold()


#: What else a group's creation writes, in its write.
Wrote = Callable[[Connection, GuestGroup], Awaitable[None]]
#: What else a rename writes, in its write: the name it had, then the one it has.
Renamed = Callable[[Connection, str, str], Awaitable[None]]


class GuestGroups(RepositoryCore):
    """The reads of the groups, and the two writes that move no grant."""

    async def guest_groups(self, group_id: str | None = None) -> list[GuestGroup]:
        rows = await self._db.fetch_all(_GROUPS, {"group": group_id})
        return [
            GuestGroup(
                id=str(row["id"]),
                name=str(row["name"]),
                members=int(row["members"]),
                things=int(row["things"]),
            )
            for row in rows
        ]

    async def group_members(self, group_id: str) -> list[GroupMember]:
        rows = await self._db.fetch_all(_MEMBERS, (group_id,))
        return [GroupMember(user_id=str(row["id"]), username=str(row["username"])) for row in rows]

    async def create_group(self, name: str, *, wrote: Wrote | None = None) -> GuestGroup:
        """A new, empty group, `wrote` run in its write. `GroupNameTaken` where one already has
        the name."""
        shown = " ".join(name.split())
        made = GuestGroup(id=new_id(), name=shown, members=0, things=0)
        try:
            async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
                await connection.execute(_CREATE, (made.id, shown, folded(shown), self._now()))
                if wrote is not None:
                    await wrote(connection, made)
        except IntegrityError as exc:
            raise GroupNameTaken(shown) from exc
        return made

    async def rename_group(self, group_id: str, name: str, *, wrote: Renamed | None = None) -> bool:
        """False for no such group; `GroupNameTaken` where another has the name. `wrote` runs in
        the write of a name that changed."""
        shown = " ".join(name.split())
        try:
            async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
                had = list(await connection.execute_fetchall(_NAMED, (group_id,)))
                rows = await connection.execute_fetchall(_RENAME, (shown, folded(shown), group_id))
                if wrote is not None and had and str(had[0]["name"]) != shown:
                    await wrote(connection, str(had[0]["name"]), shown)
        except IntegrityError as exc:
            raise GroupNameTaken(shown) from exc
        return bool(list(rows))

    async def groups_on(self, object_type: ObjectType, object_id: str | None) -> list[GroupGrant]:
        self._check_object(object_type, object_id)
        rows = await self._db.fetch_all(_GROUPS_ON, (object_type.value, object_id or ""))
        return [
            GroupGrant(
                group_id=str(row["id"]),
                name=str(row["name"]),
                effect=Effect(row["effect"]),
                members=int(row["members"]),
            )
            for row in rows
        ]

    async def reasons_on(self, object_type: ObjectType, object_id: str | None) -> list[GrantReason]:
        """Each grant on this thing in the order `grants_on` lists them, with why it stands."""
        self._check_object(object_type, object_id)
        rows = await self._db.fetch_all(_REASONS_ON, (object_type.value, object_id))
        found: dict[tuple[str, str], GrantReason] = {}
        for row in rows:
            key = (str(row["user_id"]), str(row["effect"]))
            through = (
                () if row["group_id"] is None else ((str(row["group_id"]), str(row["group_name"])),)
            )
            before = found.get(key)
            found[key] = GrantReason(
                user_id=key[0],
                effect=Effect(key[1]),
                direct=bool(row["direct"]),
                groups=through if before is None else (*before.groups, *through),
            )
        return list(found.values())

    async def lost_with_group(self, group_id: str, user_id: str | None = None) -> Lost:
        """What removing this group, or taking one guest out of it, takes away."""
        (row,) = await self._db.fetch_all(_LOST_WITH, {"group": group_id, "user": user_id})
        return Lost(guests=int(row["guests"]), things=int(row["things"]))
