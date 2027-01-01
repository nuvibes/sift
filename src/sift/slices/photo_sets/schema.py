# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.photo_sets_deleting import CREATE_DELETING, not_being_deleted
from sift.kernel.db import Connection, register_schema_initializer
from sift.kernel.ledger import place_under
from sift.kernel.migrations import column_exists
from sift.kernel.sql_splice import splice

UNDO_COMPONENT = "photo_set_undo"
UNDO_VERSION = 7

_CREATE_PLACES = """
CREATE TABLE IF NOT EXISTS photo_set_places (
  event_id     TEXT NOT NULL REFERENCES workbench_decisions(id) ON DELETE CASCADE,
  photo_set_id TEXT NOT NULL REFERENCES photo_sets(id) ON DELETE CASCADE,
  asset_id     TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  position     INTEGER,
  PRIMARY KEY (event_id, asset_id)
)
"""

_CREATE_BEFORE = """
CREATE TABLE IF NOT EXISTS photo_set_before (
  event_id     TEXT PRIMARY KEY REFERENCES workbench_decisions(id) ON DELETE CASCADE,
  photo_set_id TEXT NOT NULL REFERENCES photo_sets(id) ON DELETE CASCADE,
  field        TEXT NOT NULL,
  held         TEXT
)
"""


_CREATE_FILLING = """
CREATE TABLE IF NOT EXISTS photo_set_filling (
  photo_set_id TEXT PRIMARY KEY REFERENCES photo_sets(id) ON DELETE CASCADE,
  total        INTEGER NOT NULL,
  done         INTEGER NOT NULL DEFAULT 0,
  act_id       TEXT,
  user_id      TEXT NOT NULL,
  created_at   INTEGER NOT NULL,
  receipt_id   TEXT
)
"""

_ADD_RECEIPT = "ALTER TABLE photo_set_filling ADD COLUMN receipt_id TEXT"

_PRESSES_BEFORE = """
SELECT r.id AS receipt, a.value AS act, NULL AS photo_set_id
  FROM workbench_decisions r, json_each(r.payload, '$.acts') a
 WHERE r.queue = :queue AND json_valid(r.payload)
UNION
SELECT r.id, f.act_id, f.photo_set_id
  FROM workbench_decisions r, json_each(r.payload, '$.sets') s
  JOIN photo_set_filling f ON f.photo_set_id = json_extract(s.value, '$.id')
 WHERE r.queue = :queue AND json_valid(r.payload)
"""
_FILLING_UNDER = (
    "UPDATE photo_set_filling SET receipt_id = ? WHERE photo_set_id = ? AND receipt_id IS NULL"
)

_CREATE_CHOSEN = """
CREATE TABLE IF NOT EXISTS photo_set_chosen (
  photo_set_id TEXT PRIMARY KEY REFERENCES photo_set_filling(photo_set_id) ON DELETE CASCADE,
  asset_ids    TEXT NOT NULL
)
"""

_CREATE_KEPT_OUT = """
CREATE TABLE IF NOT EXISTS photo_set_kept_out (
  zip_name  TEXT NOT NULL,
  folder_id TEXT NOT NULL,
  kept_at   INTEGER NOT NULL,
  -- Where the folder was, by its path; NULL until a scan next finds the ZIP file.
  place     TEXT,
  PRIMARY KEY (zip_name, folder_id)
)
"""

_FILLING_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_photo_set_filling_left"
    " ON photo_set_filling(photo_set_id) WHERE done < total"
)


NONE_LEFT_BEFORE = splice(
    """
UPDATE workbench_decisions SET payload = json_set(payload, '$.none_left', json('true'))
 WHERE queue = ? AND reversed_at IS NULL
   AND CASE WHEN json_valid(payload) THEN json_array_length(payload, '$.sets') > 0 END
   AND NOT EXISTS (SELECT 1 FROM json_each(CASE WHEN json_valid(workbench_decisions.payload)
                                                THEN workbench_decisions.payload ELSE '{}' END,
                                           '$.sets') one
                     JOIN photo_sets ps ON ps.id = one.value ->> 'id' WHERE {{STANDS}})""",
    STANDS=not_being_deleted("ps.id"),
)


async def initialize_photo_set_undo(connection: Connection, on_disk: int) -> None:
    await connection.execute(_CREATE_PLACES)
    await connection.execute(_CREATE_BEFORE)
    if on_disk < 2:
        await connection.execute(_CREATE_FILLING)
        await connection.execute(_CREATE_CHOSEN)
        await connection.execute(_FILLING_INDEX)
    if on_disk < 3:
        await connection.execute(CREATE_DELETING)
    if 0 < on_disk < 4:
        if not await column_exists(connection, "photo_set_filling", "receipt_id"):
            await connection.execute(_ADD_RECEIPT)
        await _presses_before_on(connection)
    await _keep_out_past_the_folder(connection)
    if 0 < on_disk < 6:
        from sift.slices.photo_sets.by_hand import QUEUE

        # nosemgrep: sift-no-string-built-sql
        await connection.execute(NONE_LEFT_BEFORE, (QUEUE,))


async def _keep_out_past_the_folder(connection: Connection) -> None:
    await connection.execute(_CREATE_KEPT_OUT)
    if await column_exists(connection, "photo_set_kept_out", "place"):
        return
    await connection.execute("ALTER TABLE photo_set_kept_out RENAME TO photo_set_kept_out_before")
    await connection.execute("DROP INDEX IF EXISTS ix_photo_set_kept_out_folder")
    await connection.execute(_CREATE_KEPT_OUT)
    await connection.execute(
        "INSERT INTO photo_set_kept_out (zip_name, folder_id, kept_at)"
        " SELECT zip_name, folder_id, kept_at FROM photo_set_kept_out_before"
    )
    await connection.execute("DROP TABLE photo_set_kept_out_before")


async def _presses_before_on(connection: Connection) -> None:
    from sift.slices.photo_sets.by_hand import QUEUE

    acts: dict[str, list[str]] = {}
    for row in await connection.execute_fetchall(_PRESSES_BEFORE, {"queue": QUEUE}):
        receipt = str(row["receipt"])
        if row["act"] is not None:
            acts.setdefault(receipt, []).append(str(row["act"]))
        if row["photo_set_id"] is not None:
            await connection.execute(_FILLING_UNDER, (receipt, str(row["photo_set_id"])))
    for receipt, own in acts.items():
        await place_under(connection, receipt, own)


register_schema_initializer(
    UNDO_COMPONENT,
    UNDO_VERSION,
    initialize_photo_set_undo,
    depends_on=["access", "content", "workbench"],
    baseline=1,
)
