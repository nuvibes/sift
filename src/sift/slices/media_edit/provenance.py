# SPDX-License-Identifier: AGPL-3.0-or-later
"""Writing down that one file was made from another. History reads it back."""

from __future__ import annotations

import json

from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.vocabulary import VIA_PRODUCED, Subject

_USER_STILL_THERE = "SELECT 1 FROM users WHERE id = ?"

_INSERT_PRODUCED = """
INSERT INTO produced_files
  (id, asset_id, source_asset_id, operation, preset, target_bytes, produced_by, produced_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(asset_id) DO UPDATE SET
  source_asset_id = excluded.source_asset_id,
  operation = excluded.operation,
  preset = excluded.preset,
  target_bytes = excluded.target_bytes,
  produced_by = excluded.produced_by,
  produced_at = excluded.produced_at
"""


async def record(
    database: Database,
    *,
    asset_id: str,
    source_asset_id: str,
    operation: str,
    preset: str | None,
    target_bytes: int | None,
    actor_id: str | None,
    now: int,
    size_bytes: int | None = None,
) -> None:
    """Record that this file was made from that one, with the verb pressed, and the ledger's
    `produced` event
    in the same transaction, which outlives the row's cascades."""
    async with database.write() as connection:
        await connection.execute(
            _INSERT_PRODUCED,
            (new_id(), asset_id, source_asset_id, operation, preset, target_bytes, actor_id, now),
        )
        # Looked up in this transaction: the asker may have been removed during the encode.
        asker = (
            actor_id
            if actor_id and await connection.execute_fetchall(_USER_STILL_THERE, (actor_id,))
            else None
        )
        await record_event(
            connection,
            actor=Actor.user(asker) if asker else Actor.sift(VIA_PRODUCED),
            verb="produced",
            subject=Subject(kind="asset", id=asset_id),
            object=Object(kind="asset", id=source_asset_id),
            payload=json.dumps(
                {"operation": operation, "target_bytes": target_bytes, "size_bytes": size_bytes}
                if target_bytes and size_bytes and size_bytes > target_bytes
                else {"operation": operation}
            ),
        )
