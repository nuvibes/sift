# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from typing import Final

from sift.kernel.db import Connection, register_schema_initializer
from sift.kernel.sql_splice import splice

_NOW = "CAST(strftime('%s', 'now') AS INTEGER)"

CREATE: Final = """
CREATE TABLE IF NOT EXISTS held_paths (
  abs_path TEXT NOT NULL,
  kind     TEXT NOT NULL CHECK (kind IN ('root', 'folder')),
  rel_path TEXT NOT NULL,
  user_id  TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  held     TEXT NOT NULL CHECK (held IN ('hidden', 'restricted')),
  at       INTEGER NOT NULL,
  was      TEXT,
  PRIMARY KEY (abs_path, kind, rel_path, user_id, held)
) WITHOUT ROWID
"""

_KEEP = """
INSERT INTO held_paths (abs_path, kind, rel_path, user_id, held, at, was)
SELECT kept.abs_path, '{{KIND}}', kept.rel_path, kept.user_id, '{{HELD}}', {{NOW}}, kept.was
  FROM ({{KEPT}}) kept
 WHERE true
ON CONFLICT(abs_path, kind, rel_path, user_id, held) DO UPDATE SET
  at = excluded.at, was = excluded.was"""

_FOLDER = {
    "hidden": "SELECT r.abs_path AS abs_path, gone.rel_path AS rel_path, gone.id AS was,"
    " s.user_id AS user_id"
    " FROM {{GONE}} CROSS JOIN folder_user_state s ON s.folder_id = gone.id AND s.hidden = 1",
    "restricted": "SELECT r.abs_path AS abs_path, gone.rel_path AS rel_path, gone.id AS was,"
    " s.subject_user_id AS user_id FROM {{GONE}} CROSS JOIN acl_grants s"
    " ON s.object_type = 'folder' AND s.object_id = gone.id AND s.effect = 'restrict'",
}
_ROOT = {
    "hidden": "SELECT r.abs_path AS abs_path, '' AS rel_path, r.id AS was, s.user_id AS user_id"
    " FROM {{ROOT}} CROSS JOIN root_user_state s ON s.root_id = r.id AND s.hidden = 1",
    "restricted": "SELECT r.abs_path AS abs_path, '' AS rel_path, r.id AS was,"
    " s.subject_user_id AS user_id FROM {{ROOT}} CROSS JOIN acl_grants s"
    " ON s.object_type = 'root' AND s.object_id = r.id AND s.effect = 'restrict'",
}

_UNDER_OLD = (
    "folder_ancestry sub CROSS JOIN folders gone ON gone.id = sub.folder_id"
    " CROSS JOIN library_roots r ON r.id = gone.root_id WHERE sub.ancestor_id = OLD.id"
)
_OF_OLD_ROOT = (
    "folders gone CROSS JOIN (SELECT OLD.abs_path AS abs_path) r WHERE gone.root_id = OLD.id"
)
_LISTED = (
    "json_each(:folders) one CROSS JOIN folders gone ON gone.id = one.value"
    " CROSS JOIN library_roots r ON r.id = gone.root_id WHERE true"
)


def _kept(source: dict[str, str], kind: str, **names: str) -> list[str]:
    return [
        splice(_KEEP, KIND=kind, HELD=held, NOW=names["NOW"], KEPT=_placed(reads, names))
        for held, reads in source.items()
    ]


def _placed(reads: str, names: dict[str, str]) -> str:
    source, _, where = names.get("GONE", names.get("ROOT", "")).partition(" WHERE ")
    filled = reads.replace("{{GONE}}", source).replace("{{ROOT}}", source)
    return splice("{{READ}} WHERE {{WHERE}}", READ=filled, WHERE=where) if where else filled


_ON_FOLDER_DELETE = _kept(_FOLDER, "folder", NOW=_NOW, GONE=_UNDER_OLD)
_ON_ROOT_DELETE = [
    *_kept(_FOLDER, "folder", NOW=_NOW, GONE=_OF_OLD_ROOT),
    *_kept(_ROOT, "root", NOW=_NOW, ROOT="(SELECT OLD.id AS id, OLD.abs_path AS abs_path) r"),
]
_LISTED_FOLDERS = _kept(_FOLDER, "folder", NOW=":now", GONE=_LISTED)
_LISTED_ROOT = _kept(_ROOT, "root", NOW=":now", ROOT="library_roots r WHERE r.id = :root")

_BACK_ON_FOLDER = (
    """
INSERT INTO folder_user_state (folder_id, user_id, hidden, hidden_at, updated_at)
SELECT NEW.id, k.user_id, 1, {{NOW}}, {{NOW}} FROM held_paths k
  CROSS JOIN library_roots r ON r.id = NEW.root_id AND r.abs_path = k.abs_path
 WHERE k.kind = 'folder' AND k.rel_path = NEW.rel_path AND k.held = 'hidden'
ON CONFLICT(folder_id, user_id) DO UPDATE SET
  hidden = 1, hidden_at = excluded.hidden_at, updated_at = excluded.updated_at""",
    """
INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)
SELECT upper(hex(randomblob(13))), 'folder', NEW.id, k.user_id, 'restrict', {{NOW}}
  FROM held_paths k
  CROSS JOIN library_roots r ON r.id = NEW.root_id AND r.abs_path = k.abs_path
 WHERE k.kind = 'folder' AND k.rel_path = NEW.rel_path AND k.held = 'restricted'
ON CONFLICT(object_type, object_id, subject_user_id, effect) DO NOTHING""",
    """
UPDATE held_carried SET through = NEW.id
 WHERE through IN (SELECT k.was FROM held_paths k
                    WHERE k.kind = 'folder' AND k.rel_path = NEW.rel_path AND k.abs_path =
                          (SELECT r.abs_path FROM library_roots r WHERE r.id = NEW.root_id))""",
    """
DELETE FROM held_paths
 WHERE kind = 'folder' AND rel_path = NEW.rel_path
   AND abs_path = (SELECT r.abs_path FROM library_roots r WHERE r.id = NEW.root_id)""",
)
_BACK_ON_ROOT = (
    """
INSERT INTO root_user_state (root_id, user_id, hidden, hidden_at, updated_at)
SELECT NEW.id, k.user_id, 1, {{NOW}}, {{NOW}} FROM held_paths k
 WHERE k.kind = 'root' AND k.abs_path = NEW.abs_path AND k.held = 'hidden'
ON CONFLICT(root_id, user_id) DO UPDATE SET
  hidden = 1, hidden_at = excluded.hidden_at, updated_at = excluded.updated_at""",
    """
INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)
SELECT upper(hex(randomblob(13))), 'root', NEW.id, k.user_id, 'restrict', {{NOW}}
  FROM held_paths k
 WHERE k.kind = 'root' AND k.abs_path = NEW.abs_path AND k.held = 'restricted'
ON CONFLICT(object_type, object_id, subject_user_id, effect) DO NOTHING""",
    """
UPDATE held_carried SET through = NEW.id
 WHERE through IN (SELECT k.was FROM held_paths k
                    WHERE k.kind = 'root' AND k.abs_path = NEW.abs_path)""",
    "\nDELETE FROM held_paths WHERE kind = 'root' AND abs_path = NEW.abs_path",
)


def _trigger(name: str, when: str, table: str, body: list[str] | tuple[str, ...]) -> str:
    return splice(
        "CREATE TRIGGER IF NOT EXISTS {{NAME}} {{WHEN}} ON {{TABLE}}\nBEGIN{{BODY}};\nEND",
        NAME=name,
        WHEN=when,
        TABLE=table,
        BODY=";".join(one.replace("{{NOW}}", _NOW) for one in body),
    )


TRIGGERS: Final = (
    _trigger("held_path_folder_departs", "BEFORE DELETE", "folders", _ON_FOLDER_DELETE),
    _trigger("held_path_root_departs", "BEFORE DELETE", "library_roots", _ON_ROOT_DELETE),
    _trigger("held_path_folder_back", "AFTER INSERT", "folders", _BACK_ON_FOLDER),
    _trigger("held_path_root_back", "AFTER INSERT", "library_roots", _BACK_ON_ROOT),
)


async def keep(connection: Connection, folders: str, root_id: str | None) -> None:
    asked = {"folders": folders, "now": int(time.time())}
    for statement in _LISTED_FOLDERS:
        # nosemgrep: sift-no-string-built-sql
        await connection.execute(statement, asked)
    if root_id is not None:
        for statement in _LISTED_ROOT:
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(statement, {"root": root_id, "now": asked["now"]})


COMPONENT: Final = "held_paths"
VERSION: Final = 2
_BEFORE: Final = (
    "DROP TRIGGER IF EXISTS held_path_folder_departs",
    "DROP TRIGGER IF EXISTS held_path_root_departs",
    "DROP TRIGGER IF EXISTS held_path_folder_back",
    "DROP TRIGGER IF EXISTS held_path_root_back",
    "ALTER TABLE held_paths RENAME TO held_paths_before",
)
_AFTER: Final = (
    "INSERT INTO held_paths (abs_path, kind, rel_path, user_id, held, at)"
    " SELECT abs_path, kind, rel_path, user_id, held, at FROM held_paths_before",
    "DROP TABLE held_paths_before",
)


async def _keep_the_row_that_went(connection: Connection) -> None:
    for statement in (*_BEFORE, CREATE, *_AFTER):
        # nosemgrep: sift-no-string-built-sql
        await connection.execute(statement)


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(CREATE)
    if 0 < on_disk < 2:
        await _keep_the_row_that_went(connection)
    if on_disk < 2:
        for trigger in TRIGGERS:
            await connection.execute(trigger)


register_schema_initializer(
    COMPONENT,
    VERSION,
    initialize,
    depends_on=["library", "content", "user_state", "access", "held_follows"],
    baseline=1,
)
