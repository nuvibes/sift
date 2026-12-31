# SPDX-License-Identifier: AGPL-3.0-or-later
"""An Undo of a match Sift made: what taking back a re-match, a naming or a stopped question
runs, each putting a face back where it stood before."""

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
    """Sift's matches and questions taken back (`MatchingMixin`)."""

    async def live_ids(self, track_ids: Sequence[str]) -> dict[str, str]:
        """Each face by the id it goes by now; see `Store.live_ids`. What every Undo reads through."""
        return await self._store.live_ids(track_ids)

    async def with_its_faces(self, receipt_id: str, recorded: dict[str, Any]) -> dict[str, Any]:
        """A receipt's payload with the faces kept beside it. See `refusing.with_its_faces`."""
        return await with_its_faces(self._store.database, receipt_id, recorded)

    async def people_kept_as(self, person_ids: Collection[str]) -> dict[str, str]:
        """Who holds what these people held, for each merged into somebody since. What every Undo
        about a person reads through: the faces moved with the merge, and a receipt did not."""
        return await kept_as(self._store.database, "person", person_ids)

    async def unmatch(
        self,
        track_ids: Sequence[str],
        person_id: str,
        *,
        was_asked: Mapping[str, float | None] | None = None,
    ) -> int:
        """Take Sift's own matches back off these appearances. Returns how many came off.

        **Only the ones this decision actually made**, which is why the person is named as well as
        the faces: an appearance somebody has since AGREED to is `CONFIRMED` and stays, and one a
        later pass moved to somebody else belongs to that decision rather than to this one. Undo
        works from what the decision wrote down and never from the state it finds. See `Reverser`.

        **Every face goes under Needs your input, and stays there until somebody answers it.** A
        face that was a question before a re-match attached it (`was_asked`) goes back at the
        confidence it had been put at; one that was nobody's goes back at the confidence the match
        gave it. Each is asked as `AskedBy.UNDONE`, which a re-match scores and never recognizes:
        a face left unnamed, or put back as the kind of question it was, would be recognized again
        by the very next re-match at the same score, and the Undo would last until the next press.

        No rejection is remembered. Refusing a face says "this is not them" and teaches the next
        pass; taking a run back says "do not decide this for me", which is not the same claim, and
        writing a refusal here would quietly turn an undo into a judgement about every face in it.
        Asking instead is the claim itself: Sift may still wonder, and somebody decides.
        """
        await self._require_enabled()
        asked = was_asked or {}
        found = await self._store.tracks(track_ids)
        rulings: list[Ruling] = []
        for track_id in dict.fromkeys(track_ids):
            track = found.get(track_id)
            if track is None or track.person_id != person_id:
                continue
            # Only a face still carrying THIS match: one somebody has since agreed to stays.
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
        # Guarded as the pass that wrote them was: a face answered since keeps the newer decision.
        landed = await self._store.restate(rulings)
        taken = [found[one.track_id].asset_id for one in rulings if one.track_id in landed]
        # Sift learned from the face by its name: the reference goes (`learn_from_recognitions`).
        unlearned = await self._store.unlearn_recognitions(person_id, taken)
        await self._settle_all(taken)
        log.info("faces.unmatched", person_id=person_id, faces=len(taken), unlearned=unlearned)
        return len(taken)

    async def take_back_recognitions(
        self, person_id: str, removed: Collection[str], *, since: str
    ) -> tuple[list[str], int]:
        """Take back Sift's own matches of her that rested only on pictures an Undo just removed.

        Returns the receipts taken back, by id, and how many faces came off. What the Undo of a
        naming (or of an agreement) runs once its pictures are gone: a recognition is a comparison
        with her pictures, and one whose every picture went with the Undo rests on nothing that
        stands, so it goes with the Undo rather than waiting for its own. A run that also used a
        picture that stays is left exactly as it is.

        Which pictures a run rested on is on its receipt (`rested_on`). A receipt written before
        that was kept says only how many, and is taken back when she has no picture of her own
        left: whatever it rested on has gone. Only runs made at or after decision `since` are
        read, since a run before the naming cannot have rested on its pictures.
        """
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
        """Put Sift's matches of these faces back where each stood before the run. How many.

        Unlike `unmatch`, which leaves every face asked about so the next re-match cannot make it
        again, this is for a match whose pictures are gone: nothing is left to make it again with,
        so a face that was nobody's goes back to nobody and into a group, and one that was a
        question (`was_asked`) goes back to being asked at the confidence it had. Only a face still
        carrying this match moves: one somebody has since agreed to stays.
        """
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
            # The faces back with nobody are in no group: placed now (`unname_groups`).
            await self.regroup(full=False)
        return len(taken)

    async def return_questions(self, person_id: str, *, leaving: Collection[str] = ()) -> int:
        """Her questions that rest on nothing now, back to nobody. How many went.

        What the Undo of a naming runs once it has taken her pictures away (`IdentifiedRecords`):
        with no picture of her left, not her own and not a starter in use, a question about her
        is a comparison with nothing, and the rule that keeps a question standing ("no evidence is
        not evidence against", `rematch` step 1) would keep it for ever. So each of Sift's own
        questions goes back to nobody and into a group, and asks again on its own once she has a
        picture: the next re-match compares it with that picture like any other face.

        Sift's own questions alone (`Store.questions_sift_asked`): a group's are there because
        somebody named the group. A face somebody answered is no question: a Yes made it hers and
        a No took her off it. Guarded as every write here is, so a face answered between the read
        and the write keeps the answer. The questions that went are written down with an Undo that
        asks them again (`STOPPED_ASKING`), and that line is what History says about them.

        `leaving` is the faces of the decision being taken back: its Undo has just put each where
        it stood before the press, a question included, and that is the Undo's whole promise.
        """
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
        """The line History says for the questions an Undo left resting on nothing.

        The stopped-asking receipt's shape (`_record_stopped_asking`) under its act, so its Undo
        asks each question again at the confidence it had been put at; its own words, because the
        reason is not a line that moved but a picture that went.
        """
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
                f"{the_faces(len(went))} back to Needs your input now. No file is touched and "
                "nothing is deleted."
            ),
        )

    async def _record_no_longer_sure(
        self,
        unsure: Mapping[str, Sequence[tuple[str, str, float | None]]],
        *,
        rescanned: bool = True,
    ) -> None:
        """The line for the names of Sift's own that a rescan, or a re-match, turned into
        questions, one a person. What Sift had learned from those faces goes with their names."""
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
                    "No file is touched and nothing is deleted."
                ),
            )

    async def _record_not_found_again(
        self, asset_id: str, lost: Mapping[str, Sequence[Standing]], *, left: Collection[str]
    ) -> None:
        """The line for the named faces of one file that a rescan found no more, one a person."""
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
                    f"{where} There's no Undo, because no face is left to name. No file is "
                    "touched and nothing is deleted."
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
        """One receipt of faces Sift moved by itself: what each was and how sure, for its Undo."""
        if self._recorder is None:
            return
        files = dict.fromkeys(asset_id for _track, asset_id, _sure in faces)
        async with self._store.database.write() as connection:
            # Inside the write that records it: every screen drawing them reads again once it lands.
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
        """The Undo of `_record_no_longer_sure`: the name back on each face, as somebody's own
        word, so that no later rescan asks again. How many went back.

        Only a face still a question, whoever it is about, or nobody's since: an answer is newer.
        """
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
        """How many of these faces carry a name now, whoever gave it."""
        found = await self._store.tracks(track_ids)
        return sum(1 for track in found.values() if track.attribution in NAMES_THE_FILE)

    async def ask_again(self, person_id: str, confidence: Mapping[str, float | None]) -> int:
        """Put questions a re-match stopped asking back under Needs your input. Returns how many.

        Each carries the confidence it had been put at. From what the receipt wrote down and never
        from the state, like every undo here: a face somebody has named since, or a later pass put
        somebody on, carries a newer decision and is left alone, and so is one somebody has said is
        not this person, because putting the question back would ask what they already answered.
        """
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
