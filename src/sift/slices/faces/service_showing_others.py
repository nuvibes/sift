# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files filed for somebody while their faces say otherwise, and the two answers over a run of
them: the name taken off, or kept by the person's word. Nothing is decided without a press."""

from __future__ import annotations

import json
import time
from collections.abc import Sequence

from sift.kernel.access import Viewer
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.db import Connection
from sift.kernel.ledger import extend_receipt
from sift.kernel.vocabulary import DISAGREEMENTS_QUEUE, Subject
from sift.kernel.workbench import Recorder
from sift.slices.faces.service_decisions import RunAnswered
from sift.slices.faces.service_disagreements import DisagreementsMixin
from sift.slices.faces.store import FiledOff
from sift.slices.faces.store_showing_others import ShowingOthers

#: On a receipt whose rows stayed on their files as a person's word (`keep_showing_others`).
KEPT_BY_WORD = "kept-by-word"


def _files(count: int) -> str:
    return "1 file" if count == 1 else f"{count:,} files"


class _Answered:
    """One answer's receipt, written in the write of its first page and extended in each after,
    so a stop between two pages leaves every file it reached on a receipt with its way back."""

    def __init__(
        self, recorder: Recorder | None, viewer: Viewer, person_id: str, name: str, *, kept: bool
    ) -> None:
        self._recorder = recorder
        self._user_id = viewer.id
        self._person_id = person_id
        self._name = name
        self._kept = kept
        self.at = int(time.time())
        self.id = ""

    def _payload(self, rows: Sequence[FiledOff]) -> str:
        held: dict[str, object] = {
            "person_id": self._person_id,
            "at": self.at,
            "files": [[row.asset_id, row.source, row.decided_at, row.box_id] for row in rows],
        }
        if self._kept:
            held["act"] = KEPT_BY_WORD
        return json.dumps(held)

    def _said(self, reached: int) -> tuple[str, str]:
        name = self._name
        files = "the file" if reached == 1 else "the files"
        end = "No file is touched and nothing is deleted."
        if self._kept:
            return (
                f"You kept {name} on {_files(reached)}",
                f"Sift had added {name} to {files}, and the faces there are named as other "
                f"people. {name} now stays by your answer. Undo makes the name Sift's again. {end}",
            )
        return (
            f"You removed {name} from {_files(reached)}",
            f"The faces in {files} are named as other people. Undo puts {name} on {files} "
            f"again. {end}",
        )

    async def on_page(
        self, connection: Connection, reached: Sequence[FiledOff], page: Sequence[FiledOff]
    ) -> None:
        if self._recorder is None or not page:
            return
        title, detail = self._said(len(reached))
        payload = self._payload(reached)
        subjects = [Subject(kind="asset", id=row.asset_id) for row in page]
        if self.id and await extend_receipt(
            connection, self.id, title=title, payload=payload, subjects=subjects
        ):
            return
        # Rung on the receipt's own commit, so a re-read tab finds it.
        announce(EVERY_ADMIN, About.LIBRARY)
        self.id = await self._recorder.record_on(
            connection,
            queue=DISAGREEMENTS_QUEUE,
            user_id=self._user_id,
            title=title,
            detail=detail,
            payload=payload,
            subjects=[Subject(kind="person", id=self._person_id), *subjects],
        )


class ShowingOthersMixin(DisagreementsMixin):
    """What a list of such files reads, and its Yes and its No over the files a press names."""

    async def showing_others(self, viewer: Viewer) -> list[ShowingOthers]:
        """Every such file this viewer may be told about, by person and file."""
        if not await self.enabled():
            return []
        rows = await self._store.showing_others(viewer.id)
        named = await self._repository.visible_people(
            viewer, sorted({row.person_id for row in rows})
        )
        return [row for row in rows if row.person_id in named]

    async def _asked(self, viewer: Viewer, person_id: str, asset_ids: Sequence[str]) -> list[str]:
        """The files of a press still asked about: narrowed against the rows, never trusted, and
        none where a face has no name yet."""
        if not await self.enabled() or not await self.may_see_person(viewer, person_id):
            return []
        wanted = set(asset_ids)
        rows = await self._store.showing_others(viewer.id, person_id=person_id)
        return [row.asset_id for row in rows if not row.waits and row.asset_id in wanted]

    async def take_off_showing_others(
        self, viewer: Viewer, person_id: str, asset_ids: Sequence[str]
    ) -> RunAnswered:
        """Yes: the person comes off these files and stays off, with one receipt."""
        asked = await self._asked(viewer, person_id, asset_ids)
        if not asked:
            return RunAnswered(changed=0)
        name = await self._store.person_name(person_id) or ""
        receipt = _Answered(self._recorder, viewer, person_id, name, kept=False)
        taken: list[FiledOff] = []
        try:
            await self._store.take_filed_off(
                person_id, asked, taken, receipt=receipt.on_page, now=receipt.at
            )
        finally:
            if taken:
                await self._reindexer.touched_many([row.asset_id for row in taken])
        return RunAnswered(changed=len(taken), decision_id=receipt.id)

    async def keep_showing_others(
        self, viewer: Viewer, person_id: str, asset_ids: Sequence[str]
    ) -> RunAnswered:
        """No: the person stays on these files by the viewer's word, with one receipt."""
        asked = await self._asked(viewer, person_id, asset_ids)
        if not asked:
            return RunAnswered(changed=0)
        name = await self._store.person_name(person_id) or ""
        receipt = _Answered(self._recorder, viewer, person_id, name, kept=True)
        kept = await self._store.keep_filed_by_word(
            person_id, asked, receipt=receipt.on_page, now=receipt.at
        )
        return RunAnswered(changed=len(kept), decision_id=receipt.id)

    async def give_filed_back(self, person_id: str, rows: Sequence[FiledOff]) -> int:
        """Undo a No: each name a pass's again. How many files it reached."""
        return len(await self._store.give_filed_back(person_id, rows))
