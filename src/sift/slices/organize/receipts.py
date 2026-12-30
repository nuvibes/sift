# SPDX-License-Identifier: AGPL-3.0-or-later
"""What App History keeps of a person's rename or move: its line, and what its Undo needs."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Literal

from sift.kernel.content import Location
from sift.kernel.db import Connection, Row
from sift.kernel.ledger import Actor, Object, Reversal, record_event
from sift.kernel.vocabulary import MOVE_QUEUE, RENAME_QUEUE, VIA_FOLDER, VIA_MOVE_RULE, Subject
from sift.slices.organize.made_folders import MADE

#: What a recorded move was: the same operation to a filesystem, two different things to a person.
MoveKind = Literal["rename", "move"]

# A line goes back with the last of its moves. The line of the folders a rule emptied names no file,
# so it is found as that task's own since the move.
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
    """A rename's stored title and payload, for one file or a batch; `was` is each old name."""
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
    """A rename or move of one file, as its line on App History: a person's, or a rule's move,
    whose `by` is None and which names the folders above the file that Sift created. The line's
    id, or none."""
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
            receipt=Reversal(RENAME_QUEUE, title, "Undo puts the old name back."),
        )
    held = {"moves": [move_id]}
    if made:
        held[MADE] = list(made)
    # One receipt a file: History folds a selection's into one line, and each keeps its own Undo.
    return await record_event(
        connection,
        actor=Actor.sift(VIA_MOVE_RULE) if by is None else Actor.user(by),
        verb="moved",
        subject=[Subject(kind="asset", id=after.asset_id)],
        object=None if after.folder_id is None else Object(kind="folder", id=after.folder_id),
        payload=json.dumps(held),
        receipt=Reversal(
            MOVE_QUEUE, f"Moved {after.filename}", "Undo moves the file back to the old folder."
        ),
    )


async def take_back(connection: Connection, move: Row, now: int) -> None:
    """Close the lines of a move just undone, where no move of theirs still stands."""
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
