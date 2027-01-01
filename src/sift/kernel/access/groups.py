# SPDX-License-Identifier: AGPL-3.0-or-later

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

A_GROUP_GIVES = splice(_GIVES, WHICH="")
ANOTHER_GROUP_GIVES = splice(_GIVES, WHICH="m.group_id <> :group AND ")

_BY_GROUP_ONLY = "EXISTS (SELECT 1 FROM acl_grants_by_group b WHERE b.grant_id = a.id)"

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

_FORGET = "DELETE FROM acl_group_grants WHERE object_type = ? AND object_id = ?"
FORGET_ITEMS = "DELETE FROM acl_group_grants WHERE object_type = 'item' AND object_id IN (?*)"

_MADE_DIRECT = "DELETE FROM acl_grants_by_group WHERE grant_id = ?"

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
    await connection.execute(visibility_deferred.MAY_PAGE_IF_DEFERRING)
    await _give_owed(connection, now, group=group_id, grant=grant, only="restrict")
    await connection.execute(visibility_deferred.NO_PAGE)
    await _give_owed(connection, now, group=group_id, grant=grant, only="share", most=FIRST_PAGE)


async def give_page(connection: Connection, now: int, group_id: str, most: int) -> list[str]:
    return await _give_owed(connection, now, group=group_id, most=most)


async def give(
    connection: Connection, group_id: str, kind: str, thing: str | None, effect: str, now: int
) -> list[str] | None:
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
    spelled = thing or ""
    values = {"group": group_id, "type": kind, "object": spelled, "effect": effect}
    await connection.execute_fetchall(_DROP_GRANT, values)
    await _taking(connection, _DROP_ON_OBJECT, {"type": kind, "object": spelled, "effect": effect})
    return await members(connection, group_id)


async def add_member(connection: Connection, group_id: str, user_id: str, now: int) -> bool:
    added = await connection.execute_fetchall(
        _ADD_MEMBER, {"group": group_id, "user": user_id, "now": now}
    )
    if not list(added):
        return False
    await _give_first(connection, now, group_id)
    return True


async def remove_member(connection: Connection, group_id: str, user_id: str) -> bool:
    gone = await connection.execute_fetchall(_DROP_MEMBER, (group_id, user_id))
    if not list(gone):
        return False
    await _taking(connection, _DROP_OF_USERS, {"users": json.dumps([user_id])})
    return True


async def remove_group(connection: Connection, group_id: str) -> list[str] | None:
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
    await connection.execute(_FORGET, (kind, thing))


async def made_direct(connection: Connection, grant_id: str) -> None:
    await connection.execute(_MADE_DIRECT, (grant_id,))


async def keep_true(connection: Connection) -> None:
    for table in ("acl_grants", "acl_groups", "users"):
        if not await table_exists(connection, table):
            return
    removed = list(await connection.execute_fetchall(_DROP_ANY))
    added = await _give_owed(connection, int(time.time()))
    if removed or added:
        log.warning("access.group_grants_repaired", removed=len(removed), given=len(added))


register_schema_invariant(COMPONENT, keep_true, after=["visibility"])
