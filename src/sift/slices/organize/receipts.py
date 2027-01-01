# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Literal

from sift.kernel.content import Location
from sift.kernel.db import Connection, Row
from sift.kernel.ledger import Actor, Object, Reversal, record_event
from sift.kernel.vocabulary import MOVE_QUEUE, RENAME_QUEUE, VIA_FOLDER, VIA_MOVE_RULE, Subject
from sift.slices.organize.made_folders import MADE

MoveKind = Literal["rename", "move"]

_TAKE_BACK = """
UPDATE workbench_decisions SET reversed_at = :now
 WHERE id IN (SELECT decision_id FROM workbench_decision_subjects
               WHERE kind = 'asset' AND subject_id = :asset
              UNION ALL
              SELECT id FROM workbench_decisions
               WHERE actor_id = :emptied AND queue = :moves AND decided_at >= :moved_at)
   AND queue IN (:renames, :moves) AND reversed_at IS NULL
   AND EXISTS (SELECT 1 FROM json_each(payload, '$.moves') WHERE value = :move)
   AND NOT EXISTS (SELECT 1 FROM json_each(payload, '$.moves') made
                     JOIN file_moves f ON f.id = made.value
                    WHERE f.undone_at IS NULL)
"""


def rename_receipt(
    moves: Sequence[str], was: Mapping[str, str], template: str = ""
) -> tuple[str, str]:
    files = "file" if len(moves) == 1 else "files"
    payload = {"moves": list(moves), "template": template, "was": dict(was)}
    return f"Renamed {len(moves):,} {files}", json.dumps(payload)


async def record_act(
    connection: Connection,
    move_id: str,
    before: Location,
    after: Location,
    *,
    kind: MoveKind,
    by: str | None,
    made: Sequence[str] = (),
) -> str:
    if kind == "rename":
        if by is None:
            return ""
        title, payload = rename_receipt([move_id], {after.asset_id: before.filename})
        return await record_event(
            connection,
            actor=Actor.user(by),
            verb="renamed",
            subject=[Subject(kind="asset", id=after.asset_id, name=after.filename)],
            payload=payload,
            receipt=Reversal(RENAME_QUEUE, title, "Undo changes the filename back."),
        )
    held = {"moves": [move_id]}
    if made:
        held[MADE] = list(made)
    return await record_event(
        connection,
        actor=Actor.sift(VIA_MOVE_RULE) if by is None else Actor.user(by),
        verb="moved",
        subject=[Subject(kind="asset", id=after.asset_id)],
        object=None if after.folder_id is None else Object(kind="folder", id=after.folder_id),
        payload=json.dumps(held),
        receipt=Reversal(MOVE_QUEUE, f"Moved {after.filename}", "Undo moves the file back."),
    )


async def take_back(connection: Connection, move: Row, now: int) -> None:
    await connection.execute(
        _TAKE_BACK,
        {
            "now": now,
            "asset": move["asset_id"],
            "move": move["id"],
            "emptied": VIA_FOLDER,
            "moved_at": move["moved_at"],
            "renames": RENAME_QUEUE,
            "moves": MOVE_QUEUE,
        },
    )
