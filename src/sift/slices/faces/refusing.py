# SPDX-License-Identifier: AGPL-3.0-or-later
"""The receipt of a No over a run of one person's faces, written as the run goes: in the write of
its first page and extended in each after, so a run cut half way leaves a line that undoes what
it did."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any, NamedTuple

from sift.kernel.access.catalog import keep_for_undo_on
from sift.kernel.access.sentences import counted_faces, the_faces
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.db import Connection
from sift.kernel.ledger import extend_receipt
from sift.kernel.vocabulary import FACE_SAID_NO, RECEIPT_FACES, Subject
from sift.kernel.workbench import Recorder
from sift.slices.faces.models import Attribution, NamedBy
from sift.slices.faces.receipts import IDENTIFIED_QUEUE, REFUSED_FACES
from sift.slices.faces.service_base import _face_answered
from sift.slices.faces.store import NAMES_THE_FILE

_STARTERS_IN_USE = (
    "SELECT id FROM face_references WHERE person_id = ? AND origin = 'seed' AND retired_at IS NULL"
)


class Refused(NamedTuple):
    """One refused face as it stood before, which is what its receipt keeps."""

    track_id: str
    asset_id: str
    confidence: float | None
    attribution: Attribution | None
    named_at: int | None
    named_by: NamedBy | None


def said_no(faces: int, name: str) -> str:
    """The title of a No about faces, which `worded.identified_said` reads back."""
    return f"You said {counted_faces(faces)} {'is' if faces == 1 else 'are'} not {name}"


def refusal_detail(name: str, faces: int, *, named: bool) -> str:
    """What a No over `faces` faces says it did, and what its Undo does."""
    one = faces == 1
    stood = f"named {name}" if named else "waiting under Needs your input"
    return (
        f"The {'face was' if one else 'faces were'} {stood}. Undo puts "
        f"{name} back on {the_faces(faces)} and lets Sift suggest {name} again. "
        "No file is touched and nothing is deleted."
    )


def refusal_payload(person_id: str, refusing: Sequence[Refused]) -> dict[str, Any]:
    """What a No's receipt keeps of each face, for its Undo to put back."""
    return {
        "act": REFUSED_FACES,
        RECEIPT_FACES: [
            _face_answered(person_id, face.asset_id, FACE_SAID_NO) for face in refusing
        ],
        "track_ids": [face.track_id for face in refusing],
        "confidence": {face.track_id: face.confidence for face in refusing},
        "attribution": {
            face.track_id: None if face.attribution is None else face.attribution.value
            for face in refusing
        },
        "named_at": {face.track_id: face.named_at for face in refusing},
        "named_by": {
            face.track_id: face.named_by.value for face in refusing if face.named_by is not None
        },
    }


class RefusalReceipt:
    """One run's receipt. `faces` is what it holds so far."""

    def __init__(
        self,
        recorder: Recorder | None,
        user_id: str,
        person_id: str,
        name: str,
        *,
        asked: int,
        starters: Sequence[str],
    ) -> None:
        self._recorder = recorder
        self._user_id = user_id
        self._person_id = person_id
        self._name = name
        self._asked = asked
        #: The starters in use before the run, so the receipt names the ones it retired.
        self._starters = list(starters)
        self.faces: list[Refused] = []
        self._kept = 0
        self.id = ""

    async def _payload(self, connection: Connection, faces: Sequence[Refused]) -> str:
        held = {**refusal_payload(self._person_id, faces), "person_id": self._person_id}
        if self._starters:
            rows = await connection.execute_fetchall(_STARTERS_IN_USE, (self._person_id,))
            still = {str(row["id"]) for row in rows}
            retired = [one for one in self._starters if one not in still]
            if retired:
                held["starters"] = retired
        return json.dumps(held)

    async def on_page(
        self, connection: Connection, page: Sequence[Refused], went: Sequence[dict[str, object]]
    ) -> None:
        """Inside the page's write: the receipt as it reads now, and what this page took kept."""
        if self._recorder is None or not page:
            return
        subjects = [
            Subject(kind="asset", id=one) for one in dict.fromkeys(face.asset_id for face in page)
        ]
        reached = [*self.faces, *page]
        if self.id and await extend_receipt(
            connection,
            self.id,
            title=said_no(len(reached), self._name),
            payload=await self._payload(connection, reached),
            subjects=subjects,
        ):
            self.faces = reached
        else:
            # The first page, or the receipt was taken back meanwhile: a new one from here.
            self.faces, self._kept = list(page), 0
            # Rung on the receipt's own commit, so a re-read tab finds it.
            announce(EVERY_ADMIN, About.LIBRARY)
            self.id = await self._recorder.record_on(
                connection,
                queue=IDENTIFIED_QUEUE,
                user_id=self._user_id,
                title=said_no(len(page), self._name),
                detail=refusal_detail(
                    self._name, self._asked, named=page[0].attribution in NAMES_THE_FILE
                ),
                payload=await self._payload(connection, page),
                subjects=[Subject(kind="person", id=self._person_id), *subjects],
            )
        await keep_for_undo_on(connection, self.id, went, after=self._kept)
        self._kept += len(went)
