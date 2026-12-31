# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ledger: what was decided or done, and enough to put it back."""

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

# A new name in the same folder was recorded as a move before a rename had a word of its own: the
# folder's path now and its path before share their parent.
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

# `actor_kind` and `actor_id` outlive a deleted user; `object_name` is the name at the time.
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
    # Everything one actor did, on the snapshot that survives deletion.
    "CREATE INDEX IF NOT EXISTS ix_workbench_actor ON workbench_decisions(actor_id, decided_at DESC)",
)

#: Version 20: one actor's first or latest decision on a queue, or of a verb, as a seek. Through
#: `ix_workbench_actor` either walks everything the actor ever did.
_ACTOR_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_workbench_actor_queue"
    " ON workbench_decisions(actor_id, queue, decided_at)",
    "CREATE INDEX IF NOT EXISTS ix_workbench_actor_verb"
    " ON workbench_decisions(actor_id, verb, decided_at)",
)

#: Version 21: deleting a User sets `user_id` to NULL on its rows, and without this the foreign key
#: walks every row of the history to find them.
_USER_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_workbench_user ON workbench_decisions(user_id)"
    " WHERE user_id IS NOT NULL"
)

#: Version 23: the receipt an act was written under (`ledger.record_event`), and the acts under
#: one receipt as a seek. No foreign key: the act is written as its own row and keeps the pointer.
_ADD_UNDER = "ALTER TABLE workbench_decisions ADD COLUMN under TEXT"
_UNDER_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_workbench_under"
    " ON workbench_decisions(under, decided_at, id) WHERE under IS NOT NULL"
)

# No foreign key on `subject_id`: a link vanishing with the person would rewrite the past.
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
    """Whether the record has the column an act's actor is read from (a test's own table may not)."""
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
        # What the fold's key reads (23), before the key; the closings' index made again below.
        await _add_under(connection)
        await connection.execute(DROP_CLOSINGS)
    if on_disk < 25:
        # The presses (19), each press's own totals (22): owed, and summed behind the start a page
        # per write (`history_press_totals.fill_owed`), and the closings' index with what the feed
        # narrows them on (24). One step: a key whose rule changed marks every act again. Here (25)
        # and not at the boot's own look: what Hidden holds back has no trigger on the rows yet.
        await keep_presses(connection)
    if 0 < on_disk < 25 and await _says_who_acted(connection):
        await connection.execute(_RENAMES_SAID_AS_MOVES)


async def _add_client(connection: Connection) -> None:
    """Each only where it is missing, so a replayed step adds nothing."""
    for column, statement in _ADD_CLIENT:
        if not await column_exists(connection, "workbench_decisions", column):
            await connection.execute(statement)


async def _add_under(connection: Connection) -> None:
    """The column an act names its receipt in, and its index, where either is missing."""
    if not await column_exists(connection, "workbench_decisions", "under"):
        await connection.execute(_ADD_UNDER)
    await connection.execute(_UNDER_INDEX)


register_schema_initializer(
    COMPONENT, VERSION, initialize_workbench, depends_on=["identity"], baseline=15, leads=True
)
register_last_id(COMPONENT, "SELECT MAX(id) AS last FROM workbench_decisions")
# Every boot as well: a rebuild of the table takes its triggers.
register_schema_invariant("workbench_presses", keep_presses)


async def initialize_held(connection: Connection, on_disk: int) -> None:
    """What each User's Hidden holds back from each press: owed whole, and counted behind the
    start a page per write (`history_held_presses.fill_owed`)."""
    if on_disk < 2:
        await history_held_presses.drop_older(connection)
    if on_disk < 3:
        await history_held_presses.keep_true(connection)


# A part of its own: it is kept from other parts' tables, which come up after the record.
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
    """Which presses each guest is told of by its files: found behind the start, a page per write
    (`history_seen_presses.fill_owed`)."""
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
