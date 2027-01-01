# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json

import numpy as np
import pytest

from sift.kernel.access import Role
from sift.kernel.audience import EVERY_ADMIN, Audience
from sift.kernel.changes import About
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.faces import (
    service_matching,
    tuning,
)
from sift.slices.faces.frames import Frame
from sift.slices.faces.models import (
    Appearance,
    Attribution,
    Box,
    Described,
    Detection,
    PileStatus,
    Quality,
    ScanStatus,
)
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.queue import IdentifiedRecords
from sift.slices.faces.service import (
    FaceService,
)
from sift.slices.faces.store import PassRecord, Store
from sift.slices.faces.tests import test_service
from sift.slices.faces.tests.conftest import (
    FakeDetector,
    FakePreferences,
    FakeRecognizer,
    RecordingReindexer,
    draw_face,
    make_person,
    noisy_frame,
    person_vector,
)
from sift.slices.faces.tests.test_groups_may_be import group, toward
from sift.slices.faces.tests.test_service import (
    Scripted,
    _two_files_of_one_stranger,
    _two_files_of_two_strangers,
    install_reader,
)
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration

clip = test_service.clip
library = test_service.library
other_clip = test_service.other_clip


async def test_two_groups_of_one_person_can_be_merged_into_one(
    service: FaceService,
    store: Store,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
) -> None:
    await _two_files_of_two_strangers(service, detector, recognizer, clip, other_clip)
    await service.regroup()
    piles = await store.piles(PileStatus.OPEN)
    assert len(piles) == 2, "two strangers should be two piles"

    keeping, folding = str(piles[0]["id"]), str(piles[1]["id"])
    moving = [track.id for track in await store.pile_tracks(folding)]
    assert await service.move_faces(moving, keeping) == keeping

    left = await store.piles(PileStatus.OPEN)
    assert [str(row["id"]) for row in left] == [keeping], "the emptied pile was not tidied away"
    assert len(await store.pile_tracks(keeping)) == 2
    assert int(left[0]["size"]) == 2, "the count on the pile was left saying what it used to hold"


async def test_grouping_two_faces_of_three_leaves_the_third_in_the_group_it_was_in(
    service: FaceService, store: Store, temp_db: Database, clip: Ingested, settings: Settings
) -> None:
    old, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.9), 3, settings)

    made = await service.move_faces(faces[1:], None)
    await service.regroup()

    held = {
        str(row["id"]): [one.id for one in await store.pile_tracks(str(row["id"]))]
        for row in await store.piles(PileStatus.OPEN)
    }
    assert held == {made: faces[1:], old: faces[:1]}


async def test_an_old_face_in_no_group_is_a_group_of_its_own_after_the_next_pass(
    service: FaceService, store: Store, temp_db: Database, clip: Ingested, settings: Settings
) -> None:
    _gone, old = await group(temp_db, store, service, clip.asset.id, toward(a1=0.9), 1, settings)
    await temp_db.execute("UPDATE face_tracks SET pile_id = NULL WHERE id = ?", (old[0],))
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.9), 2, settings)

    await service.move_faces(faces, None)
    assert [int(row["size"]) for row in await store.piles(PileStatus.OPEN)] == [2]

    await service.regroup()
    assert sorted(int(row["size"]) for row in await store.piles(PileStatus.OPEN)) == [1, 2]


async def test_a_merge_survives_the_next_regrouping(
    service: FaceService,
    store: Store,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
) -> None:
    await _two_files_of_two_strangers(service, detector, recognizer, clip, other_clip)
    await service.regroup()
    piles = await store.piles(PileStatus.OPEN)
    keeping, folding = str(piles[0]["id"]), str(piles[1]["id"])
    await service.move_faces([track.id for track in await store.pile_tracks(folding)], keeping)

    await service.regroup()

    left = await store.piles(PileStatus.OPEN)
    assert [str(row["id"]) for row in left] == [keeping], "the merge was undone by regrouping"
    assert len(await store.pile_tracks(keeping)) == 2


async def test_a_merge_survives_its_files_being_scanned_again(
    service: FaceService,
    store: Store,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
) -> None:
    await _two_files_of_two_strangers(service, detector, recognizer, clip, other_clip)
    await service.regroup()
    piles = await store.piles(PileStatus.OPEN)
    keeping, folding = str(piles[0]["id"]), str(piles[1]["id"])
    await service.move_faces([track.id for track in await store.pile_tracks(folding)], keeping)

    recognizer.rule = lambda chip: person_vector(0)
    await service.scan(clip.asset.id)
    recognizer.rule = lambda chip: person_vector(1)
    await service.scan(other_clip.asset.id)

    assert [str(row["id"]) for row in await store.piles(PileStatus.OPEN)] == [keeping]
    assert len(await store.pile_tracks(keeping)) == 2, "the faces did not come back together"


async def test_faces_split_out_of_a_group_stay_out_of_it(
    service: FaceService,
    store: Store,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
) -> None:
    await _two_files_of_one_stranger(service, detector, recognizer, clip, other_clip)
    await service.regroup()
    pile_id = str((await store.piles(PileStatus.OPEN))[0]["id"])
    tracks = await store.pile_tracks(pile_id)
    assert len(tracks) == 2

    made = await service.move_faces([tracks[0].id], None)
    assert made is not None and made != pile_id

    await service.regroup()
    await service.scan(clip.asset.id)
    await service.scan(other_clip.asset.id)

    piles = {str(row["id"]) for row in await store.piles(PileStatus.OPEN)}
    assert made in piles, "the group split out was thrown away"
    assert len(await store.pile_tracks(made)) == 1, "the face did not stay on its own"


async def test_moving_a_face_on_forgets_where_it_was_moved_to_before(
    service: FaceService,
    store: Store,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
) -> None:
    await _two_files_of_one_stranger(service, detector, recognizer, clip, other_clip)
    await service.regroup()
    pile_id = str((await store.piles(PileStatus.OPEN))[0]["id"])
    tracks = await store.pile_tracks(pile_id)

    split = await service.move_faces([tracks[0].id], None)
    assert split is not None
    moved_back = [track.id for track in await store.pile_tracks(split)]
    assert await service.move_faces(moved_back, pile_id) == pile_id

    await service.scan(clip.asset.id)
    await service.scan(other_clip.asset.id)

    piles = {str(row["id"]) for row in await store.piles(PileStatus.OPEN)}
    assert split not in piles, "the face went back to the group it had been moved out of"
    assert len(await store.pile_tracks(pile_id)) == 2


async def test_a_name_is_matched_to_somebody_who_exists_before_one_is_created(
    service: FaceService, temp_db: Database
) -> None:
    existing = await make_person(temp_db, "Ada Lovelace")

    assert await service.person_named("ada lovelace", by="who-typed-it") == (existing, False)
    made, new = await service.person_named("Grace Hopper", by="who-typed-it")
    assert new
    assert made is not None and made != existing
    assert await service.person_named("GRACE HOPPER", by="who-typed-it") == (made, False)
    assert await service.person_named("   ", by="who-typed-it") == (None, False)


async def test_a_name_two_people_share_is_whoever_of_them_may_be_shown(
    service: FaceService, temp_db: Database
) -> None:
    both = {await make_person(temp_db, "Ada Lovelace") for _ in range(2)}
    for one in both:

        async def shown(person_id: str, only: str = one) -> bool:
            return person_id == only

        assert await service.person_named("Ada Lovelace", by="somebody", shown=shown) == (
            one,
            False,
        )


async def test_adding_a_person_matches_the_library_without_opening_a_file(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    temp_db: Database,
) -> None:
    frame = noisy_frame(400, 300, seed=7)
    box = draw_face(frame, x=60, y=40, size=180)
    detector.placed = {0: [(box, 0.9)]}
    recognizer.rule = lambda chip: person_vector(3)
    reader = Scripted([Frame(pixels=frame, timestamp_ms=0)])
    await install_reader(service, reader)

    await service.scan(clip.asset.id)
    assert reader.opens == 1
    opens_after_scan = reader.opens
    describes_after_scan = recognizer.calls

    later = await make_person(temp_db, "Katherine Johnson")
    await store.add_reference(
        later,
        vector=person_vector(3),
        quality=1.0,
        crop=b"reference-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )

    attributed = await service.rematch()

    assert attributed == 1
    assert reader.opens == opens_after_scan
    assert recognizer.calls == describes_after_scan
    assert (await store.tracks_of(clip.asset.id))[0].person_id == later


async def test_a_rematch_that_attaches_anybody_says_so_once(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said: list[tuple[Audience, About]] = []
    monkeypatch.setattr(
        service_matching,
        "announce_now",
        lambda audience, about: said.append((audience, about)),
    )
    frame = noisy_frame(400, 300, seed=11)
    box = draw_face(frame, x=60, y=40, size=180)
    detector.placed = {0: [(box, 0.9)]}
    recognizer.rule = lambda chip: person_vector(3)
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    await service.scan(clip.asset.id)

    later = await make_person(temp_db, "Marit Halvorsen")
    await store.add_reference(
        later,
        vector=person_vector(3),
        quality=1.0,
        crop=b"reference-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )

    assert await service.rematch() == 1

    assert said == [(EVERY_ADMIN, About.LIBRARY)]


async def test_a_rematch_that_attaches_anybody_says_how_sure_it_was(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    temp_db: Database,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    frame = noisy_frame(400, 300, seed=11)
    box = draw_face(frame, x=60, y=40, size=180)
    detector.placed = {0: [(box, 0.9)]}
    recognizer.rule = lambda chip: person_vector(3)
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    await service.scan(clip.asset.id)

    later = await make_person(temp_db, "Marit Halvorsen")
    await store.add_reference(
        later,
        vector=person_vector(3),
        quality=1.0,
        crop=b"reference-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )

    assert await service.rematch() == 1

    (receipts, _total) = await written.recent(limit=1, offset=0)
    assert receipts[0].title == "Sift recognized 1 more face as Marit Halvorsen, 100% sure"


async def test_a_match_made_during_a_scan_is_written_down_too(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
    temp_db: Database,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    frame = noisy_frame(400, 300, seed=13)
    box = draw_face(frame, x=60, y=40, size=180)
    detector.placed = {0: [(box, 0.9)]}
    recognizer.rule = lambda chip: person_vector(0)
    await store.add_reference(
        person,
        vector=person_vector(0),
        quality=1.0,
        crop=b"reference-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))

    await service.scan(clip.asset.id)

    receipts, total = await written.recent(limit=5, offset=0)
    assert total == 1
    assert receipts[0].queue == "identified"
    assert receipts[0].title == "Sift recognized Ada Lovelace in clip.mp4, 100% sure"
    assert receipts[0].detail.startswith(
        "1 face was named by comparing the face with 1 reference picture of Ada"
    )
    stored = await temp_db.fetch_one(
        "SELECT payload FROM workbench_decisions WHERE id = ?", (receipts[0].id,)
    )
    assert stored is not None and json.loads(stored["payload"])["reference_pictures"] == 1
    named = await temp_db.fetch_all(
        "SELECT kind, subject_id FROM workbench_decision_subjects WHERE decision_id = ?"
        " ORDER BY kind",
        (receipts[0].id,),
    )
    assert [(str(row["kind"]), str(row["subject_id"])) for row in named] == [
        ("asset", clip.asset.id),
        ("person", person),
    ]


async def test_the_receipt_a_scan_writes_is_that_files_share_and_nobody_elses(
    service: FaceService,
    store: Store,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
    temp_db: Database,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    frame = noisy_frame(400, 300, seed=14)
    box = draw_face(frame, x=60, y=40, size=180)
    detector.placed = {0: [(box, 0.9)]}
    recognizer.rule = lambda chip: person_vector(0)
    await store.add_reference(
        person,
        vector=person_vector(0),
        quality=1.0,
        crop=b"reference-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    await service.scan(clip.asset.id)
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    await service.scan(other_clip.asset.id)

    receipts, total = await written.recent(limit=5, offset=0)
    assert total == 2
    here = {track.id for track in await store.tracks_of(clip.asset.id)}
    for_clip = [one for one in receipts if set(json.loads(one.payload)["track_ids"]) == here]
    assert len(for_clip) == 1
    payload = json.loads(for_clip[0].payload)
    assert payload["person_id"] == person

    admin = await create_user(temp_db, Role.ADMIN)
    taken = await IdentifiedRecords(service).reverse(admin, for_clip[0].id, for_clip[0].payload)

    assert taken is True

    assert (await store.tracks_of(clip.asset.id))[0].attribution is Attribution.SUGGESTED
    assert (await store.tracks_of(other_clip.asset.id))[0].attribution is Attribution.MATCHED
    assert (await store.tracks_of(other_clip.asset.id))[0].person_id == person


async def test_a_rematch_that_only_proposes_says_nothing(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    preferences: FakePreferences,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said: list[tuple[Audience, About]] = []
    monkeypatch.setattr(
        service_matching,
        "announce_now",
        lambda audience, about: said.append((audience, about)),
    )
    frame = noisy_frame(400, 300, seed=12)
    box = draw_face(frame, x=60, y=40, size=180)
    detector.placed = {0: [(box, 0.9)]}
    recognizer.rule = lambda chip: person_vector(0, variant=2)
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    await service.scan(clip.asset.id)

    later = await make_person(temp_db, "Marit Halvorsen")
    monkeypatch.setattr(tuning, "AUTO_APPLY_CONFIDENCE", 0.99)
    await store.add_reference(
        later,
        vector=person_vector(0),
        quality=1.0,
        crop=b"reference-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )

    assert await service.rematch() == 1

    assert (await store.tracks_of(clip.asset.id))[0].attribution is Attribution.SUGGESTED
    assert said == []


async def test_a_confirmed_face_becomes_one_of_that_persons_references(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    frame = noisy_frame(400, 300, seed=9)
    box = draw_face(frame, x=60, y=40, size=180)
    detector.placed = {0: [(box, 0.9)]}
    recognizer.rule = lambda chip: person_vector(1)
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))

    await service.scan(clip.asset.id)
    track = (await store.tracks_of(clip.asset.id))[0]

    await service.confirm(track.id, person)

    references = await store.references(person)
    assert len(references) == 1
    assert 0.0 < references[0].quality < 1.0
    assert (await store.track(track.id)).attribution is Attribution.CONFIRMED  # type: ignore[union-attr]


async def test_a_face_refused_as_her_is_not_named_with_her_group(
    service: FaceService,
    store: Store,
    temp_db: Database,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    clip: Ingested,
    other_clip: Ingested,
) -> None:
    await _two_files_of_one_stranger(service, detector, recognizer, clip, other_clip)
    await service.regroup()
    pile_id = str((await store.piles(PileStatus.OPEN))[0]["id"])
    tracks = await store.pile_tracks(pile_id)
    assert len(tracks) == 2, "the fixture is meant to produce one group of two"
    person_id = await make_person(temp_db, "Ada")
    await store.reject(tracks[1].id, person_id)

    named, offered = await service.name_with_their_group([tracks[0].id], person_id)

    assert (named, offered) == (1, 0)
    refused = await store.track(tracks[1].id)
    assert refused is not None and refused.person_id is None


async def test_a_match_below_the_attaching_line_is_offered_rather_than_applied(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    preferences: FakePreferences,
    person: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tuning, "AUTO_APPLY_CONFIDENCE", 0.99)
    frame = noisy_frame(400, 300, seed=11)
    box = draw_face(frame, x=60, y=40, size=180)
    detector.placed = {0: [(box, 0.9)]}
    recognizer.rule = lambda chip: person_vector(0, variant=2)
    await store.add_reference(
        person,
        vector=person_vector(0),
        quality=1.0,
        crop=b"reference-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))

    await service.scan(clip.asset.id)

    track = (await store.tracks_of(clip.asset.id))[0]
    assert track.attribution is Attribution.SUGGESTED
    assert track.person_id == person
    row = await store.database.fetch_one(
        "SELECT asked_by FROM face_tracks WHERE id = ?", (track.id,)
    )
    assert row is not None and row["asked_by"] == "match"


async def test_a_suggestion_from_a_rematch_does_not_take_a_persons_cover(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    preferences: FakePreferences,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frame = noisy_frame(400, 300, seed=7)
    box = draw_face(frame, x=60, y=40, size=180)
    detector.placed = {0: [(box, 0.9)]}
    recognizer.rule = lambda chip: person_vector(0, variant=2)
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    await service.scan(clip.asset.id)

    later = await make_person(temp_db, "Katherine Johnson")
    monkeypatch.setattr(tuning, "AUTO_APPLY_CONFIDENCE", 0.99)
    await store.add_reference(
        later,
        vector=person_vector(0),
        quality=1.0,
        crop=b"reference-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )

    await service.rematch()

    assert (await store.tracks_of(clip.asset.id))[0].attribution is Attribution.SUGGESTED
    row = await temp_db.fetch_one("SELECT cover_track_id FROM people WHERE id = ?", (later,))
    assert row is not None and row["cover_track_id"] is None


async def test_an_appearance_is_matched_by_its_clearest_face_not_its_last_one(
    service: FaceService, store: Store, clip: Ingested, person: str
) -> None:
    await store.add_reference(
        person,
        vector=person_vector(0),
        quality=1.0,
        crop=b"reference-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )
    track_id = (
        await store.replace_pass(
            clip.asset.id,
            [
                Appearance(
                    started_ms=0,
                    ended_ms=1000,
                    seen_in=2,
                    quality=0.9,
                    faces=(
                        _described(0, quality=0.9, vector=person_vector(0)),
                        _described(1000, quality=0.1, vector=person_vector(4)),
                    ),
                )
            ],
            [[b"\xff\xd8\xff clear", b"\xff\xd8\xff poor"]],
            PassRecord(
                status=ScanStatus.NONE_IDENTIFIED,
                depth="fast",
                coverage=1.0,
                frames_sampled=2,
                detector="test-detector",
                recognizer="test-recognizer",
                settings_digest="abcd1234",
            ),
        )
    )[0]

    await service._attribute([track_id], await service.configuration())

    attributed = await store.track(track_id)
    assert attributed is not None
    assert attributed.person_id == person

    await store.attribute(track_id, None, confidence=None, attribution=None)
    await service.rematch()
    rematched = await store.track(track_id)
    assert rematched is not None
    assert rematched.person_id == person


def _described(timestamp_ms: int, *, quality: float, vector: tuple[float, ...]) -> Described:
    return Described(
        detection=Detection(
            box=Box(x=10, y=10, width=100, height=100),
            score=0.9,
            landmarks=((1.0, 1.0),) * 5,
            timestamp_ms=timestamp_ms,
        ),
        quality=Quality(pixels=100, sharpness=500.0, frontality=0.9, score=quality, accepted=True),
        vector=vector,
        chip=np.zeros((1, 1, 3), dtype=np.uint8),
    )


async def people_on(database: Database, asset_id: str) -> list[str]:
    rows = await database.fetch_all(
        "SELECT person_id FROM asset_people WHERE asset_id = ?", (asset_id,)
    )
    return [str(row["person_id"]) for row in rows]


async def test_confirming_a_face_puts_that_person_on_the_file_and_tells_the_search_box(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    reindexer: RecordingReindexer,
    temp_db: Database,
    person: str,
) -> None:
    frame = noisy_frame(400, 300, seed=11)
    box = draw_face(frame, x=60, y=40, size=180)
    detector.placed = {0: [(box, 0.9)]}
    recognizer.rule = lambda chip: person_vector(1)
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    await service.scan(clip.asset.id)
    track = (await store.tracks_of(clip.asset.id))[0]
    reindexer.touched_ids.clear()

    await service.confirm(track.id, person)

    assert await people_on(temp_db, clip.asset.id) == [person]
    assert reindexer.touched_ids == [clip.asset.id]


async def test_rejecting_the_only_face_takes_the_person_back_off_the_file(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    reindexer: RecordingReindexer,
    temp_db: Database,
    person: str,
) -> None:
    frame = noisy_frame(400, 300, seed=12)
    box = draw_face(frame, x=60, y=40, size=180)
    detector.placed = {0: [(box, 0.9)]}
    recognizer.rule = lambda chip: person_vector(1)
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    await service.scan(clip.asset.id)
    track = (await store.tracks_of(clip.asset.id))[0]
    await service.confirm(track.id, person)
    assert await people_on(temp_db, clip.asset.id) == [person]
    reindexer.touched_ids.clear()

    await service.reject(track.id, person)

    assert await people_on(temp_db, clip.asset.id) == []
    assert reindexer.touched_ids == [clip.asset.id]


async def test_a_file_whose_people_did_not_change_is_not_reindexed(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    reindexer: RecordingReindexer,
) -> None:
    frame = noisy_frame(400, 300, seed=13)
    box = draw_face(frame, x=60, y=40, size=180)
    detector.placed = {0: [(box, 0.9)]}
    recognizer.rule = lambda chip: person_vector(2)
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))

    await service.scan(clip.asset.id)

    assert reindexer.touched_ids == [], "nobody was attributed, so nothing about the file changed"


async def test_deleting_everything_tells_the_index_about_the_files_it_renamed(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    reindexer: RecordingReindexer,
    temp_db: Database,
    person: str,
) -> None:
    frame = noisy_frame(400, 300, seed=14)
    box = draw_face(frame, x=60, y=40, size=180)
    detector.placed = {0: [(box, 0.9)]}
    recognizer.rule = lambda chip: person_vector(1)
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    await service.scan(clip.asset.id)
    track = (await store.tracks_of(clip.asset.id))[0]
    await service.confirm(track.id, person)
    reindexer.touched_ids.clear()
    reindexer.bulk_calls.clear()

    await service.forget_everything(actor=Actor.sift("faces"))

    assert await people_on(temp_db, clip.asset.id) == []
    assert reindexer.bulk_calls == [(clip.asset.id,)]
