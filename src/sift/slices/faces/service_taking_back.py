# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from sift.kernel.access.history_receipts import files_called
from sift.kernel.access.sentences import counted_faces, the_faces
from sift.kernel.access.worded import kept_as
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import VIA_FACES, Subject
from sift.kernel.workbench import payload_held
from sift.slices.faces.models import AskedBy, Attribution, NamedBy
from sift.slices.faces.receipts import (
    IDENTIFIED_QUEUE,
    NAMED_FROM_GROUPS,
    NO_LONGER_SURE,
    NOT_FOUND_AGAIN,
    STOPPED_ASKING,
)
from sift.slices.faces.refusing import with_its_faces
from sift.slices.faces.service_learning import LearningMixin
from sift.slices.faces.store import NAMES_THE_FILE, Ruling, Standing

log = get_logger("sift.slices.faces.service_matching")


class TakingBackMixin(LearningMixin):
    async def live_ids(self, track_ids: Sequence[str]) -> dict[str, str]:
        return await self._store.live_ids(track_ids)

    async def with_its_faces(self, receipt_id: str, recorded: dict[str, Any]) -> dict[str, Any]:
        return await with_its_faces(self._store.database, receipt_id, recorded)

    async def people_kept_as(self, person_ids: Collection[str]) -> dict[str, str]:
        return await kept_as(self._store.database, "person", person_ids)

    async def unmatch(
        self,
        track_ids: Sequence[str],
        person_id: str,
        *,
        was_asked: Mapping[str, float | None] | None = None,
    ) -> int:
        await self._require_enabled()
        asked = was_asked or {}
        found = await self._store.tracks(track_ids)
        rulings: list[Ruling] = []
        for track_id in dict.fromkeys(track_ids):
            track = found.get(track_id)
            if track is None or track.person_id != person_id:
                continue
            rulings.append(
                Ruling(
                    track_id=track_id,
                    was_person=person_id,
                    was=Attribution.MATCHED,
                    person_id=person_id,
                    attribution=Attribution.SUGGESTED,
                    confidence=asked.get(track_id, track.confidence),
                    asked_by=AskedBy.UNDONE,
                )
            )
        landed = await self._store.restate(rulings)
        taken = [found[one.track_id].asset_id for one in rulings if one.track_id in landed]
        unlearned = await self._store.unlearn_recognitions(person_id, taken)
        await self._settle_all(taken)
        log.info("faces.unmatched", person_id=person_id, faces=len(taken), unlearned=unlearned)
        return len(taken)

    async def take_back_recognitions(
        self, person_id: str, removed: Collection[str], *, since: str
    ) -> tuple[list[str], int]:
        gone = set(removed)
        if not gone:
            return [], 0
        remaining: int | None = None
        taken: list[str] = []
        faces = 0
        for receipt_id, payload in await self._store.standing_recognitions(person_id, since):
            recorded = payload_held(payload)
            if recorded.get("act") not in (None, NAMED_FROM_GROUPS) or not isinstance(
                recorded.get("track_ids"), list
            ):
                continue
            rested = recorded.get("rested_on")
            if isinstance(rested, list):
                if not rested or not {str(one) for one in rested} <= gone:
                    continue
            else:
                if remaining is None:
                    remaining = await self._store.reference_count(person_id)
                if remaining > 0:
                    continue
            live = await self._store.live_ids([str(one) for one in recorded["track_ids"]])
            track_ids = [live.get(str(one), str(one)) for one in recorded["track_ids"]]
            states = recorded.get("attribution")
            numbers = recorded.get("confidence")
            was_asked = {
                live.get(str(one), str(one)): (
                    numbers.get(one) if isinstance(numbers, dict) else None
                )
                for one, value in (states.items() if isinstance(states, dict) else ())
                if value == Attribution.SUGGESTED.value
            }
            faces += await self.unfile_matches(track_ids, person_id, was_asked=was_asked)
            taken.append(receipt_id)
        if taken:
            log.info(
                "faces.recognitions_taken_back",
                person_id=person_id,
                runs=len(taken),
                faces=faces,
            )
        return taken, faces

    async def unfile_matches(
        self,
        track_ids: Sequence[str],
        person_id: str,
        *,
        was_asked: Mapping[str, float | None] | None = None,
    ) -> int:
        await self._require_enabled()
        asked = was_asked or {}
        found = await self._store.tracks(track_ids)
        rulings: list[Ruling] = []
        for track_id in dict.fromkeys(track_ids):
            track = found.get(track_id)
            if track is None or track.person_id != person_id:
                continue
            question = track_id in asked
            rulings.append(
                Ruling(
                    track_id=track_id,
                    was_person=person_id,
                    was=Attribution.MATCHED,
                    person_id=person_id if question else None,
                    attribution=Attribution.SUGGESTED if question else None,
                    confidence=asked.get(track_id) if question else None,
                )
            )
        landed = await self._store.restate(rulings)
        taken = [found[one.track_id].asset_id for one in rulings if one.track_id in landed]
        await self._store.unlearn_recognitions(person_id, taken)
        await self._settle_all(taken)
        if taken:
            await self.regroup(full=False)
        return len(taken)

    async def return_questions(self, person_id: str, *, leaving: Collection[str] = ()) -> int:
        await self._require_enabled()
        if await self._store.pictures_in_use(person_id) > 0:
            return 0
        left = set(leaving)
        asked = [
            one for one in await self._store.questions_sift_asked(person_id) if one[0] not in left
        ]
        landed = await self._store.restate(
            [
                Ruling(
                    track_id=track_id,
                    was_person=person_id,
                    was=Attribution.SUGGESTED,
                    person_id=None,
                    attribution=None,
                    confidence=None,
                )
                for track_id, _asset, _sure in asked
            ]
        )
        went = [one for one in asked if one[0] in landed]
        if not went:
            return 0
        await self._settle_all([asset_id for _track, asset_id, _sure in went])
        await self.regroup(full=False)
        await self._record_questions_returned(person_id, went)
        log.info("faces.questions_returned", person_id=person_id, faces=len(went))
        return len(went)

    async def _record_questions_returned(
        self, person_id: str, went: Sequence[tuple[str, str, float | None]]
    ) -> None:
        name = await self._store.person_name(person_id) or "a deleted Person"
        many = "1 question" if len(went) == 1 else f"{len(went):,} questions"
        await self._record_moved(
            person_id,
            went,
            act=STOPPED_ASKING,
            was=Attribution.SUGGESTED,
            title=(
                f"Sift stopped asking {many} about {name}, because Undo removed the last "
                f"reference picture of {name}"
            ),
            detail=(
                f"The questions come back once {name} has a reference picture. Undo moves "
                f"{the_faces(len(went))} back to Needs your input now. No files are changed "
                "or deleted."
            ),
        )

    async def _record_no_longer_sure(
        self,
        unsure: Mapping[str, Sequence[tuple[str, str, float | None]]],
        *,
        rescanned: bool = True,
    ) -> None:
        for person_id, faces in sorted(unsure.items()):
            files = [asset_id for _track, asset_id, _sure in faces]
            await self._store.unlearn_recognitions(person_id, files)
            name = await self._store.person_name(person_id) or "a deleted Person"
            one = len(faces) == 1
            found = (
                f"A new scan found {the_faces(len(faces))} again, not enough like {name}"
                if rescanned
                else f"Compared with the reference pictures of {name} again, "
                f"{the_faces(len(faces))} {'is' if one else 'are'} not enough like {name}"
            )
            await self._record_moved(
                person_id,
                faces,
                act=NO_LONGER_SURE,
                was=Attribution.MATCHED,
                title=f"Sift is no longer sure about {counted_faces(len(faces))} of {name}",
                detail=(
                    f"{found} for Sift to be sure. The {'face is' if one else 'faces are'} now under "
                    f"Needs your input. Undo names {the_faces(len(faces))} as {name} again. "
                    "No files are changed or deleted."
                ),
            )

    async def _record_not_found_again(
        self, asset_id: str, lost: Mapping[str, Sequence[Standing]], *, left: Collection[str]
    ) -> None:
        if not lost:
            return
        file = (await files_called(self._store.database, [asset_id])).get(asset_id, "a file")
        for person_id, faces in sorted(lost.items()):
            name = await self._store.person_name(person_id) or "a deleted Person"
            none = "A new scan of the file found no face to put the name back on"
            where = (
                f"{none}, so {name} is no longer on the file."
                if person_id in left
                else f"{none}. {name} stays on the file."
            )
            await self._record_moved(
                person_id,
                [(one.track_id, asset_id, one.confidence) for one in faces],
                act=NOT_FOUND_AGAIN,
                was=Attribution.MATCHED,
                title=f"Sift didn't find {counted_faces(len(faces))} of {name} again in {file}",
                detail=(
                    f"{where} There's no Undo, because no face is left to name. No files are "
                    "changed or deleted."
                ),
            )

    async def _record_moved(
        self,
        person_id: str,
        faces: Sequence[tuple[str, str, float | None]],
        *,
        act: str,
        was: Attribution,
        title: str,
        detail: str,
    ) -> None:
        if self._recorder is None:
            return
        files = dict.fromkeys(asset_id for _track, asset_id, _sure in faces)
        async with self._store.database.write() as connection:
            announce(EVERY_ADMIN, About.LIBRARY)
            await self._recorder.record_on(
                connection,
                queue=IDENTIFIED_QUEUE,
                user_id=None,
                via=VIA_FACES,
                title=title,
                detail=detail,
                payload=json.dumps(
                    {
                        "act": act,
                        "person_id": person_id,
                        "track_ids": [track for track, _asset, _sure in faces],
                        "confidence": {track: sure for track, _asset, sure in faces},
                        "attribution": {track: was.value for track, _asset, _sure in faces},
                    }
                ),
                subjects=[
                    Subject(kind="person", id=person_id),
                    *(Subject(kind="asset", id=asset_id) for asset_id in files),
                ],
            )

    async def name_as_before(self, person_id: str, confidence: Mapping[str, float | None]) -> int:
        await self._require_enabled()
        found = await self._store.tracks(list(confidence))
        refused = await self._store.rejections_of(list(confidence))
        landed = await self._store.restate(
            [
                Ruling(
                    track_id=track.id,
                    was_person=track.person_id,
                    was=track.attribution,
                    person_id=person_id,
                    attribution=Attribution.MATCHED,
                    confidence=confidence[track.id],
                    named_by=NamedBy.PERSON,
                )
                for track in found.values()
                if track.attribution in (None, Attribution.SUGGESTED)
                and person_id not in refused.get(track.id, ())
            ]
        )
        await self._settle_all([found[one].asset_id for one in sorted(landed)])
        log.info("faces.named_as_before", person_id=person_id, faces=len(landed))
        return len(landed)

    async def named_among(self, track_ids: Sequence[str]) -> int:
        found = await self._store.tracks(track_ids)
        return sum(1 for track in found.values() if track.attribution in NAMES_THE_FILE)

    async def ask_again(self, person_id: str, confidence: Mapping[str, float | None]) -> int:
        await self._require_enabled()
        refused = await self._store.rejections()
        rulings = [
            Ruling(
                track_id=track_id,
                was_person=None,
                was=None,
                person_id=person_id,
                attribution=Attribution.SUGGESTED,
                confidence=sure,
            )
            for track_id, sure in confidence.items()
            if person_id not in refused.get(track_id, ())
        ]
        landed = await self._store.restate(rulings)
        found = await self._store.tracks(sorted(landed))
        await self._settle_all([track.asset_id for track in found.values()])
        log.info("faces.questions_asked_again", person_id=person_id, faces=len(landed))
        return len(landed)
