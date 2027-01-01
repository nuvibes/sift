# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access import history_held_presses, history_seen_presses
from sift.kernel.access.history_presses import DROP_CLOSINGS, PRESS_COLUMNS_MADE, keep_presses
from sift.kernel.db import (
    Connection,
    register_last_id,
    register_schema_initializer,
    register_schema_invariant,
)
from sift.kernel.migrations import column_exists
from sift.kernel.sql_splice import splice

COMPONENT = "workbench"
VERSION = 25

_RENAMES_SAID_AS_MOVES = """
UPDATE workbench_decisions SET verb = 'renamed'
 WHERE queue = 'ledger' AND verb = 'moved' AND actor_kind = 'user' AND json_valid(payload)
   AND EXISTS (
     SELECT 1 FROM workbench_decision_subjects s
      WHERE s.decision_id = workbench_decisions.id AND s.kind = 'folder'
        AND rtrim(s.name, replace(s.name, '/', ''))
          = rtrim(json_extract(payload, '$.before'),
                  replace(json_extract(payload, '$.before'), '/', '')))
"""

_CREATE_DECISIONS = splice(
    """
CREATE TABLE IF NOT EXISTS workbench_decisions (
  id          TEXT PRIMARY KEY,
  queue       TEXT NOT NULL,
  user_id     TEXT REFERENCES users(id) ON DELETE SET NULL,
  title       TEXT NOT NULL,
  detail      TEXT NOT NULL,
  payload     TEXT NOT NULL,
  decided_at  INTEGER NOT NULL,
  reversed_at INTEGER,
  verb        TEXT,
  actor_kind  TEXT,
  actor_id    TEXT,
  object_kind TEXT,
  object_id   TEXT,
  object_name TEXT,
  touched     INTEGER,
  client_kind TEXT,
  device_id   TEXT,
  under       TEXT,
  {{PRESS_COLUMNS}}
)
""",
    PRESS_COLUMNS=PRESS_COLUMNS_MADE,
)

_ADD_CLIENT = (
    ("client_kind", "ALTER TABLE workbench_decisions ADD COLUMN client_kind TEXT"),
    ("device_id", "ALTER TABLE workbench_decisions ADD COLUMN device_id TEXT"),
)

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_workbench_decided ON workbench_decisions(decided_at DESC, id DESC)",
    "CREATE INDEX IF NOT EXISTS ix_workbench_object"
    " ON workbench_decisions(object_kind, object_id, decided_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_workbench_actor ON workbench_decisions(actor_id, decided_at DESC)",
)

_ACTOR_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_workbench_actor_queue"
    " ON workbench_decisions(actor_id, queue, decided_at)",
    "CREATE INDEX IF NOT EXISTS ix_workbench_actor_verb"
    " ON workbench_decisions(actor_id, verb, decided_at)",
)

_USER_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_workbench_user ON workbench_decisions(user_id)"
    " WHERE user_id IS NOT NULL"
)

_ADD_UNDER = "ALTER TABLE workbench_decisions ADD COLUMN under TEXT"
_UNDER_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_workbench_under"
    " ON workbench_decisions(under, decided_at, id) WHERE under IS NOT NULL"
)

_CREATE_SUBJECTS = """
CREATE TABLE IF NOT EXISTS workbench_decision_subjects (
  decision_id TEXT NOT NULL REFERENCES workbench_decisions(id) ON DELETE CASCADE,
  kind        TEXT NOT NULL,
  subject_id  TEXT NOT NULL,
  name        TEXT,
  PRIMARY KEY (decision_id, kind, subject_id)
)
"""

_SUBJECT_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_workbench_subject"
    " ON workbench_decision_subjects(kind, subject_id)",
)


async def _says_who_acted(connection: Connection) -> bool:
    return bool(
        await connection.execute_fetchall(
            "SELECT 1 FROM pragma_table_xinfo('workbench_decisions') WHERE name = 'actor_kind'", ()
        )
    )


async def initialize_workbench(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        for statement in (
            _CREATE_DECISIONS,
            *_INDEXES,
            *_ACTOR_INDEXES,
            _USER_INDEX,
            _UNDER_INDEX,
            _CREATE_SUBJECTS,
            *_SUBJECT_INDEXES,
        ):
            await connection.execute(statement)
    if 0 < on_disk < 16:
        await _add_client(connection)
    if 0 < on_disk < 20:
        for statement in _ACTOR_INDEXES:
            await connection.execute(statement)
    if 0 < on_disk < 21:
        await connection.execute(_USER_INDEX)
    if 0 < on_disk < 24:
        await _add_under(connection)
        await connection.execute(DROP_CLOSINGS)
    if on_disk < 25:
        await keep_presses(connection)
    if 0 < on_disk < 25 and await _says_who_acted(connection):
        await connection.execute(_RENAMES_SAID_AS_MOVES)


async def _add_client(connection: Connection) -> None:
    for column, statement in _ADD_CLIENT:
        if not await column_exists(connection, "workbench_decisions", column):
            await connection.execute(statement)


async def _add_under(connection: Connection) -> None:
    if not await column_exists(connection, "workbench_decisions", "under"):
        await connection.execute(_ADD_UNDER)
    await connection.execute(_UNDER_INDEX)


register_schema_initializer(
    COMPONENT, VERSION, initialize_workbench, depends_on=["identity"], baseline=15, leads=True
)
register_last_id(COMPONENT, "SELECT MAX(id) AS last FROM workbench_decisions")
register_schema_invariant("workbench_presses", keep_presses)


async def initialize_held(connection: Connection, on_disk: int) -> None:
    if on_disk < 2:
        await history_held_presses.drop_older(connection)
    if on_disk < 3:
        await history_held_presses.keep_true(connection)


register_schema_initializer(
    "workbench_held",
    3,
    initialize_held,
    depends_on=[COMPONENT, "visibility", "gone_from_hidden"],
    baseline=1,
)
register_schema_invariant(
    "workbench_held",
    history_held_presses.keep_true,
    after=["workbench_presses", "visibility", "gone_from_hidden"],
)


async def initialize_seen(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await history_seen_presses.keep_true(connection)


register_schema_initializer(
    "workbench_seen", 1, initialize_seen, depends_on=[COMPONENT, "visibility"], baseline=1
)
register_schema_invariant(
    "workbench_seen",
    history_seen_presses.keep_true,
    after=["workbench_presses", "visibility"],
)
