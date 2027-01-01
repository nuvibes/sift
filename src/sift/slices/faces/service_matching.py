# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial

from sift.kernel.access.history_receipts import files_called
from sift.kernel.access.sentences import (
    FACES_MATCHED,
    counted_faces,
    faces_of_person,
    matched_sentence,
    the_faces,
)
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now
from sift.kernel.ledger import Object as LedgerObject
from sift.kernel.log import get_logger
from sift.kernel.threads import in_turn
from sift.kernel.vocabulary import VIA_FACES, Subject
from sift.slices.faces import matching, regroup_asks, tuning
from sift.slices.faces.models import KEPT_FOR_A_PERSON, AskedBy, Attribution, Match
from sift.slices.faces.receipts import IDENTIFIED_QUEUE, STOPPED_ASKING
from sift.slices.faces.service_base import Configured
from sift.slices.faces.service_learning import _matched_payload
from sift.slices.faces.service_rechecking import RecheckingMixin
from sift.slices.faces.store import Ruling, clearest
from sift.slices.faces.store_records import Asked

log = get_logger(__name__)

_SAME_SCORE = 1e-6


def _how_sure(pairs: Sequence[tuple[str, str, float]]) -> str:
    low = round(min(confidence for _track, _asset, confidence in pairs) * 100)
    high = round(max(confidence for _track, _asset, confidence in pairs) * 100)
    if low == high:
        return f", {low}% sure"
    return f", between {low}% and {high}% sure"


def _pictures(count: int) -> str:
    return "1 reference picture" if count == 1 else f"{count:,} reference pictures"


def _undo_asks(asked: int, total: int) -> str:
    faces = the_faces(total)
    if asked >= total:
        return (
            f"Until now {faces} waited for your answer, and Undo moves {faces} back to "
            "Needs your input."
        )
    if asked == 0:
        return f"Undo clears the name and asks you about {faces} under Needs your input."
    return (
        f"Until now {asked:,} of the faces waited under Needs your input. Undo clears the name "
        "from every face and asks you about every face again."
    )


def _attach_bar(
    person_id: str,
    gallery: matching.Gallery,
    counts: Mapping[str, int],
    setting: float,
    filed: Collection[str] = (),
) -> float:
    if person_id in gallery.starters_only or setting >= tuning.ALWAYS_ASK:
        return tuning.ALWAYS_ASK
    if person_id in filed:
        return tuning.CORROBORATED_CONFIDENCE
    return tuning.bar_for(
        counts.get(person_id, 0), bar=setting, look_alike=person_id in gallery.look_alikes
    )


def _floor(configured: Configured) -> float:
    return min(configured.suggest_above, tuning.CORROBORATED_CONFIDENCE)


def _judged(
    match: Match,
    gallery: matching.Gallery,
    counts: Mapping[str, int],
    configured: Configured,
    filed: Collection[str],
) -> Attribution | None:
    return matching.verdict(
        match,
        attach_above=_attach_bar(match.person_id, gallery, counts, configured.attach_above, filed),
        ask_above=configured.suggest_above,
    )


def names_groups(given: Mapping[str, int], gallery: matching.Gallery) -> frozenset[str]:
    return frozenset(
        person_id
        for person_id, pictures in given.items()
        if pictures >= tuning.GROUP_NAMING_REFERENCES and person_id not in gallery.starters_only
    )


@dataclass
class _Rematched:
    attached: dict[str, list[tuple[str, str, float]]] = field(default_factory=dict)
    from_groups: dict[str, list[tuple[str, str, float]]] = field(default_factory=dict)
    was_asked: dict[str, float | None] = field(default_factory=dict)
    stopped: dict[str, list[tuple[str, str, float | None]]] = field(default_factory=dict)
    touched: set[str] = field(default_factory=set)
    changed: int = 0
    rescored: int = 0
    offers_kept: int = 0

    def questions_landed(
        self, rulings: Sequence[Ruling], questions: Mapping[str, Asked], landed: Collection[str]
    ) -> None:
        for ruling in rulings:
            if ruling.track_id not in landed:
                continue
            question = questions[ruling.track_id]
            if ruling.attribution is Attribution.MATCHED and ruling.confidence is not None:
                self.was_asked[ruling.track_id] = question.confidence
                named = self.from_groups if question.asked_by is AskedBy.GROUP else self.attached
                named.setdefault(question.person_id, []).append(
                    (question.track_id, question.asset_id, ruling.confidence)
                )
                self.touched.add(question.asset_id)
            elif ruling.attribution is None:
                self.stopped.setdefault(question.person_id, []).append(
                    (question.track_id, question.asset_id, question.confidence)
                )
                self.touched.add(question.asset_id)
            else:
                self.rescored += 1
                if question.asked_by is AskedBy.GROUP:
                    self.offers_kept += 1
        self.changed = len(self.was_asked) + sum(len(faces) for faces in self.stopped.values())

    def logged(self, learned: int, taken_back: int, seconds: float) -> None:
        log.info(
            "faces.rematch",
            attributed=self.changed,
            files_touched=len(self.touched),
            questions_recognized=len(self.was_asked),
            group_questions_named=sum(len(faces) for faces in self.from_groups.values()),
            questions_withdrawn=sum(len(faces) for faces in self.stopped.values()),
            questions_rescored=self.rescored,
            names_taken_back=taken_back,
            names_checked_seconds=round(seconds, 2),
            group_questions_scored=self.offers_kept,
            references_learned=learned,
        )


def _may_be_named(question: Asked, named_from_groups: Collection[str]) -> bool:
    if question.asked_by is AskedBy.GROUP:
        return question.person_id in named_from_groups
    return question.asked_by is AskedBy.MATCH


def _ruling(question: Asked, now: Attribution | None, own: float) -> Ruling:
    return Ruling(
        track_id=question.track_id,
        was_person=question.person_id,
        was=Attribution.SUGGESTED,
        person_id=question.person_id if now is not None else None,
        attribution=now,
        confidence=own if now is not None else None,
        asked_by=question.asked_by,
    )


def _judge_questions(
    questions: Iterable[Asked],
    *,
    ignored: Collection[str],
    gallery: matching.Gallery,
    rejections: Mapping[str, set[str]],
    counts: Mapping[str, int],
    named_from_groups: Collection[str],
    configured: Configured,
    filed: Mapping[str, frozenset[str]],
) -> list[Ruling]:
    rows = matching.rows_by_person(gallery)
    rulings: list[Ruling] = []
    for question in questions:
        if question.track_id in ignored:
            continue
        match = matching.best_match(
            question.vector,
            gallery,
            rejected=rejections.get(question.track_id, ()),
            floor=_floor(configured),
        )
        closest = match is not None and match.person_id == question.person_id
        own = (
            match.confidence
            if match is not None and closest
            else matching.likeness(question.vector, gallery, rows.get(question.person_id))
        )
        if own is None:
            continue
        now = Attribution.SUGGESTED if own >= configured.suggest_above else None
        if closest and match is not None:
            now = _judged(match, gallery, counts, configured, filed.get(question.asset_id, ()))
            if now is Attribution.MATCHED and not _may_be_named(question, named_from_groups):
                now = Attribution.SUGGESTED
        if question.asked_by in KEPT_FOR_A_PERSON:
            now = Attribution.SUGGESTED
        if (
            now is Attribution.SUGGESTED
            and question.confidence is not None
            and abs(own - question.confidence) < _SAME_SCORE
        ):
            continue
        rulings.append(_ruling(question, now, own))
    return rulings


def _matched_words(
    person_id: str,
    name: str,
    pairs: Sequence[tuple[str, str, float]],
    *,
    file: str | None,
) -> tuple[str, str, dict[str, str] | None]:
    one = len(pairs) == 1
    if file is not None:
        many = counted_faces(len(pairs))
        return many, matched_sentence(name, file, [sure for _track, _asset, sure in pairs]), None
    many = "1 more face" if one else f"{len(pairs)} more faces"
    title = f"Sift recognized {many} as {name}{_how_sure(pairs)}"
    link = {
        "kind": "faces",
        "id": person_id,
        "words": many,
        "href": faces_of_person(person_id, FACES_MATCHED),
    }
    return many, title, link


def _from_groups_words(
    person_id: str, name: str, pairs: Sequence[tuple[str, str, float]]
) -> tuple[str, str, dict[str, str] | None]:
    many = counted_faces(len(pairs))
    title = f"Sift named {many} as {name} from groups that looked like {name}"
    link = {
        "kind": "faces",
        "id": person_id,
        "words": many,
        "href": faces_of_person(person_id, FACES_MATCHED),
    }
    return many, title, link


def _from_groups_detail(many: str, name: str, faces: int, known_by: int) -> str:
    one = faces == 1
    return (
        f"{many} {'was' if one else 'were'} asked about when "
        f"{'the group was' if one else 'the groups were'} named {name}, and "
        f"{'the' if one else 'each'} face looked enough like {name} to name without asking, compared "
        f"with {_pictures(known_by)}. {_undo_asks(faces, faces)} No files are changed or deleted."
    )


def _matched_detail(many: str, name: str, faces: int, known_by: int, asked: int) -> str:
    one = faces == 1
    return (
        f"{many} {'was' if one else 'were'} named by comparing "
        f"{the_faces(faces)} with {_pictures(known_by)} of {name}, "
        "without asking you. "
        f"{_undo_asks(asked, faces)} No files are changed or deleted."
    )


def _receipt_words(
    person: tuple[str, str],
    pairs: Sequence[tuple[str, str, float]],
    known_by: int,
    asked: int,
    from_groups: bool,
    file: str | None,
) -> tuple[str, str, dict[str, str] | None]:
    person_id, name = person
    if from_groups:
        many, title, link = _from_groups_words(person_id, name, pairs)
        return title, _from_groups_detail(many, name, len(pairs), known_by), link
    many, title, link = _matched_words(person_id, name, pairs, file=file)
    return title, _matched_detail(many, name, len(pairs), known_by, asked), link


class MatchingMixin(RecheckingMixin):
    async def _attribute(
        self, track_ids: Sequence[str], configured: Configured, *, asset_id: str | None = None
    ) -> dict[str, list[tuple[str, float]]]:
        attached: dict[str, list[tuple[str, float]]] = {}
        held = await self._references_for(configured.groups, configured.recognizer)
        gallery = held.gallery
        if len(gallery) == 0:
            return attached
        rejections = held.refused(await self._store.rejections_of(track_ids))
        counts = held.counts
        filed = (
            (await self._store.filed_by_a_pass([asset_id])).get(asset_id, frozenset())
            if asset_id is not None
            else frozenset()
        )
        faces_by_track = await self._store.faces_of_many(track_ids)
        for track_id in track_ids:
            faces = faces_by_track.get(track_id, [])
            if not faces:
                continue
            best = clearest(faces)
            match = matching.best_match(
                best.vector,
                gallery,
                rejected=rejections.get(track_id, ()),
                floor=_floor(configured),
            )
            if match is None:
                continue
            outcome = _judged(match, gallery, counts, configured, filed)
            if outcome is None:
                continue
            await self._store.attribute(
                track_id,
                match.person_id,
                confidence=match.confidence,
                attribution=outcome,
                asked_by=AskedBy.MATCH,
            )
            if outcome is Attribution.MATCHED:
                attached.setdefault(match.person_id, []).append((track_id, match.confidence))
        return attached

    async def rematch(self, *, run: str | None = None) -> int:
        await self._require_enabled()
        configured = await self.configuration()
        held = await self._references_for(configured.groups, configured.recognizer)
        gallery = held.gallery
        if len(gallery) == 0:
            return 0

        rejections = held.refused(await self._store.rejections())
        ignored = await self._store.ignored_track_ids()
        counts = held.counts
        given = await self._store.given_reference_counts(recognizer=configured.recognizer)
        tally = _Rematched()

        questions = {one.track_id: one for one in await self._store.asked(configured.recognizer)}
        filed = await self._store.filed_by_a_pass(one.asset_id for one in questions.values())
        rulings = await in_turn(
            partial(
                _judge_questions,
                list(questions.values()),
                ignored=ignored,
                gallery=gallery,
                rejections=rejections,
                counts=counts,
                named_from_groups=names_groups(given, gallery),
                configured=configured,
                filed=filed,
            )
        )
        tally.questions_landed(rulings, questions, await self._store.restate(rulings))
        await self._match_the_unnamed(
            configured,
            gallery,
            rejections=rejections,
            ignored=ignored,
            counts=counts,
            tally=tally,
        )

        await self._settle_all(sorted(tally.touched))
        await self._record_matches(tally.attached, was_asked=tally.was_asked, run=run)
        await self._record_matches(
            tally.from_groups, was_asked=tally.was_asked, from_groups=True, run=run
        )
        await self._record_stopped_asking(tally.stopped, line=configured.suggest_above)
        learned = await self.learn_from_recognitions(given, configured, run=run)
        taken_back, seconds = await self._ask_about_names_again(configured)
        tally.changed += taken_back
        if tally.attached or tally.from_groups or learned:
            announce_now(EVERY_ADMIN, About.LIBRARY)
        tally.logged(learned, taken_back, seconds)
        return tally.changed

    async def _match_the_unnamed(
        self,
        configured: Configured,
        gallery: matching.Gallery,
        *,
        rejections: Mapping[str, set[str]],
        ignored: Collection[str],
        counts: Mapping[str, int],
        tally: _Rematched,
    ) -> None:
        fresh: dict[str, tuple[str, float]] = {}
        rulings: list[Ruling] = []
        unnamed = await self._store.unattributed_block(configured.recognizer)
        filed = await self._store.filed_by_a_pass(unnamed.asset_ids)
        rows = [at for at, track_id in enumerate(unnamed.track_ids) if track_id not in ignored]
        best: list[int] = []
        how_sure: list[float] = []
        if rows:
            answer = await regroup_asks.ask(
                regroup_asks.MATCHED,
                unnamed.vectors,
                {
                    "people": list(gallery.people),
                    "vectors": gallery.vectors,
                    "floor": _floor(configured),
                    "rejected": [
                        [position, sorted(rejections[unnamed.track_ids[at]])]
                        for position, at in enumerate(rows)
                        if rejections.get(unnamed.track_ids[at])
                    ],
                },
                rows=rows,
            )
            best, how_sure = answer["best"].tolist(), answer["confidence"].tolist()
        for position, at in enumerate(rows):
            if best[position] < 0:
                continue
            track_id, asset_id = unnamed.track_ids[at], unnamed.asset_ids[at]
            match = Match(person_id=gallery.people[best[position]], confidence=how_sure[position])
            outcome = _judged(match, gallery, counts, configured, filed.get(asset_id, ()))
            if outcome is None:
                continue
            fresh[track_id] = (asset_id, match.confidence)
            rulings.append(
                Ruling(
                    track_id=track_id,
                    was_person=None,
                    was=None,
                    person_id=match.person_id,
                    attribution=outcome,
                    confidence=match.confidence,
                    asked_by=AskedBy.MATCH,
                )
            )
        landed = await self._store.restate(rulings)
        for ruling in rulings:
            if ruling.track_id not in landed or ruling.person_id is None:
                continue
            asset_id, sure = fresh[ruling.track_id]
            if ruling.attribution is Attribution.MATCHED:
                tally.attached.setdefault(ruling.person_id, []).append(
                    (ruling.track_id, asset_id, sure)
                )
            tally.changed += 1
            tally.touched.add(asset_id)

    async def _record_matches(
        self,
        attached: Mapping[str, list[tuple[str, str, float]]],
        *,
        during_a_scan: bool = False,
        was_asked: Mapping[str, float | None] | None = None,
        from_groups: bool = False,
        run: str | None = None,
    ) -> None:
        if self._recorder is None:
            return
        scanned = {asset for pairs in attached.values() for _track, asset, _sure in pairs}
        called = await files_called(self._store.database, sorted(scanned)) if during_a_scan else {}
        for person_id, pairs in sorted(attached.items()):
            name = await self._store.person_name(person_id)
            if name is None:  # pragma: no cover
                continue
            known_by = await self._store.reference_count(person_id)
            asked_here = {
                track: (was_asked or {})[track]
                for track, _asset, _sure in pairs
                if track in (was_asked or {})
            }
            file = called.get(pairs[0][1], "a file") if during_a_scan else None
            title, detail, link = _receipt_words(
                (person_id, name), pairs, known_by, len(asked_here), from_groups, file
            )
            subjects: list[Subject] = [Subject(kind="person", id=person_id)]
            subjects += [
                Subject(kind="asset", id=asset_id)
                for asset_id in dict.fromkeys(asset_id for _track, asset_id, _sure in pairs)
            ]
            async with self._store.database.write() as connection:
                rested_on = await self._store.own_reference_ids(person_id)
                await self._recorder.record_on(
                    connection,
                    queue=IDENTIFIED_QUEUE,
                    user_id=None,
                    via=VIA_FACES,
                    title=title,
                    detail=detail,
                    payload=_matched_payload(
                        person_id,
                        pairs,
                        known_by=known_by,
                        rested_on=rested_on,
                        link=link,
                        asked_here=None if during_a_scan else asked_here,
                        run=run,
                    ),
                    subjects=subjects,
                    verb="linked",
                    object=LedgerObject(kind="person", id=person_id, name=name),
                )

    async def _record_stopped_asking(
        self, stopped: Mapping[str, list[tuple[str, str, float | None]]], *, line: float
    ) -> None:
        if self._recorder is None:
            return
        for person_id, faces in sorted(stopped.items()):
            name = await self._store.person_name(person_id)
            if name is None:  # pragma: no cover
                continue
            one = len(faces) == 1
            many = counted_faces(len(faces))
            subjects: list[Subject] = [Subject(kind="person", id=person_id)]
            subjects += [
                Subject(kind="asset", id=asset_id)
                for asset_id in dict.fromkeys(asset_id for _track, asset_id, _sure in faces)
            ]
            async with self._store.database.write() as connection:
                await self._recorder.record_on(
                    connection,
                    queue=IDENTIFIED_QUEUE,
                    user_id=None,
                    via=VIA_FACES,
                    title=f"Sift stopped asking whether {many} {'is' if one else 'are'} {name}",
                    detail=(
                        f"The {'face no longer looks' if one else 'faces no longer look'} enough "
                        f"like {name} to ask about: under {round(line * 100)}%. Undo moves "
                        f"{the_faces(len(faces))} back to Needs your input. No files are changed or "
                        "deleted."
                    ),
                    payload=json.dumps(
                        {
                            "act": STOPPED_ASKING,
                            "person_id": person_id,
                            "track_ids": [track for track, _asset, _sure in faces],
                            "confidence": {track: sure for track, _asset, sure in faces},
                            "attribution": {
                                track: Attribution.SUGGESTED.value for track, _asset, _sure in faces
                            },
                        }
                    ),
                    subjects=subjects,
                )
