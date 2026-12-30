# SPDX-License-Identifier: AGPL-3.0-or-later
"""What App History keeps of a person's rename or move: its line, and what its Undo needs."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Literal

from sift.kernel.content import Location
from sift.kernel.db import Connection
from sift.kernel.ledger import Actor, Object, Reversal, record_event
from sift.kernel.vocabulary import MOVE_QUEUE, RENAME_QUEUE, Subject

#: What a recorded move was: the same operation to a filesystem, two different things to a person.
MoveKind = Literal["rename", "move"]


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
    by: str,
) -> str:
    """A person's rename or move of one file, as its line on App History; the line's id."""
    if kind == "rename":
        title, payload = rename_receipt([move_id], {after.asset_id: before.filename})
        return await record_event(
            connection,
            actor=Actor.user(by),
            verb="renamed",
            subject=[Subject(kind="asset", id=after.asset_id, name=after.filename)],
            payload=payload,
            receipt=Reversal(RENAME_QUEUE, title, "Undo puts the old name back."),
        )
    # One receipt a file: History folds a selection's into one line, and each keeps its own Undo.
    return await record_event(
        connection,
        actor=Actor.user(by),
        verb="moved",
        subject=[Subject(kind="asset", id=after.asset_id)],
        object=None if after.folder_id is None else Object(kind="folder", id=after.folder_id),
        payload=json.dumps({"moves": [move_id]}),
        receipt=Reversal(
            MOVE_QUEUE, f"Moved {after.filename}", "Undo moves the file back to the old folder."
        ),
    )
