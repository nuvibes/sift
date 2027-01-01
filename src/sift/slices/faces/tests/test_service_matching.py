# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from typing import Any

import pytest

from sift.kernel.access import Role
from sift.kernel.access.history_receipts import faces_beside
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.vocabulary import FACE_SAID_NO
from sift.slices.faces import (
    recognize,
    tuning,
    weights,
)
from sift.slices.faces import service as service_module
from sift.slices.faces import settings as face_settings
from sift.slices.faces.frames import Frame
from sift.slices.faces.models import (
    AskedBy,
    Attribution,
    PileStatus,
    Vector,
)
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.queue import IdentifiedRecords
from sift.slices.faces.service import (
    AGREED_WITH_MATCHES,
    AGREED_WITH_PROPOSALS,
    FaceService,
    Sighting,
    _attention_first,
)
from sift.slices.faces.store import Store
from sift.slices.faces.tests import test_service
from sift.slices.faces.tests.conftest import (
    FakeDetector,
    FakePreferences,
    FakeRecognizer,
    draw_face,
    make_person,
    noisy_frame,
    person_vector,
    reject_look_alikes,
    reject_named,
)
from sift.slices.faces.tests.test_service import (
    Scripted,
    _one_face_recognized_as,
    _two_files_of_one_stranger,
    install_reader,
)
from sift.slices.faces.tests.test_service_review import (
    _one_face_named_by_a_scan,
)
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration

clip = test_service.clip
library = test_service.library
other_clip = test_service.other_clip


async def _matched_on_both(
    service: FaceService,
    store: Store,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    clip: Ingested,
    other_clip: Ingested,
    person: str,
) -> None:
    await store.add_reference(
        person,
        vector=person_vector(0),
        quality=1.0,
        crop=b"reference-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )
    recognizer.rule = lambda chip: person_vector(0)
    for index, one in enumerate((clip, other_clip)):
        frame = noisy_frame(400, 300, seed=40 + index)
        detector.placed = {0: [(draw_face(frame, x=60, y=40, size=180 - index * 24), 0.9)]}
        await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
        await service.scan(one.asset.id)


async def test_agreeing_with_every_match_confirms_them_and_learns_from_each(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    admin = await create_user(temp_db, Role.ADMIN)
    await _matched_on_both(service, store, detector, recognizer, clip, other_clip, person)
    before = len(await store.references(person))

    confirmed, references, _receipt = await service.confirm_matches(admin, person)

    assert confirmed == 2
    assert references == len(await store.references(person)) - before == 2
    for one in (clip, other_clip):
        assert (await store.tracks_of(one.asset.id))[0].attribution is Attribution.CONFIRMED


async def test_a_face_somebody_already_agreed_to_is_left_exactly_where_it_is(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    admin = await create_user(temp_db, Role.ADMIN)
    await _matched_on_both(service, store, detector, recognizer, clip, other_clip, person)
    settled = (await store.tracks_of(clip.asset.id))[0]
    await service.confirm(settled.id, person)

    confirmed, _references, _receipt = await service.confirm_matches(admin, person)

    assert confirmed == 1
    receipts, _total = await written.recent(limit=1, offset=0)
    assert json.loads(receipts[0].payload)["track_ids"] == [
        (await store.tracks_of(other_clip.asset.id))[0].id
    ]


async def test_agreeing_writes_one_receipt_that_says_what_it_learned(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    admin = await create_user(temp_db, Role.ADMIN)
    await _matched_on_both(service, store, detector, recognizer, clip, other_clip, person)

    await service.confirm_matches(admin, person)

    receipts, total = await written.recent(limit=5, offset=0)
    agreed = [one for one in receipts if one.title.startswith("You confirmed")]
    assert total == 3, "two matches were recorded by the scans; this is the third"
    assert len(agreed) == 1
    assert agreed[0].queue == "identified"
    assert agreed[0].title == "You confirmed 2 matches as Ada Lovelace"
    assert agreed[0].detail.startswith("Sift learned from 2 faces of Ada Lovelace.")
    named = await temp_db.fetch_all(
        "SELECT kind, subject_id FROM workbench_decision_subjects WHERE decision_id = ?",
        (agreed[0].id,),
    )
    assert {(str(row["kind"]), str(row["subject_id"])) for row in named} == {
        ("person", person),
        ("asset", clip.asset.id),
        ("asset", other_clip.asset.id),
    }


async def test_naming_one_face_sift_already_put_on_her_is_an_agreement_and_one_she_has_is_nothing(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    admin = await create_user(temp_db, Role.ADMIN)
    await _matched_on_both(service, store, detector, recognizer, clip, other_clip, person)
    matched, proposed = [(await store.tracks_of(one.asset.id))[0] for one in (clip, other_clip)]
    await store.attribute(proposed.id, person, confidence=0.72, attribution=Attribution.SUGGESTED)
    _receipts, before = await written.recent(limit=1, offset=0)

    await service.confirm(matched.id, person, viewer=admin)
    await service.confirm(proposed.id, person, viewer=admin)
    await service.confirm(matched.id, person, viewer=admin)

    receipts, total = await written.recent(limit=2, offset=0)
    assert total == before + 2
    acts = {json.loads(one.payload)["act"]: one for one in receipts}
    for act, back in (
        (AGREED_WITH_MATCHES, "leaves the face Recognized by Sift, as before"),
        (AGREED_WITH_PROPOSALS, "leaves the face waiting under Needs your input, as before"),
    ):
        assert acts[act].title == "You confirmed 1 face as Ada Lovelace"
        assert back in acts[act].detail


async def test_taking_an_agreement_back_leaves_the_matches_as_matches(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    admin = await create_user(temp_db, Role.ADMIN)
    await _matched_on_both(service, store, detector, recognizer, clip, other_clip, person)
    was = (await store.tracks_of(clip.asset.id))[0].confidence
    before = len(await store.references(person))
    await service.confirm_matches(admin, person)
    receipts, _total = await written.recent(limit=5, offset=0)
    agreed = next(one for one in receipts if one.title.startswith("You confirmed"))

    assert await IdentifiedRecords(service).reverse(admin, agreed.id, agreed.payload) is True

    for one in (clip, other_clip):
        track = (await store.tracks_of(one.asset.id))[0]
        assert track.person_id == person
        assert track.attribution is Attribution.MATCHED
        assert track.confidence == was
    assert len(await store.references(person)) == before


async def test_an_agreement_a_later_decision_moved_is_not_the_undos_to_write_over(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    admin = await create_user(temp_db, Role.ADMIN)
    await _matched_on_both(service, store, detector, recognizer, clip, other_clip, person)
    await service.confirm_matches(admin, person)
    receipts, _total = await written.recent(limit=5, offset=0)
    agreed = next(one for one in receipts if one.title.startswith("You confirmed"))
    moved = (await store.tracks_of(clip.asset.id))[0]
    await store.attribute(moved.id, None, confidence=None, attribution=None)

    assert await IdentifiedRecords(service).reverse(admin, agreed.id, agreed.payload) is True

    assert (await store.tracks_of(clip.asset.id))[0].person_id is None
    assert (await store.tracks_of(other_clip.asset.id))[0].attribution is Attribution.MATCHED


async def test_a_person_this_account_may_not_be_told_about_changes_nothing(
    service: FaceService,
    temp_db: Database,
    person: str,
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)

    assert await service.confirm_matches(admin, "01M0NOSUCHPERSON000000000") == (0, 0, "")


async def test_a_person_with_nothing_matched_is_agreed_with_quietly(
    service: FaceService,
    temp_db: Database,
    person: str,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    admin = await create_user(temp_db, Role.ADMIN)

    assert await service.confirm_matches(admin, person) == (0, 0, "")
    assert (await written.recent(limit=5, offset=0))[1] == 0


async def _seen_at(
    service: FaceService,
    store: Store,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    clip: Ingested,
    person: str,
    *,
    pictures: int,
) -> Attribution | None:
    for index in range(pictures):
        await store.add_reference(
            person,
            vector=person_vector(0),
            quality=1.0,
            crop=f"reference-picture-{index}".encode(),
            origin=FaceOrigin.ADDED,
            recognizer="test-recognizer",
        )
    recognizer.rule = lambda chip: person_vector(0, variant=12)
    frame = noisy_frame(400, 300, seed=57)
    detector.placed = {0: [(draw_face(frame, x=60, y=40, size=180), 0.9)]}
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    await service.scan(clip.asset.id)
    return (await store.tracks_of(clip.asset.id))[0].attribution


async def test_a_match_at_the_middle_bar_is_only_offered_while_sift_has_little_to_go_on(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    assert (
        await _seen_at(service, store, detector, recognizer, clip, person, pictures=9)
        is Attribution.SUGGESTED
    )


async def test_the_same_match_is_attached_once_that_person_is_well_described(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    assert (
        await _seen_at(service, store, detector, recognizer, clip, person, pictures=10)
        is Attribution.MATCHED
    )


async def test_a_bar_at_the_top_of_the_scale_still_means_always_ask(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    preferences: FakePreferences,
    person: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tuning, "AUTO_APPLY_CONFIDENCE", 1.0)

    assert (
        await _seen_at(service, store, detector, recognizer, clip, person, pictures=20)
        is Attribution.SUGGESTED
    )


async def test_a_rematch_judges_each_person_at_their_own_bar(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    barely = await make_person(temp_db, "Marit Halvorsen")
    for index, (one, who) in enumerate(((clip, 0), (other_clip, 4))):
        recognizer.rule = lambda chip, who=who: person_vector(who, variant=12)
        frame = noisy_frame(400, 300, seed=70 + index)
        detector.placed = {0: [(draw_face(frame, x=60, y=40, size=180), 0.9)]}
        await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
        await service.scan(one.asset.id)
    for index in range(10):
        await store.add_reference(
            person,
            vector=person_vector(0),
            quality=1.0,
            crop=f"reference-picture-{index}".encode(),
            origin=FaceOrigin.ADDED,
            recognizer="test-recognizer",
        )
    for index in range(2):
        await store.add_reference(
            barely,
            vector=person_vector(4),
            quality=1.0,
            crop=f"other-reference-{index}".encode(),
            origin=FaceOrigin.ADDED,
            recognizer="test-recognizer",
        )

    assert await service.rematch() == 2

    well = (await store.tracks_of(clip.asset.id))[0]
    assert (well.person_id, well.attribution) == (person, Attribution.MATCHED)
    asked = (await store.tracks_of(other_clip.asset.id))[0]
    assert (asked.person_id, asked.attribution) == (barely, Attribution.SUGGESTED)


def _card(name: str | None, *kinds: Attribution | None) -> tuple[str | None, list[Sighting]]:
    faces = [
        Sighting(
            track_id=f"track-{at}",
            asset_id="asset-1",
            started_ms=0,
            ended_ms=0,
            picture_ms=0,
            person_id=None if name is None else name.lower(),
            person_name=name,
            confidence=None,
            attribution=kind,
        )
        for at, kind in enumerate(kinds)
    ]
    return (None if name is None else name.lower(), faces)


def test_the_people_who_need_an_answer_come_first_and_then_the_alphabet() -> None:
    fenn_waiting = _card("Fenn Marchetti", Attribution.SUGGESTED)
    bryn_matched = _card("Bryn Calloway", Attribution.MATCHED)
    esme_settled = _card("Esme Wrenfield", Attribution.CONFIRMED)
    ada_settled = _card("Ada Lovelace", Attribution.CONFIRMED)

    ordered = sorted([esme_settled, fenn_waiting, ada_settled, bryn_matched], key=_attention_first)

    assert [one[0] for one in ordered] == [
        "fenn marchetti",
        "ada lovelace",
        "bryn calloway",
        "esme wrenfield",
    ]


def test_the_card_with_no_name_sorts_last_inside_its_half() -> None:
    nameless = _card(None, Attribution.CONFIRMED)
    named = _card("Ada Lovelace", Attribution.CONFIRMED)

    assert [one[0] for one in sorted([nameless, named], key=_attention_first)] == [
        "ada lovelace",
        None,
    ]


async def test_agreeing_with_every_proposal_writes_a_record_that_puts_them_back(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    admin = await create_user(temp_db, Role.ADMIN)
    person_id = await make_person(temp_db, "Ada Lovelace")
    await _two_files_of_one_stranger(service, detector, recognizer, clip, other_clip)
    tracks = [
        track for asset in (clip, other_clip) for track in await store.tracks_of(asset.asset.id)
    ]
    for track in tracks:
        await store.attribute(
            track.id, person_id, confidence=0.72, attribution=Attribution.SUGGESTED
        )

    run = await service.confirm_look_alikes(admin, person_id)
    assert run.changed == 2

    receipts, _total = await written.recent(limit=5, offset=0)
    agreed = next(one for one in receipts if one.title.startswith("You confirmed"))
    assert agreed.title == "You confirmed 2 faces as Ada Lovelace"
    assert "waiting under Needs your input" in agreed.detail
    assert run.decision_id == agreed.id

    assert await IdentifiedRecords(service).reverse(admin, agreed.id, agreed.payload) is True

    for track in tracks:
        back = await store.track(track.id)
        assert back is not None
        assert back.person_id == person_id
        assert back.attribution is Attribution.SUGGESTED, (
            "a proposal agreed with goes back to being a proposal, never to being Sift's own answer"
        )
        assert back.confidence == 0.72


async def test_taking_an_agreement_back_takes_back_the_questions_it_asked_of_the_group(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    admin = await create_user(temp_db, Role.ADMIN)
    await _two_files_of_one_stranger(service, detector, recognizer, clip, other_clip)
    await service.regroup()
    pile_id = str((await store.piles(PileStatus.OPEN))[0]["id"])
    tracks = await store.pile_tracks(pile_id)
    assert len(tracks) == 2, "the fixture is meant to produce one group of two"
    person_id = await make_person(temp_db, "Ada Lovelace")
    await store.attribute(
        tracks[0].id, person_id, confidence=0.72, attribution=Attribution.SUGGESTED
    )

    run = await service.confirm_look_alikes(admin, person_id)
    assert (run.changed, run.offered) == (1, 1)
    asked = await store.track(tracks[1].id)
    assert asked is not None and asked.person_id == person_id

    receipts, _total = await written.recent(limit=5, offset=0)
    agreed = next(one for one in receipts if one.title.startswith("You confirmed"))
    assert json.loads(agreed.payload)["offered"] == [tracks[1].id]
    assert await IdentifiedRecords(service).reverse(admin, agreed.id, agreed.payload) is True

    back = await store.track(tracks[0].id)
    assert back is not None and back.person_id == person_id
    assert back.attribution is Attribution.SUGGESTED
    offered = await store.track(tracks[1].id)
    assert offered is not None and offered.person_id is None, "the group's question is taken back"


async def test_refusing_a_run_writes_a_record_that_puts_the_name_back(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    admin = await create_user(temp_db, Role.ADMIN)
    person_id = await make_person(temp_db, "Ada Lovelace")
    await _two_files_of_one_stranger(service, detector, recognizer, clip, other_clip)
    tracks = [
        track for asset in (clip, other_clip) for track in await store.tracks_of(asset.asset.id)
    ]
    for track in tracks:
        await store.attribute(
            track.id, person_id, confidence=0.61, attribution=Attribution.SUGGESTED
        )

    run = await reject_look_alikes(service, admin, person_id)
    assert run.changed == 2

    receipts, _total = await written.recent(limit=5, offset=0)
    refused = next(one for one in receipts if one.title.startswith("You said"))
    assert refused.title == "You said 2 faces are not Ada Lovelace"
    assert run.decision_id == refused.id
    kept = await faces_beside(
        temp_db, await temp_db.fetch_all("SELECT * FROM workbench_decisions", ())
    )
    assert sorted(kept[refused.id]) == sorted(
        (person_id, track.asset_id, FACE_SAID_NO) for track in tracks
    )

    assert await IdentifiedRecords(service).reverse(admin, refused.id, refused.payload) is True

    for track in tracks:
        back = await store.track(track.id)
        assert back is not None
        assert back.person_id == person_id
        assert back.attribution is Attribution.SUGGESTED
        assert back.confidence == 0.61
        assert (await store.rejections()).get(track.id) is None, (
            "a refusal left behind puts the name off again at the next pass"
        )


async def test_refusing_every_match_is_one_press_and_remembers_it(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    await _matched_on_both(service, store, detector, recognizer, clip, other_clip, person)

    assert (await reject_named(service, admin, person)).changed == 2

    for one in (clip, other_clip):
        track = (await store.tracks_of(one.asset.id))[0]
        assert track.person_id is None
        assert (await store.rejections()).get(track.id) == {person}


async def test_a_scoped_yes_confirms_only_the_named_faces_and_writes_one_receipt_for_them(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    admin = await create_user(temp_db, Role.ADMIN)
    await _matched_on_both(service, store, detector, recognizer, clip, other_clip, person)
    picked = (await store.tracks_of(clip.asset.id))[0].id

    confirmed, _references, _receipt = await service.confirm_matches(admin, person, only=[picked])

    assert confirmed == 1
    assert (await store.tracks_of(clip.asset.id))[0].attribution is Attribution.CONFIRMED
    assert (await store.tracks_of(other_clip.asset.id))[0].attribution is Attribution.MATCHED
    receipts, _total = await written.recent(limit=5, offset=0)
    agreed = [one for one in receipts if one.title.startswith("You confirmed")]
    assert len(agreed) == 1
    assert json.loads(agreed[0].payload)["track_ids"] == [picked]


async def test_a_scoped_no_refuses_only_the_named_faces_and_writes_one_receipt_for_them(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    admin = await create_user(temp_db, Role.ADMIN)
    await _matched_on_both(service, store, detector, recognizer, clip, other_clip, person)
    picked = (await store.tracks_of(clip.asset.id))[0].id

    assert (await reject_named(service, admin, person, only=[picked])).changed == 1

    assert (await store.tracks_of(clip.asset.id))[0].person_id is None
    assert (await store.tracks_of(other_clip.asset.id))[0].person_id == person
    receipts, _total = await written.recent(limit=5, offset=0)
    refused = [one for one in receipts if one.title.startswith("You said")]
    assert len(refused) == 1
    assert json.loads(refused[0].payload)["shown"] == [picked]


async def test_a_scope_naming_nothing_standing_writes_nothing(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    admin = await create_user(temp_db, Role.ADMIN)
    await _matched_on_both(service, store, detector, recognizer, clip, other_clip, person)

    assert await service.confirm_matches(admin, person, only=[]) == (0, 0, "")
    assert (
        await reject_named(service, admin, person, only=["01M0NOSUCHFACE00000000000"])
    ).changed == 0

    for one in (clip, other_clip):
        assert (await store.tracks_of(one.asset.id))[0].attribution is Attribution.MATCHED
    receipts, _total = await written.recent(limit=5, offset=0)
    assert not [one for one in receipts if one.title.startswith(("You confirmed", "You said"))]


def test_a_run_sure_of_its_faces_to_different_degrees_says_the_range() -> None:
    said = service_module._how_sure([("t1", "a1", 0.61), ("t2", "a2", 0.874), ("t3", "a1", 0.7)])
    assert said == ", between 61% and 87% sure"


def test_an_undo_says_how_many_of_its_faces_had_been_waiting_as_questions() -> None:
    one = service_module._undo_asks(1, 3)
    many = service_module._undo_asks(1200, 3000)
    assert one.startswith("Until now 1 of the faces waited under Needs your input.")
    assert many.startswith("Until now 1,200 of the faces waited under Needs your input.")
    assert many.endswith(
        "Undo clears the name from every face and asks you about every face again."
    )


async def test_with_the_feature_off_a_press_is_refused_by_the_switch_not_the_models(
    service: FaceService, preferences: FakePreferences, monkeypatch: pytest.MonkeyPatch
) -> None:
    preferences.set(face_settings.ENABLED_KEY, False)
    monkeypatch.setattr(weights, "installed", lambda _settings, weight: False)

    refused = await service.cannot_scan()

    assert refused is not None
    assert refused.startswith("Facial recognition is off.")
    assert "downloaded" not in refused


async def _somebody_else_described_as(
    store: Store, temp_db: Database, vector: Vector, name: str = "Bryn Calloway"
) -> str:
    other = await make_person(temp_db, name)
    await store.add_reference(
        other,
        vector=vector,
        quality=1.0,
        crop=f"picture of {name}".encode(),
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )
    return other


async def _successor_of(temp_db: Database, track_id: str) -> str | None:
    row = await temp_db.fetch_one(
        "SELECT successor_id FROM face_successors WHERE track_id = ?", (track_id,)
    )
    return None if row is None else str(row["successor_id"])


async def test_a_confirmation_is_not_moved_onto_a_face_now_put_on_somebody_else(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
    temp_db: Database,
) -> None:
    frame = await _one_face_named_by_a_scan(service, store, clip, detector, recognizer, person)
    (face,) = await store.tracks_of(clip.asset.id)
    await service.confirm(face.id, person)
    moved = person_vector(0, 4)
    other = await _somebody_else_described_as(store, temp_db, moved)

    recognizer.rule = lambda chip: moved
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    await service.scan(clip.asset.id, again=True)

    now = {track.id: track for track in await store.tracks_of(clip.asset.id)}
    kept = now.pop(face.id)
    assert (kept.person_id, kept.attribution) == (person, Attribution.CONFIRMED)
    (found,) = now.values()
    assert (found.person_id, found.attribution) == (other, Attribution.MATCHED)


async def test_sifts_old_name_is_not_carried_onto_a_face_now_matched_as_somebody_else(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
    temp_db: Database,
) -> None:
    frame = await _one_face_named_by_a_scan(service, store, clip, detector, recognizer, person)
    (before,) = await store.tracks_of(clip.asset.id)
    moved = person_vector(0, 4)
    other = await _somebody_else_described_as(store, temp_db, moved)

    recognizer.rule = lambda chip: moved
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    await service.scan(clip.asset.id, again=True)

    (now,) = await store.tracks_of(clip.asset.id)
    assert (now.person_id, now.attribution) == (other, Attribution.MATCHED)
    assert await _successor_of(temp_db, before.id) is None


async def test_sifts_old_name_is_not_carried_onto_a_face_somebodys_own_answer_put_back(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
    temp_db: Database,
) -> None:
    frame = await _one_face_named_by_a_scan(service, store, clip, detector, recognizer, person)
    (before,) = await store.tracks_of(clip.asset.id)
    moved = person_vector(0, 4)
    await temp_db.execute(
        "INSERT INTO face_confirmations (id, asset_id, person_id, embedding, recognizer, "
        "created_at) VALUES (?, ?, ?, ?, 'test-recognizer', 0)",
        (new_id(), clip.asset.id, person, recognize.pack(moved)),
    )

    recognizer.rule = lambda chip: moved
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    await service.scan(clip.asset.id, again=True)

    (now,) = await store.tracks_of(clip.asset.id)
    assert (now.person_id, now.attribution) == (person, Attribution.CONFIRMED)
    assert await _successor_of(temp_db, before.id) is None


async def test_a_confirmation_found_again_differently_goes_back_with_no_picture_to_hand_over(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
    temp_db: Database,
) -> None:
    frame = await _one_face_named_by_a_scan(service, store, clip, detector, recognizer, person)
    (face,) = await store.tracks_of(clip.asset.id)
    await service.confirm(face.id, person)
    await temp_db.execute(
        "DELETE FROM face_references WHERE person_id = ? AND origin = 'confirmed'", (person,)
    )

    recognizer.rule = lambda chip: person_vector(0, 4)
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    await service.scan(clip.asset.id, again=True)

    (now,) = await store.tracks_of(clip.asset.id)
    assert (now.person_id, now.attribution) == (person, Attribution.CONFIRMED)
    assert await store.reference_tracks([now.id]) == set()


async def test_a_remembered_no_goes_back_only_on_a_face_described_as_the_one_it_was_said_about(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    refused = await _one_face_recognized_as(service, store, clip, detector, recognizer, person)
    await service.reject(refused, person)

    recognizer.rule = lambda chip: person_vector(0, 4)
    await service.scan(clip.asset.id)

    (fresh,) = await store.tracks_of(clip.asset.id)
    assert fresh.id != refused
    assert (await store.rejections()).get(fresh.id) is None


async def test_an_appearance_whose_faces_have_gone_is_compared_with_nobody(
    service: FaceService, store: Store, clip: Ingested, person: str, temp_db: Database
) -> None:
    await store.add_reference(
        person,
        vector=person_vector(0),
        quality=1.0,
        crop=b"reference-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )
    track_id = new_id()
    await temp_db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, "
        "created_at) VALUES (?, ?, 0, 0, 1, 0.8, 0)",
        (track_id, clip.asset.id),
    )

    assert await service._attribute([track_id], await service.configuration()) == {}

    track = await store.track(track_id)
    assert track is not None and track.person_id is None


async def test_a_question_on_a_face_set_aside_is_not_judged_again(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
    temp_db: Database,
) -> None:
    track_id = await _one_face_recognized_as(service, store, clip, detector, recognizer, person)
    await store.attribute(
        track_id, person, confidence=0.5, attribution=Attribution.SUGGESTED, asked_by=AskedBy.MATCH
    )
    pile = new_id()
    await temp_db.execute(
        "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at) "
        "VALUES (?, 'ignored', x'00', 1, 0, 0)",
        (pile,),
    )
    await temp_db.execute("UPDATE face_tracks SET pile_id = ? WHERE id = ?", (pile, track_id))

    assert await service.rematch() == 0

    track = await store.track(track_id)
    assert track is not None
    assert (track.person_id, track.attribution, track.confidence) == (
        person,
        Attribution.SUGGESTED,
        0.5,
    )


async def test_a_question_about_somebody_with_no_pictures_to_judge_it_by_stands(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
    temp_db: Database,
) -> None:
    track_id = await _one_face_recognized_as(service, store, clip, detector, recognizer, person)
    other = await make_person(temp_db, "Bryn Calloway")
    await store.attribute(
        track_id, other, confidence=0.5, attribution=Attribution.SUGGESTED, asked_by=AskedBy.MATCH
    )

    assert await service.rematch() == 0

    track = await store.track(track_id)
    assert track is not None
    assert (track.person_id, track.attribution, track.confidence) == (
        other,
        Attribution.SUGGESTED,
        0.5,
    )


async def test_a_face_answered_while_a_rematch_runs_keeps_the_newer_answer_and_no_receipt(
    service: FaceService,
    store: Store,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    await _two_files_of_one_stranger(service, detector, recognizer, clip, other_clip)
    ada = await _somebody_else_described_as(store, temp_db, person_vector(0), "Ada Lovelace")
    bryn = await make_person(temp_db, "Bryn Calloway")
    (asked,) = await store.tracks_of(clip.asset.id)
    (nobodys,) = await store.tracks_of(other_clip.asset.id)
    await store.attribute(
        asked.id, ada, confidence=0.5, attribution=Attribution.SUGGESTED, asked_by=AskedBy.MATCH
    )
    restate = store.restate

    async def answered_first(rulings: Any) -> Any:
        for ruling in rulings:
            await store.attribute(
                ruling.track_id, bryn, confidence=1.0, attribution=Attribution.CONFIRMED
            )
        return await restate(rulings)

    monkeypatch.setattr(store, "restate", answered_first)

    assert await service.rematch() == 0

    now = await store.tracks([asked.id, nobodys.id])
    assert {(one.person_id, one.attribution) for one in now.values()} == {
        (bryn, Attribution.CONFIRMED)
    }
    _receipts, total = await written.recent(limit=5, offset=0)
    assert total == 0


async def test_undoing_sifts_match_leaves_a_face_since_given_to_somebody_else(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
    temp_db: Database,
) -> None:
    track_id = await _one_face_recognized_as(service, store, clip, detector, recognizer, person)
    other = await make_person(temp_db, "Bryn Calloway")
    await store.attribute(track_id, other, confidence=1.0, attribution=Attribution.CONFIRMED)

    assert await service.unmatch([track_id, new_id()], person) == 0

    track = await store.track(track_id)
    assert track is not None
    assert (track.person_id, track.attribution) == (other, Attribution.CONFIRMED)
