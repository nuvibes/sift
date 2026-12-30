# SPDX-License-Identifier: AGPL-3.0-or-later
"""The receipt of a No over a run of one person's faces, written as the run goes: in the write of
its first page and extended in each after, so a run cut half way leaves a line that undoes what
it did."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple

from sift.kernel.access.catalog import keep_for_undo_on
from sift.kernel.access.history_receipts import FACES_KEPT
from sift.kernel.access.sentences import counted_faces, the_faces
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.db import Connection, Database
from sift.kernel.ledger import extend_receipt
from sift.kernel.vocabulary import FACE_SAID_NO, RECEIPT_FACES, Subject
from sift.kernel.workbench import DOER, Named, Recorded, Recorder, Worded
from sift.slices.faces.models import Attribution, NamedBy
from sift.slices.faces.receipts import IDENTIFIED_QUEUE, REFUSED_FACES
from sift.slices.faces.service_base import _face_answered
from sift.slices.faces.store import NAMES_THE_FILE
from sift.slices.faces.store_records import named_by_of

_STARTERS_IN_USE = (
    "SELECT id FROM face_references WHERE person_id = ? AND origin = 'seed' AND retired_at IS NULL"
)


#: The pages of faces kept beside one receipt; the pictures kept there are long, and not read here.
_PAGES_KEPT = (
    "SELECT row FROM undo_rows WHERE receipt_id = ?"
    " AND substr(row, 1, 10) = '{\"faces\": ' ORDER BY seq"
)

#: How many of a run's faces its receipt names itself, for the pictures its line draws.
SHOWN_AT_MOST = 24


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
    """What a No's Undo reads of each face, and what the receipt of a No on one face holds."""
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


def kept_faces(faces: Sequence[Refused]) -> dict[str, object]:
    """A page's faces as the one row kept beside the receipt."""
    return {FACES_KEPT: [face._asdict() for face in faces]}


def _face_kept(held: Mapping[str, Any]) -> Refused:
    state = held["attribution"]
    return Refused(
        track_id=str(held["track_id"]),
        asset_id=str(held["asset_id"]),
        confidence=held["confidence"],
        attribution=None if state is None else Attribution(state),
        named_at=held["named_at"],
        named_by=named_by_of(held["named_by"]),
    )


def _kept_beside(recorded: Mapping[str, Any]) -> bool:
    """Whether a receipt's faces are in rows beside it, as a run's are, and not in its payload."""
    return isinstance(recorded.get(RECEIPT_FACES), dict)


async def with_its_faces(
    database: Database, receipt_id: str, recorded: dict[str, Any]
) -> dict[str, Any]:
    """A receipt's payload with the faces kept beside it, in the one shape an Undo reads."""
    if not _kept_beside(recorded):
        return recorded
    pages = await database.fetch_all(_PAGES_KEPT, (receipt_id,))
    faces = [_face_kept(face) for page in pages for face in json.loads(page["row"])[FACES_KEPT]]
    return {**recorded, **refusal_payload(str(recorded["person_id"]), faces)}


def run_refused_said(recorded: Recorded) -> Worded | None:
    """The line of a No whose faces are kept beside its receipt; None for any other receipt."""
    held = recorded.held()
    if not _kept_beside(held):
        return None
    faces = int(held["refused"])
    person = Named(kind="person", id=str(held["person_id"]), recorded=recorded.object_name)
    said = f" said {counted_faces(faces)} {'is' if faces == 1 else 'are'} not "
    return Worded(said=(DOER, said, person), more=(recorded.detail,) if recorded.detail else ())


class RefusalReceipt:
    """One run's receipt, which stays small: each page's faces are a row beside it. `faces` is how
    many it holds so far."""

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
        self.faces = 0
        self._shown: list[str] = []
        self._kept = 0
        self.id = ""

    async def _payload(self, connection: Connection, faces: int, shown: Sequence[str]) -> str:
        held: dict[str, Any] = {
            "act": REFUSED_FACES,
            "person_id": self._person_id,
            RECEIPT_FACES: {"person_id": self._person_id, "how": FACE_SAID_NO},
            "refused": faces,
            "shown": list(shown),
        }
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
        reached = self.faces + len(page)
        ids = [face.track_id for face in page]
        shown = [*self._shown, *ids][:SHOWN_AT_MOST]
        if self.id and await extend_receipt(
            connection,
            self.id,
            title=said_no(reached, self._name),
            payload=await self._payload(connection, reached, shown),
            subjects=subjects,
        ):
            self.faces, self._shown = reached, shown
        else:
            # The first page, or the receipt was taken back meanwhile: a new one from here.
            self.faces, self._shown, self._kept = len(page), ids[:SHOWN_AT_MOST], 0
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
                payload=await self._payload(connection, self.faces, self._shown),
                subjects=[Subject(kind="person", id=self._person_id), *subjects],
            )
        kept = [kept_faces(page), *went]
        await keep_for_undo_on(connection, self.id, kept, after=self._kept)
        self._kept += len(kept)
