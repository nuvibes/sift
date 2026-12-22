# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a request asked for, written on History and said on an admin's message.

Each press on a request (asking, withdrawing, declining, putting back) is written with the guest
who asked as its object: the files as one press, the things eight to an act. They share a key, so
History says them on one line: one thing by its kind and name, several counted.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from sift.kernel.access.sentences_ledger import A_THING
from sift.kernel.access.sentences_pieces import Line, listed, said, thing
from sift.kernel.access.sentences_things import KIND_BEFORE, counted
from sift.kernel.db import Connection
from sift.kernel.ledger import MOST_SUBJECTS, Actor, Object, record_event, record_press
from sift.kernel.vocabulary import Subject, SubjectKind
from sift.slices.swap.request_things import Key


@dataclass(frozen=True, slots=True)
class Asked:
    """What a request holds that is in the library now: its files, and its things by kind, id
    and name."""

    files: Sequence[str]
    things: Sequence[tuple[str, str, str]]


async def recorded(
    connection: Connection, actor_id: str, verb: str, request_id: str, guest_id: str, what: Asked
) -> None:
    """One press on a request, on History: who pressed, what was asked for and the guest who
    asked, or that guest alone once nothing asked for is left."""
    actor, payload = Actor.user(actor_id), json.dumps({"request": request_id})
    guest = Object(kind="login", id=guest_id)
    if what.files:
        await record_press(
            connection, actor=actor, verb=verb, files=what.files, object=guest, payload=payload
        )
    named = [
        Subject(kind=cast("SubjectKind", kind), id=one, name=name)
        for kind, one, name in what.things
    ]
    # A request holds at most a swap's picks, so this is at most 125 acts.
    for start in range(0, len(named), MOST_SUBJECTS):
        await record_event(
            connection,
            actor=actor,
            verb=verb,
            subject=named[start : start + MOST_SUBJECTS],
            object=guest,
            payload=payload,
        )
    if not what.files and not named:
        asker = Subject(kind="login", id=guest_id)
        await record_event(connection, actor=actor, verb=verb, subject=asker, payload=payload)


def asked_line(seen: Sequence[Key], names: Mapping[Key, str | None]) -> Line:
    """What a request asks for, as its reader may see it: of each kind, the one file or thing by
    its kind and name, or how many there are."""
    kinds: dict[str, list[str]] = {}
    for kind, one in seen:
        kinds.setdefault(kind, []).append(one)
    parts: list[Line] = []
    for kind, ids in kinds.items():
        name = names.get((kind, ids[0]))
        if len(ids) > 1:
            parts.append(said(counted(kind, len(ids))))
        elif name:
            parts.append(said(KIND_BEFORE[kind], thing(kind, ids[0], name)))
        else:
            parts.append(said(A_THING[kind]))
    return listed(parts, most=None)
