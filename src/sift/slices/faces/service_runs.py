# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence

from sift.kernel.access import Viewer
from sift.kernel.access.sentences import counted_faces, the_faces
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.db import Connection
from sift.kernel.db_writer import (
    PRESS_FIRST_PAGE,
    PRESS_HOLD_TARGET_MS,
    PagePacer,
    timed_writes,
)
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import FACE_SAID_NO, FACE_SAID_YES, RECEIPT_FACES, Subject
from sift.slices.faces.models import Attribution, NamedBy
from sift.slices.faces.receipts import (
    AGREED_WITH_MATCHES,
    AGREED_WITH_PROPOSALS,
    IDENTIFIED_QUEUE,
    REFUSED_GROUPS,
)
from sift.slices.faces.refusing import (
    RefusalReceipt,
    refusal_detail,
    refusal_payload,
)
from sift.slices.faces.refusing import Refused as _Refused
from sift.slices.faces.refusing import said_no as _said_no
from sift.slices.faces.service_base import _face_answered
from sift.slices.faces.service_decisions import (
    ONE_FACE,
    DecisionsMixin,
    RunAnswered,
    Taken,
    Taught,
)
from sift.slices.faces.service_identified import IdentifiedMixin
from sift.slices.faces.store import NAMES_THE_FILE, PersonFace, Stamp
from sift.slices.faces.store_refusals import GoingBack

log = get_logger(__name__)

_WORDS = {one.value: one for one in Attribution}

Progress = Callable[[float], Awaitable[None]]

_REFUSED_PER_WRITE = 500


def _narrowed(theirs: list[PersonFace], only: Collection[str] | None) -> list[PersonFace]:
    if only is None:
        return theirs
    named = set(only)
    return [face for face in theirs if face.track_id in named]


class RunsMixin(DecisionsMixin, IdentifiedMixin):
    async def confirm_look_alikes(
        self, viewer: Viewer, person_id: str, *, only: Collection[str] | None = None
    ) -> RunAnswered:
        await self._require_enabled()
        theirs = await self._standing_to_agree(viewer, person_id, only)
        actionable = await self.touchable_faces(viewer, [face.track_id for face in theirs])
        if not actionable.allowed:
            return RunAnswered(changed=0)
        named = list(actionable.allowed)
        agreeing = [face for face in theirs if face.track_id in actionable.allowed]
        sure = {face.track_id: face.confidence for face in agreeing}
        piles = {
            track.pile_id
            for track in (await self._store.tracks(named)).values()
            if track.pile_id is not None
        }
        before = await self._store.reference_count(person_id)
        taught = Taught()
        agreed = await self.accept_suggestions(named, taught=taught)
        if not agreed:
            return RunAnswered(changed=0)
        offered = await self._offer_their_groups(piles, person_id)
        receipt = await self._record_agreement(
            viewer,
            person_id,
            sure,
            assets=[face.asset_id for face in agreeing],
            pictures=await self._store.reference_count(person_id) - before,
            act=AGREED_WITH_PROPOSALS,
            offered=offered,
            taught=taught,
        )
        log.info(
            "faces.look_alikes_agreed", person_id=person_id, named=agreed, offered=len(offered)
        )
        return RunAnswered(changed=agreed, offered=len(offered), decision_id=receipt)

    async def look_alikes_to_agree(
        self, viewer: Viewer, person_id: str, *, only: Collection[str] | None = None
    ) -> list[str]:
        await self._require_enabled()
        theirs = await self._standing_to_agree(viewer, person_id, only)
        touchable = await self.touchable_faces(viewer, [face.track_id for face in theirs])
        return list(touchable.allowed)

    async def _standing_to_agree(
        self, viewer: Viewer, person_id: str, only: Collection[str] | None
    ) -> list[PersonFace]:
        if not await self.may_see_person(viewer, person_id):
            return []
        return _narrowed(
            await self._faces_for(viewer, person_id, attributions=(Attribution.SUGGESTED,)),
            only,
        )

    async def refuse_face(self, viewer: Viewer, track_id: str, person_id: str) -> RunAnswered:
        await self._require_enabled()
        track = await self._store.track(track_id)
        if track is None:
            return RunAnswered(changed=0)
        hers = track.person_id == person_id
        already = person_id in (await self._store.rejections_of([track_id])).get(track_id, ())
        taken = Taken()
        await self.reject(track_id, person_id, taken=taken)
        if already and not hers:
            return RunAnswered(changed=0)
        face = _Refused(
            track.id,
            track.asset_id,
            track.confidence,
            track.attribution,
            track.attributed_at,
            track.named_by,
        )
        if hers:
            receipt = await self._record_refusal(viewer, person_id, [face], taken)
        else:
            receipt = await self._record_unnamed_refusal(viewer, person_id, face, taken)
        log.info("faces.face_refused", person_id=person_id, named=hers)
        return RunAnswered(changed=1, decision_id=receipt)

    async def _record_unnamed_refusal(
        self, viewer: Viewer, person_id: str, face: _Refused, taken: Taken
    ) -> str:
        name = await self.name_of(viewer, person_id)
        if self._recorder is None or name is None:
            return ""
        return await self._record_no(
            viewer,
            person_id,
            title=_said_no(1, name),
            detail=(
                f"Sift won't suggest the face as {name} again. Undo lets Sift ask again. "
                "No files are changed or deleted."
            ),
            assets=[face.asset_id],
            payload={
                "act": REFUSED_GROUPS,
                ONE_FACE: True,
                "track_ids": [face.track_id],
                RECEIPT_FACES: [_face_answered(person_id, face.asset_id, FACE_SAID_NO)],
            },
            taken=taken,
        )

    async def standing_to_refuse(
        self, viewer: Viewer, person_id: str, *, named: bool, only: Collection[str] | None = None
    ) -> list[_Refused]:
        states = NAMES_THE_FILE if named else (Attribution.SUGGESTED,)
        return await self._standing(viewer, person_id, states, only)

    async def _standing(
        self,
        viewer: Viewer,
        person_id: str,
        attributions: Collection[Attribution],
        only: Collection[str] | None,
    ) -> list[_Refused]:
        await self._require_enabled()
        if not await self.may_see_person(viewer, person_id):
            return []
        theirs = _narrowed(
            await self._faces_for(viewer, person_id, attributions=attributions), only
        )
        actionable = await self.touchable_faces(viewer, [face.track_id for face in theirs])
        standing = await self._store.tracks(list(actionable.allowed))
        return [
            _Refused(
                face.track_id,
                face.asset_id,
                face.confidence,
                face.attribution,
                standing[face.track_id].attributed_at,
                standing[face.track_id].named_by,
            )
            for face in theirs
            if face.track_id in standing
        ]

    async def refuse_standing(
        self,
        viewer: Viewer,
        person_id: str,
        refusing: Sequence[_Refused],
        *,
        progress: Progress | None = None,
    ) -> RunAnswered:
        if not refusing:
            return RunAnswered(changed=0)
        name = await self.name_of(viewer, person_id) or ""
        receipt = RefusalReceipt(
            self._recorder,
            viewer.id,
            person_id,
            name,
            asked=len(refusing),
            starters=await self._store.starters_in_use(person_id),
        )
        refused = await self._refuse_pages(person_id, refusing, receipt, progress)
        if refused:
            log.info("faces.run_refused", person_id=person_id, refused=refused)
        return RunAnswered(changed=refused, decision_id=receipt.id)

    async def _refuse_pages(
        self,
        person_id: str,
        refusing: Sequence[_Refused],
        receipt: RefusalReceipt,
        progress: Progress | None = None,
    ) -> int:
        refused = 0
        moved: list[str] = []
        try:
            refused = await self._refuse_each_page(person_id, refusing, receipt, moved, progress)
        finally:
            if moved:
                await self._reindexer.touched_many(moved)
        return refused

    async def _refuse_each_page(
        self,
        person_id: str,
        refusing: Sequence[_Refused],
        receipt: RefusalReceipt,
        moved: list[str],
        progress: Progress | None,
    ) -> int:
        by_id = {face.track_id: face for face in refusing}
        pacer = PagePacer(PRESS_FIRST_PAGE, most=_REFUSED_PER_WRITE, target_ms=PRESS_HOLD_TARGET_MS)
        done = refused = 0
        while done < len(refusing):
            if done:
                await asyncio.sleep(pacer.pause)
            page = refusing[done : done + pacer.size]
            done += len(page)
            ids = [face.track_id for face in page]
            digests = await self._store.picture_digests(ids)

            async def written(
                connection: Connection, gone: Sequence[str], went: Sequence[dict[str, object]]
            ) -> None:
                await receipt.on_page(connection, [by_id[one] for one in gone], went)

            with timed_writes() as held:
                gone = await self._store.refuse_page(person_id, ids, digests, receipt=written)
            pacer.held(held.ms)
            refused += len(gone)
            await self._settle_all([by_id[one].asset_id for one in gone], moved_into=moved)
            if progress is not None:
                await progress(done / len(refusing))
        return refused

    async def _record_refusal(
        self,
        viewer: Viewer,
        person_id: str,
        refusing: Sequence[_Refused],
        taken: Taken,
    ) -> str:
        if self._recorder is None:
            return ""
        name = await self.name_of(viewer, person_id)
        if name is None:  # pragma: no cover
            return ""
        return await self._record_no(
            viewer,
            person_id,
            title=_said_no(len(refusing), name),
            detail=refusal_detail(
                name, len(refusing), named=refusing[0].attribution in NAMES_THE_FILE
            ),
            assets=[face.asset_id for face in refusing],
            payload=refusal_payload(person_id, refusing),
            taken=taken,
        )

    async def confirm_matches(
        self, viewer: Viewer, person_id: str, *, only: Collection[str] | None = None
    ) -> tuple[int, int, str]:
        await self._require_enabled()
        if not await self.may_see_person(viewer, person_id):
            return 0, 0, ""
        theirs = _narrowed(
            await self._faces_for(viewer, person_id, attributions=(Attribution.MATCHED,)), only
        )
        actionable = await self.touchable_faces(viewer, [face.track_id for face in theirs])
        agreeing = [face for face in theirs if face.track_id in actionable.allowed]
        sure = {face.track_id: face.confidence for face in agreeing}
        if not sure:
            return 0, 0, ""
        before = await self._store.reference_count(person_id)
        taught = Taught()
        agreed = await self.accept_suggestions(list(sure), taught=taught)
        if not agreed:  # pragma: no cover
            return 0, 0, ""
        pictures = await self._store.reference_count(person_id) - before
        receipt = await self._record_agreement(
            viewer,
            person_id,
            sure,
            assets=[face.asset_id for face in agreeing],
            pictures=pictures,
            taught=taught,
        )
        log.info("faces.matches_agreed", person_id=person_id, confirmed=agreed, references=pictures)
        return agreed, pictures, receipt

    async def _record_agreement(
        self,
        viewer: Viewer,
        person_id: str,
        sure: Mapping[str, float | None],
        *,
        assets: Sequence[str],
        pictures: int,
        act: str = AGREED_WITH_MATCHES,
        offered: Sequence[str] = (),
        taught: Taught | None = None,
    ) -> str:
        if self._recorder is None:
            return ""
        name = await self.name_of(viewer, person_id)
        if name is None:  # pragma: no cover
            return ""
        one = len(sure) == 1
        proposals = act == AGREED_WITH_PROPOSALS
        if proposals:
            many = counted_faces(len(sure))
            back = "waiting under Needs your input, as before"
        else:
            many = "1 match" if one else f"{len(sure)} matches"
            back = "Recognized by Sift, as before"
        pictured = counted_faces(pictures)
        answered = await self._faces_answered(list(sure), person_id, FACE_SAID_YES)
        learned = await self._taught_payload(person_id, taught, set(sure))
        subjects: list[Subject] = [Subject(kind="person", id=person_id)]
        subjects += [Subject(kind="asset", id=asset_id) for asset_id in dict.fromkeys(assets)]
        async with self._store.database.write() as connection:
            announce(EVERY_ADMIN, About.LIBRARY)
            return await self._recorder.record_on(
                connection,
                queue=IDENTIFIED_QUEUE,
                user_id=viewer.id,
                title=f"You confirmed {many} as {name}",
                detail=(
                    f"Sift learned from {pictured} of {name}. Undo leaves "
                    f"{the_faces(len(sure))} {back}, and "
                    "removes the pictures. No files are changed or deleted."
                ),
                payload=json.dumps(
                    {
                        "act": act,
                        "person_id": person_id,
                        "track_ids": list(sure),
                        "confidence": dict(sure),
                        "offered": list(offered),
                        RECEIPT_FACES: answered,
                        **learned,
                    }
                ),
                subjects=subjects,
            )

    async def unconfirm_matches(
        self,
        person_id: str,
        confidence: Mapping[str, float | None],
        *,
        back_to: Attribution = Attribution.MATCHED,
        made: Mapping[str, Sequence[str]] | None = None,
        named_at: Mapping[str, int | None] | None = None,
        named_by: Mapping[str, NamedBy] | None = None,
    ) -> int:
        await self._require_enabled()
        taken: list[str] = []
        found = await self._store.tracks(list(confidence))
        for track_id in dict.fromkeys(confidence):
            track = found.get(track_id)
            if track is None or track.person_id != person_id:
                continue
            if track.attribution is not Attribution.CONFIRMED:
                continue
            gone = await self._take_references_back(person_id, track_id, made)
            await self._store.forget_confirmation(track_id, person_id)
            await self._store.attribute(
                track_id,
                person_id,
                confidence=confidence[track_id],
                attribution=back_to,
                named_at=(named_at or {}).get(track_id, Stamp.NOW),
                named_by=(named_by or {}).get(track_id),
            )
            if gone:
                log.info("faces.reference.withdrawn", person_id=person_id, pictures=gone)
            taken.append(track.asset_id)
        await self._settle_all(taken)
        log.info("faces.agreement_undone", person_id=person_id, faces=len(taken))
        return len(taken)

    async def unreject(
        self,
        person_id: str,
        confidence: Mapping[str, float | None],
        attribution: Mapping[str, str | None],
        named_at: Mapping[str, int | None] | None = None,
        named_by: Mapping[str, NamedBy] | None = None,
    ) -> int:
        await self._require_enabled()
        going = [
            GoingBack(
                track_id,
                _WORDS.get(attribution.get(track_id) or "", Attribution.SUGGESTED),
                confidence[track_id],
                (named_by or {}).get(track_id),
                (named_at or {}).get(track_id, Stamp.NOW),
            )
            for track_id in dict.fromkeys(confidence)
        ]
        pacer = PagePacer(PRESS_FIRST_PAGE, most=_REFUSED_PER_WRITE, target_ms=PRESS_HOLD_TARGET_MS)
        done = back = 0
        moved: list[str] = []
        try:
            while done < len(going):
                if done:
                    await asyncio.sleep(pacer.pause)
                page = going[done : done + pacer.size]
                done += len(page)
                with timed_writes() as held:
                    files = await self._store.unrefuse_page(person_id, page)
                pacer.held(held.ms)
                back += len(files)
                await self._settle_all(files, moved_into=moved)
        finally:
            if moved:
                await self._reindexer.touched_many(moved)
        log.info("faces.refusal_undone", person_id=person_id, faces=back)
        return back
