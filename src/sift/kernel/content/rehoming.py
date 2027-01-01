# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_arrival, telling
from sift.kernel.content.library import ROOT_REL_PATH, RootKind, RootOverlap, overlaps
from sift.kernel.content.transfers import FolderChange
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id

Inherit = Callable[[Connection, FolderChange], Awaitable[None]]

_ROOTS = "SELECT id, name, abs_path FROM library_roots"
_INSERT_ROOT = (
    "INSERT INTO library_roots (id, name, abs_path, kind, created_at) VALUES (?, ?, ?, ?, ?)"
)

_REACHED_FROM_ABOVE = """
SELECT DISTINCT g.subject_user_id AS user_id FROM acl_grants g
 WHERE g.effect = ?
   AND ((g.object_type = 'folder'
         AND g.object_id IN (SELECT ancestor_id FROM folder_ancestry
                              WHERE folder_id = ? AND depth > 0))
        OR (g.object_type = 'root' AND g.object_id = ?))
 ORDER BY 1
"""
_GIVE = """
INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)
VALUES (?, 'folder', ?, ?, ?, ?)
ON CONFLICT (object_type, object_id, subject_user_id, effect) DO NOTHING
RETURNING id
"""

_AS_THE_GROUPS = """
INSERT INTO acl_grants_by_group (grant_id)
SELECT :made WHERE NOT EXISTS (
  SELECT 1 FROM acl_grants g
   WHERE g.subject_user_id = :user AND g.effect = :effect
     AND ((g.object_type = 'folder'
           AND g.object_id IN (SELECT ancestor_id FROM folder_ancestry
                                WHERE folder_id = :folder AND depth > 0))
          OR (g.object_type = 'root' AND g.object_id = :root))
     AND NOT EXISTS (SELECT 1 FROM acl_grants_by_group b WHERE b.grant_id = g.id))
"""
_GIVE_THE_GROUPS = """
INSERT OR IGNORE INTO acl_group_grants
       (group_id, object_type, object_id, effect, created_at, made)
SELECT DISTINCT gg.group_id, 'folder', :folder, gg.effect, :now, :made FROM acl_group_grants gg
 WHERE (gg.object_type = 'folder'
        AND gg.object_id IN (SELECT ancestor_id FROM folder_ancestry
                              WHERE folder_id = :folder AND depth > 0))
    OR (gg.object_type = 'root' AND gg.object_id = :root)
"""

_HIDDEN_FROM_ABOVE = """
SELECT user_id FROM root_user_state WHERE root_id = ? AND hidden = 1
UNION
SELECT h.user_id FROM folder_user_state h
  JOIN folder_ancestry an ON an.ancestor_id = h.folder_id
 WHERE an.folder_id = ? AND an.depth > 0 AND h.hidden = 1
ORDER BY 1
"""
_HIDE = """
INSERT INTO folder_user_state (folder_id, user_id, hidden, hidden_at, updated_at)
VALUES (?, ?, 1, ?, ?)
ON CONFLICT (folder_id, user_id) DO UPDATE SET
    hidden     = 1,
    hidden_at  = COALESCE(folder_user_state.hidden_at, excluded.hidden_at),
    updated_at = excluded.updated_at
"""

_BELOW = """
SELECT id, rel_path FROM folders
 WHERE root_id = ? AND substr(rel_path, 1, ?) = ?
 ORDER BY rel_path
"""
_MAKE_TOP = "UPDATE folders SET root_id = ?, parent_id = NULL, rel_path = ?, name = ? WHERE id = ?"
_REHOME = "UPDATE folders SET root_id = ?, rel_path = ? WHERE id = ?"


def overlap_refusal(target: Path, roots: Sequence[tuple[str, str]]) -> str | None:
    for name, abs_path in roots:
        if overlaps(target, Path(abs_path)):
            return (
                f"That location overlaps the library folder '{name}'. Choose a location outside "
                "every library folder."
            )
    return None


async def register(
    database: Database,
    change: FolderChange,
    *,
    name: str,
    kind: RootKind,
    now: int,
    inherit: Sequence[Inherit] = (),
    then: tuple[str, tuple[Any, ...]],
) -> None:
    async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
        roots = [
            (str(row["name"]), str(row["abs_path"]))
            for row in await connection.execute_fetchall(_ROOTS)
        ]
        refused = overlap_refusal(Path(change.to_abs_path), roots)
        if refused is not None:
            raise RootOverlap(refused)
        await connection.execute(
            _INSERT_ROOT, (change.to_root_id, name, change.to_abs_path, kind.value, now)
        )
        await _give_what_reached_it(connection, change, now=now)
        await _rehome_folders(connection, change, name=name)
        for one in inherit:
            await one(connection, change)
        await connection.execute(*then)
        announce_arrival()


async def _give_what_reached_it(connection: Connection, change: FolderChange, *, now: int) -> None:
    for effect in ("restrict", "share"):
        reached = await connection.execute_fetchall(
            _REACHED_FROM_ABOVE, (effect, change.folder_id, change.from_root_id)
        )
        for row in reached:
            user = str(row["user_id"])
            made = await connection.execute_fetchall(
                _GIVE, (new_id(), change.folder_id, user, effect, now)
            )
            for one in made:
                await connection.execute(
                    _AS_THE_GROUPS,
                    {
                        "made": str(one["id"]),
                        "user": user,
                        "effect": effect,
                        "folder": change.folder_id,
                        "root": change.from_root_id,
                    },
                )
    await connection.execute(
        _GIVE_THE_GROUPS,
        {"folder": change.folder_id, "root": change.from_root_id, "now": now, "made": new_id()},
    )
    hidden = await connection.execute_fetchall(
        _HIDDEN_FROM_ABOVE, (change.from_root_id, change.folder_id)
    )
    for row in hidden:
        await connection.execute(_HIDE, (change.folder_id, str(row["user_id"]), now, now))


async def _rehome_folders(connection: Connection, change: FolderChange, *, name: str) -> None:
    prefix = change.from_rel_path + "/"
    below = list(
        await connection.execute_fetchall(_BELOW, (change.from_root_id, len(prefix), prefix))
    )
    await connection.execute(_MAKE_TOP, (change.to_root_id, ROOT_REL_PATH, name, change.folder_id))
    for row in below:
        await connection.execute(
            _REHOME, (change.to_root_id, str(row["rel_path"])[len(prefix) :], str(row["id"]))
        )
