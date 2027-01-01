# SPDX-License-Identifier: AGPL-3.0-or-later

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


_PAGES_KEPT = (
    "SELECT row FROM undo_rows WHERE receipt_id = ?"
    " AND substr(row, 1, 10) = '{\"faces\": ' ORDER BY seq"
)

SHOWN_AT_MOST = 24


class Refused(NamedTuple):
    track_id: str
    asset_id: str
    confidence: float | None
    attribution: Attribution | None
    named_at: int | None
    named_by: NamedBy | None


def said_no(faces: int, name: str) -> str:
    return f"You said {counted_faces(faces)} {'is' if faces == 1 else 'are'} not {name}"


def refusal_detail(name: str, faces: int, *, named: bool) -> str:
    one = faces == 1
    stood = f"named {name}" if named else "waiting under Needs your input"
    return (
        f"The {'face was' if one else 'faces were'} {stood}. Undo puts "
        f"{name} back on {the_faces(faces)} and lets Sift suggest {name} again. "
        "No files are changed or deleted."
    )


def refusal_payload(person_id: str, refusing: Sequence[Refused]) -> dict[str, Any]:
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
    return isinstance(recorded.get(RECEIPT_FACES), dict)


async def with_its_faces(
    database: Database, receipt_id: str, recorded: dict[str, Any]
) -> dict[str, Any]:
    if not _kept_beside(recorded):
        return recorded
    pages = await database.fetch_all(_PAGES_KEPT, (receipt_id,))
    faces = [_face_kept(face) for page in pages for face in json.loads(page["row"])[FACES_KEPT]]
    return {**recorded, **refusal_payload(str(recorded["person_id"]), faces)}


def run_refused_said(recorded: Recorded) -> Worded | None:
    held = recorded.held()
    if not _kept_beside(held):
        return None
    faces = int(held["refused"])
    person = Named(kind="person", id=str(held["person_id"]), recorded=recorded.object_name)
    said = f" said {counted_faces(faces)} {'is' if faces == 1 else 'are'} not "
    return Worded(said=(DOER, said, person), more=(recorded.detail,) if recorded.detail else ())


class RefusalReceipt:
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
            self.faces, self._shown, self._kept = len(page), ids[:SHOWN_AT_MOST], 0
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
