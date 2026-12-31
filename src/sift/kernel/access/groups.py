# SPDX-License-Identifier: AGPL-3.0-or-later
"""Named groups of guests. What a group is given is written out as each member's own grant, so
`acl_grants` stays the one table the stored verdict reads."""

from __future__ import annotations

import json
import time
from collections.abc import Iterable

from sift.kernel.access import visibility_deferred
from sift.kernel.db import Connection, Row, register_schema_invariant
from sift.kernel.ids import new_id
from sift.kernel.log import get_logger
from sift.kernel.migrations import table_exists
from sift.kernel.sql_splice import splice

log = get_logger(__name__)

COMPONENT = "access_group_grants"

#: The folded name is unique, so two groups never differ by case alone.
CREATE_GROUPS = """
CREATE TABLE IF NOT EXISTS acl_groups (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  name_folded TEXT NOT NULL UNIQUE,
  created_at  INTEGER NOT NULL
)
"""

CREATE_MEMBERS = """
CREATE TABLE IF NOT EXISTS acl_group_members (
  group_id TEXT NOT NULL REFERENCES acl_groups(id) ON DELETE CASCADE,
  user_id  TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  added_at INTEGER NOT NULL,
  PRIMARY KEY (group_id, user_id)
) WITHOUT ROWID
"""

#: What each group was given. The global grant names no object and is stored as ''. `made` is an id
#: minted with the grant (a carried-down grant takes its carry's), which is what orders History.
CREATE_GROUP_GRANTS = """
CREATE TABLE IF NOT EXISTS acl_group_grants (
  group_id    TEXT NOT NULL REFERENCES acl_groups(id) ON DELETE CASCADE,
  object_type TEXT NOT NULL CHECK(object_type IN (
                'global','root','folder','item',
                'tag','person','collection','site','photo_set','song')),
  object_id   TEXT NOT NULL DEFAULT '',
  effect      TEXT NOT NULL CHECK(effect IN ('share','restrict')),
  created_at  INTEGER NOT NULL,
  made        TEXT NOT NULL,
  PRIMARY KEY (group_id, object_type, object_id, effect)
) WITHOUT ROWID
"""

#: The grants that stand only because a group gives them. A grant not listed was made to the user
#: directly, which is what every other writer of `acl_grants` means.
CREATE_BY_GROUP = """
CREATE TABLE IF NOT EXISTS acl_grants_by_group (
  grant_id TEXT PRIMARY KEY REFERENCES acl_grants(id) ON DELETE CASCADE
) WITHOUT ROWID
"""

INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_acl_group_members_user ON acl_group_members(user_id)",
    "CREATE INDEX IF NOT EXISTS ix_acl_group_grants_object"
    " ON acl_group_grants(object_type, object_id)",
)

TABLES = (CREATE_GROUPS, CREATE_MEMBERS, CREATE_GROUP_GRANTS, CREATE_BY_GROUP)

_GIVES = """EXISTS (SELECT 1 FROM acl_group_members m
          JOIN acl_group_grants gg ON gg.group_id = m.group_id
         WHERE {{WHICH}}m.user_id = a.subject_user_id AND gg.object_type = a.object_type
           AND gg.object_id = COALESCE(a.object_id, '') AND gg.effect = a.effect)"""

#: Whether a group the grant row `a` names a member of gives that row.
A_GROUP_GIVES = splice(_GIVES, WHICH="")
#: The same, of every group but `:group`.
ANOTHER_GROUP_GIVES = splice(_GIVES, WHICH="m.group_id <> :group AND ")

_BY_GROUP_ONLY = "EXISTS (SELECT 1 FROM acl_grants_by_group b WHERE b.grant_id = a.id)"

# A grant with no reason left goes: listed as a group's and given by none of the user's groups.
_DROP_OF_USERS = splice(
    """
DELETE FROM acl_grants AS a
 WHERE a.subject_user_id IN (SELECT value FROM json_each(:users))
   AND {{LISTED}} AND NOT {{GIVEN}}
RETURNING subject_user_id AS user_id
""",
    LISTED=_BY_GROUP_ONLY,
    GIVEN=A_GROUP_GIVES,
)

_DROP_ON_OBJECT = splice(
    """
DELETE FROM acl_grants AS a
 WHERE a.object_type = :type AND a.object_id IS NULLIF(:object, '') AND a.effect = :effect
   AND {{LISTED}} AND NOT {{GIVEN}}
RETURNING subject_user_id AS user_id
""",
    LISTED=_BY_GROUP_ONLY,
    GIVEN=A_GROUP_GIVES,
)

_DROP_ANY = splice(
    """
DELETE FROM acl_grants AS a
 WHERE a.id IN (SELECT grant_id FROM acl_grants_by_group) AND NOT {{GIVEN}}
RETURNING subject_user_id AS user_id
""",
    GIVEN=A_GROUP_GIVES,
)

# What the groups give that no grant row says yet, a row per user and thing.
_OWED = """
SELECT DISTINCT m.user_id, gg.object_type, NULLIF(gg.object_id, '') AS object_id, gg.effect
  FROM acl_group_grants gg
  JOIN acl_group_members m ON m.group_id = gg.group_id
 WHERE (:group IS NULL OR gg.group_id = :group)
   AND (:user IS NULL OR m.user_id = :user)
   AND (:type IS NULL OR (gg.object_type = :type AND gg.object_id = :object
                          AND gg.effect = :effect))
   AND (:only IS NULL OR gg.effect = :only)
   AND NOT EXISTS (SELECT 1 FROM acl_grants a
                    WHERE a.object_type = gg.object_type
                      AND a.object_id IS NULLIF(gg.object_id, '')
                      AND a.subject_user_id = m.user_id AND a.effect = gg.effect)
 ORDER BY gg.effect = 'share', m.user_id, gg.object_type, gg.object_id
 LIMIT :most
"""

#: The shares a press writes while it holds the writer; the rest follow a page a write
#: (`give_page`). A restrict is never left for a later page.
FIRST_PAGE = 2
MOST_PAGE = 500

_GIVE = """
INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)
VALUES (?, ?, ?, ?, ?, ?)
"""
_LIST = "INSERT INTO acl_grants_by_group (grant_id) VALUES (?)"

_ADD_MEMBER = """
INSERT INTO acl_group_members (group_id, user_id, added_at)
SELECT :group, u.id, :now FROM users u
 WHERE u.id = :user AND u.role = 'guest'
   AND EXISTS (SELECT 1 FROM acl_groups WHERE id = :group)
   AND NOT EXISTS (SELECT 1 FROM acl_group_members WHERE group_id = :group AND user_id = :user)
RETURNING user_id
"""
_DROP_MEMBER = "DELETE FROM acl_group_members WHERE group_id = ? AND user_id = ? RETURNING user_id"
_MEMBERS = "SELECT user_id FROM acl_group_members WHERE group_id = ? ORDER BY user_id"

_ADD_GRANT = """
INSERT INTO acl_group_grants (group_id, object_type, object_id, effect, created_at, made)
SELECT :group, :type, :object, :effect, :now, :made
 WHERE EXISTS (SELECT 1 FROM acl_groups WHERE id = :group)
   AND NOT EXISTS (SELECT 1 FROM acl_group_grants
                    WHERE group_id = :group AND object_type = :type AND object_id = :object
                      AND effect = :effect)
RETURNING group_id
"""
_DROP_GRANT = """
DELETE FROM acl_group_grants
 WHERE group_id = :group AND object_type = :type AND object_id = :object AND effect = :effect
RETURNING group_id
"""
_DROP_GROUP = "DELETE FROM acl_groups WHERE id = ? RETURNING id"

# The groups an object's going takes it from: their members' rows go with the object's own.
_FORGET = "DELETE FROM acl_group_grants WHERE object_type = ? AND object_id = ?"
#: `forget` for a page of files.
FORGET_ITEMS = "DELETE FROM acl_group_grants WHERE object_type = 'item' AND object_id IN (?*)"

# A grant made directly is no longer a group's alone.
_MADE_DIRECT = "DELETE FROM acl_grants_by_group WHERE grant_id = ?"

# A direct grant taken back where a group still gives it: the row stays, as the group's.
KEEP_FOR_THE_GROUP = splice(
    """
INSERT INTO acl_grants_by_group (grant_id)
SELECT a.id FROM acl_grants a
 WHERE a.object_type = :type AND a.object_id IS :object AND a.subject_user_id = :user
   AND a.effect = :effect AND NOT {{LISTED}} AND {{GIVEN}}
""",
    LISTED=_BY_GROUP_ONLY,
    GIVEN=A_GROUP_GIVES,
)
DROP_UNLESS_A_GROUP_GIVES = splice(
    """
DELETE FROM acl_grants AS a
 WHERE a.object_type = :type AND a.object_id IS :object AND a.subject_user_id = :user
   AND a.effect = :effect AND NOT {{GIVEN}}
""",
    GIVEN=A_GROUP_GIVES,
)


async def _taking(connection: Connection, statement: str, values: dict[str, object]) -> None:
    """A statement that takes grants back. In a press that files what it defers, the files of a
    large one are left to the pages it runs after its write (`visibility_withdrawing`)."""
    await connection.execute(visibility_deferred.MAY_PAGE_IF_DEFERRING)
    await connection.execute_fetchall(statement, values)
    await connection.execute(visibility_deferred.NO_PAGE)


def _users(rows: Iterable[Row]) -> list[str]:
    return sorted({str(row["user_id"]) for row in rows})


async def _give_owed(
    connection: Connection,
    now: int,
    *,
    group: str | None = None,
    user: str | None = None,
    grant: tuple[str, str, str] | None = None,
    only: str | None = None,
    most: int = -1,
) -> list[str]:
    """Write each grant a group gives and no row says, listed as the group's: at most `most` of
    them, of the effect `only` where given, a restrict before any share. Answers the user of each
    row written."""
    kind, thing, effect = grant if grant is not None else (None, None, None)
    owed = list(
        await connection.execute_fetchall(
            _OWED,
            {
                "group": group,
                "user": user,
                "type": kind,
                "object": thing,
                "effect": effect,
                "only": only,
                "most": most,
            },
        )
    )
    for row in owed:
        grant_id = new_id()
        await connection.execute(
            _GIVE,
            (grant_id, row["object_type"], row["object_id"], row["user_id"], row["effect"], now),
        )
        await connection.execute(_LIST, (grant_id,))
    return [str(row["user_id"]) for row in owed]


async def _give_first(
    connection: Connection, now: int, group_id: str, grant: tuple[str, str, str] | None = None
) -> None:
    """What a press writes itself: every restrict the group owes, and the first few shares; of the
    one `grant`, where given."""
    await connection.execute(visibility_deferred.MAY_PAGE_IF_DEFERRING)
    await _give_owed(connection, now, group=group_id, grant=grant, only="restrict")
    await connection.execute(visibility_deferred.NO_PAGE)
    await _give_owed(connection, now, group=group_id, grant=grant, only="share", most=FIRST_PAGE)


async def give_page(connection: Connection, now: int, group_id: str, most: int) -> list[str]:
    """The next shares a group owes its guests, `most` at the most: the user of each written."""
    return await _give_owed(connection, now, group=group_id, most=most)


async def give(
    connection: Connection, group_id: str, kind: str, thing: str | None, effect: str, now: int
) -> list[str] | None:
    """Give a group one thing, and each member with it. None when there is no such group; the
    members otherwise, whether or not the group already had it."""
    spelled = thing or ""
    made = await connection.execute_fetchall(
        _ADD_GRANT,
        {
            "group": group_id,
            "type": kind,
            "object": spelled,
            "effect": effect,
            "now": now,
            "made": new_id(),
        },
    )
    if not list(made) and not await _is_group(connection, group_id):
        return None
    await _give_first(connection, now, group_id, (kind, spelled, effect))
    return await members(connection, group_id)


async def take_back(
    connection: Connection, group_id: str, kind: str, thing: str | None, effect: str
) -> list[str]:
    """Take one thing back from a group: a member keeps it only where it was also given to them
    directly or by another group. Answers the members."""
    spelled = thing or ""
    values = {"group": group_id, "type": kind, "object": spelled, "effect": effect}
    await connection.execute_fetchall(_DROP_GRANT, values)
    await _taking(connection, _DROP_ON_OBJECT, {"type": kind, "object": spelled, "effect": effect})
    return await members(connection, group_id)


async def add_member(connection: Connection, group_id: str, user_id: str, now: int) -> bool:
    """Put a guest in a group and give them what it holds. False for an admin, a user or a group
    that is not there, and a guest already in it."""
    added = await connection.execute_fetchall(
        _ADD_MEMBER, {"group": group_id, "user": user_id, "now": now}
    )
    if not list(added):
        return False
    await _give_first(connection, now, group_id)
    return True


async def remove_member(connection: Connection, group_id: str, user_id: str) -> bool:
    """Take a guest out of a group, and from them everything only that group gave: every such row
    goes in this one statement, so no grant of it outlives the write."""
    gone = await connection.execute_fetchall(_DROP_MEMBER, (group_id, user_id))
    if not list(gone):
        return False
    await _taking(connection, _DROP_OF_USERS, {"users": json.dumps([user_id])})
    return True


async def remove_group(connection: Connection, group_id: str) -> list[str] | None:
    """Remove a group: everything is taken back from it. Answers who was in it, None for no such
    group."""
    were = await members(connection, group_id)
    if not list(await connection.execute_fetchall(_DROP_GROUP, (group_id,))):
        return None
    await _taking(connection, _DROP_OF_USERS, {"users": json.dumps(were)})
    return were


async def members(connection: Connection, group_id: str) -> list[str]:
    return _users(await connection.execute_fetchall(_MEMBERS, (group_id,)))


async def _is_group(connection: Connection, group_id: str) -> bool:
    found = await connection.execute_fetchall("SELECT 1 FROM acl_groups WHERE id = ?", (group_id,))
    return bool(list(found))


async def forget(connection: Connection, kind: str, thing: str) -> None:
    """Take a thing that is going from every group; its grant rows go with the object's own."""
    await connection.execute(_FORGET, (kind, thing))


async def made_direct(connection: Connection, grant_id: str) -> None:
    """A grant was made to its user directly: it stands whatever their groups do."""
    await connection.execute(_MADE_DIRECT, (grant_id,))


async def keep_true(connection: Connection) -> None:
    """Hold the grants to what the groups say, on every start: a group's row no group gives is
    removed first, then a row a group gives and nothing says is written."""
    for table in ("acl_grants", "acl_groups", "users"):
        if not await table_exists(connection, table):
            return
    removed = list(await connection.execute_fetchall(_DROP_ANY))
    added = await _give_owed(connection, int(time.time()))
    if removed or added:
        log.warning("access.group_grants_repaired", removed=len(removed), given=len(added))


register_schema_invariant(COMPONENT, keep_true, after=["visibility"])
