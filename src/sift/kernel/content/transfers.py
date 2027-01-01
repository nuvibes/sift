# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sift.kernel.db import Connection, Database, Row, register_schema_initializer
from sift.kernel.log import get_logger

log = get_logger(__name__)

COMPONENT = "file_transfers"
VERSION = 1

_CREATE = """
CREATE TABLE IF NOT EXISTS file_transfers (
  id            TEXT PRIMARY KEY,
  location_id   TEXT NOT NULL,
  asset_id      TEXT NOT NULL,
  from_root_id  TEXT NOT NULL,
  from_rel_path TEXT NOT NULL,
  to_root_id    TEXT NOT NULL,
  to_rel_path   TEXT NOT NULL,
  to_folder_id  TEXT,
  -- The name the copy is written under beside `to_rel_path`, until it has been checked.
  staging       TEXT NOT NULL,
  step          TEXT NOT NULL,
  size_bytes    INTEGER,
  digest        TEXT,
  -- 1 when the file is an archive: every picture indexed from it moves with it, repointed together.
  whole_archive INTEGER NOT NULL DEFAULT 0,
  started_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL
)
"""

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_file_transfers_to ON file_transfers(to_root_id, to_rel_path)",
    "CREATE INDEX IF NOT EXISTS ix_file_transfers_from"
    " ON file_transfers(from_root_id, from_rel_path)",
)

_CREATE_FOLDERS = """
CREATE TABLE IF NOT EXISTS folder_transfers (
  id            TEXT PRIMARY KEY,
  folder_id     TEXT NOT NULL,
  from_root_id  TEXT NOT NULL,
  from_rel_path TEXT NOT NULL,
  to_root_id    TEXT NOT NULL,
  to_abs_path   TEXT NOT NULL,
  step          TEXT NOT NULL,
  made_target   INTEGER NOT NULL DEFAULT 0,
  requested_by  TEXT,
  started_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL
)
"""


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE)
        for index in _INDEXES:
            await connection.execute(index)
        await connection.execute(_CREATE_FOLDERS)


register_schema_initializer(COMPONENT, VERSION, initialize, baseline=1)


class Step(StrEnum):
    INTENT = "intent"
    VERIFIED = "verified"
    PLACED = "placed"
    REPOINTED = "repointed"


@dataclass(frozen=True, slots=True)
class Transfer:
    id: str
    location_id: str
    asset_id: str
    from_root_id: str
    from_rel_path: str
    to_root_id: str
    to_rel_path: str
    to_folder_id: str | None
    staging: str
    step: Step
    size_bytes: int | None = None
    digest: str | None = None
    archive: bool = False


def _transfer(row: Row) -> Transfer:
    return Transfer(
        id=str(row["id"]),
        location_id=str(row["location_id"]),
        asset_id=str(row["asset_id"]),
        from_root_id=str(row["from_root_id"]),
        from_rel_path=str(row["from_rel_path"]),
        to_root_id=str(row["to_root_id"]),
        to_rel_path=str(row["to_rel_path"]),
        to_folder_id=None if row["to_folder_id"] is None else str(row["to_folder_id"]),
        staging=str(row["staging"]),
        step=Step(str(row["step"])),
        size_bytes=row["size_bytes"],
        digest=row["digest"],
        archive=bool(row["whole_archive"]),
    )


_BEGIN = """
INSERT INTO file_transfers
  (id, location_id, asset_id, from_root_id, from_rel_path, to_root_id, to_rel_path, to_folder_id,
   staging, step, size_bytes, digest, whole_archive, started_at, updated_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?)
"""
_VERIFIED = (
    "UPDATE file_transfers SET step = ?, size_bytes = ?, digest = ?, updated_at = ? WHERE id = ?"
)
_ADVANCE = "UPDATE file_transfers SET step = ?, updated_at = ? WHERE id = ?"
_FINISH = "DELETE FROM file_transfers WHERE id = ?"
_OPEN = "SELECT * FROM file_transfers ORDER BY started_at, id"
_MOVING_AT = """
SELECT 1 FROM file_transfers
 WHERE (to_root_id = ? AND to_rel_path = ?) OR (from_root_id = ? AND from_rel_path = ?)
 LIMIT 1
"""


class TransferStore:
    def __init__(self, database: Database) -> None:
        self._db = database

    async def begin(self, transfer: Transfer, *, now: int) -> None:
        await self._db.execute(
            _BEGIN,
            (
                transfer.id,
                transfer.location_id,
                transfer.asset_id,
                transfer.from_root_id,
                transfer.from_rel_path,
                transfer.to_root_id,
                transfer.to_rel_path,
                transfer.to_folder_id,
                transfer.staging,
                Step.INTENT.value,
                int(transfer.archive),
                now,
                now,
            ),
        )

    async def verified(self, transfer_id: str, *, size: int, digest: str, now: int) -> None:
        await self._db.execute(_VERIFIED, (Step.VERIFIED.value, size, digest, now, transfer_id))

    async def placed(self, transfer_id: str, *, now: int) -> None:
        await self._db.execute(_ADVANCE, (Step.PLACED.value, now, transfer_id))

    @staticmethod
    def repointed(transfer_id: str, *, now: int) -> tuple[str, tuple[Any, ...]]:
        return _ADVANCE, (Step.REPOINTED.value, now, transfer_id)

    async def finish(self, transfer_id: str) -> None:
        await self._db.execute(_FINISH, (transfer_id,))

    async def open(self) -> list[Transfer]:
        rows = await self._db.fetch_all(_OPEN)
        known = [_transfer(row) for row in rows if str(row["step"]) in Step]
        if len(known) < len(rows):
            log.warning("transfers.steps_unknown", moves=len(rows) - len(known))
        return known


class FolderStep(StrEnum):
    INTENT = "intent"
    REGISTERED = "registered"


@dataclass(frozen=True, slots=True)
class FolderChange:
    id: str
    folder_id: str
    from_root_id: str
    from_rel_path: str
    to_root_id: str
    to_abs_path: str
    step: FolderStep
    made_target: bool = False
    requested_by: str | None = None


def _folder_change(row: Row) -> FolderChange:
    return FolderChange(
        id=str(row["id"]),
        folder_id=str(row["folder_id"]),
        from_root_id=str(row["from_root_id"]),
        from_rel_path=str(row["from_rel_path"]),
        to_root_id=str(row["to_root_id"]),
        to_abs_path=str(row["to_abs_path"]),
        step=FolderStep(str(row["step"])),
        made_target=bool(row["made_target"]),
        requested_by=None if row["requested_by"] is None else str(row["requested_by"]),
    )


_FOLDER_BEGIN = """
INSERT INTO folder_transfers
  (id, folder_id, from_root_id, from_rel_path, to_root_id, to_abs_path, step, made_target,
   requested_by, started_at, updated_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""
_FOLDER_STEP = "UPDATE folder_transfers SET step = ?, updated_at = ? WHERE id = ?"
_FOLDER_MADE = "UPDATE folder_transfers SET made_target = 1, updated_at = ? WHERE id = ?"
_FOLDER_FINISH = "DELETE FROM folder_transfers WHERE id = ?"
_FOLDER_OPEN = "SELECT * FROM folder_transfers ORDER BY started_at, id"
_FOLDER_ONE = "SELECT * FROM folder_transfers WHERE id = ?"
_FOLDER_MOVING = """
SELECT 1 FROM folder_transfers
 WHERE to_root_id = ?
    OR (from_root_id = ? AND (? = from_rel_path OR substr(?, 1, length(from_rel_path) + 1)
                                                   = from_rel_path || '/'))
 LIMIT 1
"""
_FOLDER_MOVING_ROOT = (
    "SELECT 1 FROM folder_transfers WHERE to_root_id = ? OR from_root_id = ? LIMIT 1"
)


class FolderChanges:
    def __init__(self, database: Database) -> None:
        self._db = database

    async def begin(self, change: FolderChange, *, now: int) -> None:
        await self._db.execute(
            _FOLDER_BEGIN,
            (
                change.id,
                change.folder_id,
                change.from_root_id,
                change.from_rel_path,
                change.to_root_id,
                change.to_abs_path,
                FolderStep.INTENT.value,
                int(change.made_target),
                change.requested_by,
                now,
                now,
            ),
        )

    async def made_target(self, change_id: str, *, now: int) -> None:
        await self._db.execute(_FOLDER_MADE, (now, change_id))

    @staticmethod
    def registered(change_id: str, *, now: int) -> tuple[str, tuple[Any, ...]]:
        return _FOLDER_STEP, (FolderStep.REGISTERED.value, now, change_id)

    async def finish(self, change_id: str) -> None:
        await self._db.execute(_FOLDER_FINISH, (change_id,))

    async def open(self) -> list[FolderChange]:
        return [_folder_change(row) for row in await self._db.fetch_all(_FOLDER_OPEN)]

    async def get(self, change_id: str) -> FolderChange | None:
        row = await self._db.fetch_one(_FOLDER_ONE, (change_id,))
        return None if row is None else _folder_change(row)


async def folder_moving(database: Database, root_id: str) -> bool:
    return await database.fetch_one(_FOLDER_MOVING_ROOT, (root_id, root_id)) is not None


async def folder_moving_at(database: Database, root_id: str, rel_dir: str) -> bool:
    row = await database.fetch_one(_FOLDER_MOVING, (root_id, root_id, rel_dir, rel_dir))
    return row is not None


async def moving_at(database: Database, root_id: str, rel_path: str) -> bool:
    row = await database.fetch_one(_MOVING_AT, (root_id, rel_path, root_id, rel_path))
    return row is not None
