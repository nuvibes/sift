# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import threading
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository, Role
from sift.kernel.access.history_events import events_of_entity
from sift.kernel.config import Settings
from sift.kernel.content import (
    ContentStore,
    DerivativeKind,
    Ingested,
    Root,
    VerdictProduct,
)
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.kernel.ingress import Origin, verify_ingress
from sift.kernel.ledger import Actor
from sift.slices.faces import (
    recognize,
    store_grouping,
    store_piles,
    store_records,
    store_removals,
    tracking,
)
from sift.slices.faces.models import (
    Appearance,
    Attribution,
    Box,
    Described,
    Detection,
    NamedBy,
    PileStatus,
    Quality,
    ScanStatus,
)
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import PassRecord, Remeasured, Store
from sift.slices.faces.tests.conftest import CORPUS, make_person, person_vector
from sift.slices.faces.tuning import QUALITY_VERSION
from sift.testing.fixtures import Actors, create_user
from sift.testing.writes import Writes

pytestmark = pytest.mark.integration

NO_SUCH_PILE = "01HX0000000000000000000099"


def an_appearance(timestamp_ms: int = 0, who: int = 0) -> Appearance:
    detection = Detection(
        box=Box(x=10, y=10, width=100, height=100),
        score=0.9,
        landmarks=((1.0, 1.0),) * 5,
        timestamp_ms=timestamp_ms,
    )
    quality = Quality(pixels=100, sharpness=500.0, frontality=0.9, score=0.8, accepted=True)
    return Appearance(
        started_ms=timestamp_ms,
        ended_ms=timestamp_ms,
        seen_in=1,
        quality=0.8,
        faces=(
            Described(
                detection=detection,
                quality=quality,
                vector=person_vector(who),
                chip=np.zeros((1, 1, 3), dtype=np.uint8),
            ),
        ),
    )


async def test_one_description_per_appearance_is_taken_and_it_is_the_best(
    store: Store, clip: Ingested
) -> None:
    one = an_appearance(0)
    several = Appearance(
        started_ms=0,
        ended_ms=1000,
        seen_in=3,
        quality=0.8,
        faces=(one.faces[0], one.faces[0], one.faces[0]),
    )
    await store.replace_pass(
        clip.asset.id,
        [several],
        [[b"\xff\xd8\xff one", b"\xff\xd8\xff two", b"\xff\xd8\xff three"]],
        PassRecord(
            status=ScanStatus.NONE_IDENTIFIED,
            depth="fast",
            coverage=1.0,
            frames_sampled=3,
            detector="test-detector",
            recognizer="test-recognizer",
            settings_digest="abcd1234",
        ),
    )

    assert len(await store.appearance_vectors(clip.asset.id)) == 1


async def record(
    store: Store, asset_id: str, count: int = 1, *, distinct: bool = False
) -> list[str]:
    appearances = [
        an_appearance(index * 1000, who=index * 2 if distinct else 0) for index in range(count)
    ]
    return await store.replace_pass(
        asset_id,
        appearances,
        [
            [b"\xff\xd8\xff picture %d" % index if distinct else b"\xff\xd8\xff picture"]
            for index in range(len(appearances))
        ],
        PassRecord(
            status=ScanStatus.NONE_IDENTIFIED,
            depth="fast",
            coverage=1.0,
            frames_sampled=count,
            detector="test-detector",
            recognizer="test-recognizer",
            settings_digest="abcd1234",
        ),
    )


async def test_a_crop_from_a_file_the_viewer_may_not_see_is_not_served(
    service: FaceService,
    store: Store,
    access: Repository,
    temp_db: Database,
    clip: Ingested,
) -> None:
    track_id = (await record(store, clip.asset.id))[0]
    admin = await create_user(temp_db, Role.ADMIN)
    guest = await create_user(temp_db, Role.GUEST)

    assert await service.may_see_crop(admin, track_id) is True
    assert await service.may_see_crop(guest, track_id) is False


async def test_a_face_that_does_not_exist_is_not_served_to_anybody(
    service: FaceService, temp_db: Database
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)

    assert await service.may_see_crop(admin, "no-such-face") is False


async def test_a_pass_writes_its_faces_their_pictures_and_where_it_got_to(
    store: Store, clip: Ingested
) -> None:
    track_ids = await record(store, clip.asset.id, count=2)

    assert len(track_ids) == 2
    scan = await store.scan_of(clip.asset.id)
    assert scan is not None
    assert scan.status is ScanStatus.NONE_IDENTIFIED
    assert scan.coverage == 1.0
    assert scan.detector == "test-detector"
    assert scan.settings_digest == "abcd1234"
    faces = await store.faces_of(track_ids[0])
    assert len(faces) == 1
    assert store.resolve(faces[0].crop_path).is_file()


async def test_every_appearances_faces_come_back_in_one_read(store: Store, clip: Ingested) -> None:
    track_ids = await record(store, clip.asset.id, count=3)

    together = await store.faces_of_many(track_ids)

    assert set(together) == set(track_ids)
    for track_id in track_ids:
        assert [face.id for face in together[track_id]] == [
            face.id for face in await store.faces_of(track_id)
        ]


async def test_an_appearance_nobody_has_faces_for_is_simply_absent(
    store: Store, clip: Ingested
) -> None:
    track_ids = await record(store, clip.asset.id, count=1)

    together = await store.faces_of_many([*track_ids, "no-such-appearance"])

    assert "no-such-appearance" not in together
    assert len(together) == 1


async def test_asking_for_the_same_appearance_twice_reads_it_once(
    store: Store, clip: Ingested
) -> None:
    track_ids = await record(store, clip.asset.id, count=1)

    together = await store.faces_of_many([track_ids[0], track_ids[0]])

    assert len(together[track_ids[0]]) == len(await store.faces_of(track_ids[0]))


async def test_a_second_pass_replaces_the_first_rather_than_adding_to_it(
    store: Store, clip: Ingested
) -> None:
    await record(store, clip.asset.id, count=3)
    await record(store, clip.asset.id, count=1)

    assert len(await store.tracks_of(clip.asset.id)) == 1


async def test_a_pass_that_writes_a_picture_where_the_last_one_was_keeps_it(
    store: Store, clip: Ingested, monkeypatch: pytest.MonkeyPatch
) -> None:
    await record(store, clip.asset.id, count=1)
    first = [
        store.resolve(face.crop_path)
        for face in await store.faces_of((await store.tracks_of(clip.asset.id))[0].id)
    ]

    from sift.kernel import ids

    real = ids.new_id
    handed_out = iter([real(), *(path.stem for path in first)])
    monkeypatch.setattr("sift.slices.faces.store_found.new_id", lambda: next(handed_out, real()))
    await record(store, clip.asset.id, count=1)

    assert first[0].is_file()


async def test_removing_many_faces_rests_between_two_writes(
    store: Store, clip: Ingested, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    track_ids = await record(store, clip.asset.id, count=3)

    class Paced(PagePacer):
        def held(self, held_ms: float, *, carried: int | None = None) -> None:
            self.pause = 0.0123

    rested: list[float] = []
    real = asyncio.sleep

    async def sleep(seconds: float) -> None:
        rested.append(seconds)
        await real(seconds)

    monkeypatch.setattr(store_removals, "FILED_FIRST", 1)
    monkeypatch.setattr(store_removals, "PagePacer", Paced)
    monkeypatch.setattr(asyncio, "sleep", sleep)
    writes = Writes(temp_db, monkeypatch)

    assert await store.remove_faces(track_ids) == 3

    assert writes.opened == 3
    assert rested.count(0.0123) == 2
    assert await store.tracks_of(clip.asset.id) == []


async def test_removing_a_face_from_a_file_with_no_scan_row_is_not_an_error(
    store: Store, clip: Ingested
) -> None:
    track_ids = await record(store, clip.asset.id, count=1)
    await store._db.execute("DELETE FROM face_scans WHERE asset_id = ?", (clip.asset.id,))

    assert await store.remove_faces(track_ids) == 1


async def test_removing_an_appearance_seen_in_several_frames_records_it_once(
    store: Store, clip: Ingested
) -> None:
    one = an_appearance(0)
    several = Appearance(
        started_ms=0,
        ended_ms=1000,
        seen_in=3,
        quality=0.8,
        faces=(one.faces[0], one.faces[0], one.faces[0]),
    )
    track_ids = await store.replace_pass(
        clip.asset.id,
        [several],
        [[b"\xff\xd8\xff one", b"\xff\xd8\xff two", b"\xff\xd8\xff three"]],
        PassRecord(
            status=ScanStatus.NONE_IDENTIFIED,
            depth="fast",
            coverage=1.0,
            frames_sampled=3,
            detector="test-detector",
            recognizer="test-recognizer",
            settings_digest="abcd1234",
        ),
    )

    assert await store.remove_faces(track_ids) == 1

    assert len(await store.removals_for(clip.asset.id, "test-recognizer")) == 1
    assert await store.removals_for(clip.asset.id, "another-model") == [], (
        "a removal is a description, and only comparable with the model that made it"
    )
    assert not any(store.detected_root.rglob("*.jpg"))


async def test_each_persons_newest_faces_come_first_and_one_run_crowds_out_nobody(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    track_ids = await record(store, clip.asset.id, count=5)
    busy = await make_person(temp_db, "Ada Lovelace")
    quiet = await make_person(temp_db, "Grace Hopper")
    await store.attribute(track_ids[0], quiet, confidence=0.9, attribution=Attribution.MATCHED)
    for track_id in track_ids[1:]:
        await store.attribute(track_id, busy, confidence=0.9, attribution=Attribution.MATCHED)
    await temp_db.execute("UPDATE face_tracks SET attributed_at = 10 WHERE person_id = ?", (quiet,))
    for moment, track_id in enumerate(track_ids[1:], start=20):
        await temp_db.execute(
            "UPDATE face_tracks SET attributed_at = ? WHERE id = ?", (moment, track_id)
        )

    heads = await store.attributed_heads([busy, quiet], attribution=None, each=2)

    assert [track.id for track in heads] == [track_ids[4], track_ids[3], track_ids[0]]
    only_confirmed = await store.attributed_heads(
        [busy, quiet], attribution=Attribution.CONFIRMED, each=2
    )
    assert only_confirmed == []
    page = await store.attributed_page([busy], attribution=None, limit=2, offset=2)
    assert [track.id for track in page] == [track_ids[2], track_ids[1]]


async def test_taking_a_person_off_takes_their_faces_off_the_wall(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    (track_id,) = await record(store, clip.asset.id, count=1)
    person = await make_person(temp_db, "Ada Lovelace")
    await store.attribute(track_id, person, confidence=0.9, attribution=Attribution.MATCHED)
    assert [track.id for track in await store.surest_matched(person, limit=5, offset=0)] == [
        track_id
    ]

    await store.attribute(track_id, None, confidence=None, attribution=None)

    assert await store.attributed_heads([person], attribution=None, each=5) == []
    assert await store.surest_matched(person, limit=5, offset=0) == []


async def test_removing_nothing_asks_the_database_nothing(store: Store) -> None:
    assert await store.remove_faces([]) == 0
    assert await store.assets_of([]) == []


async def test_a_file_that_has_never_been_scanned_has_no_row_at_all(
    store: Store, clip: Ingested
) -> None:
    assert await store.scan_of(clip.asset.id) is None
    assert await store.unsettled_among([clip.asset.id], "any-digest") == {clip.asset.id}


async def test_which_of_these_files_still_need_looking_at(
    store: Store, clip: Ingested, other_clip: Ingested, content_store: ContentStore
) -> None:
    await store.replace_pass(clip.asset.id, [], [], a_pass_record())
    for one in (clip, other_clip):
        await content_store.record_probe(one.asset.id, width=16, height=16, duration_ms=1000)

    assert await store.unsettled_among([clip.asset.id, "never-seen"], "abcd1234") == {"never-seen"}
    assert await store.unsettled_among(
        [clip.asset.id], "another-tuning", shape="deeper", density=1.0
    ) == {clip.asset.id}
    assert await store.unsettled_among([], "abcd1234") == set()

    both = [clip.asset.id, other_clip.asset.id]
    for digest, shape, density in (("abcd1234", "", 0.0), ("another-tuning", "deeper", 1.0)):
        page = await store.unsettled_among(both, digest, shape=shape, density=density)
        counted = await content_store.count_lacking(
            [store.lack(digest, shape=shape, density=density)]
        )
        assert counted.each == (len(page),), (digest, shape, density)


async def test_the_backlog_says_why_each_file_wants_a_look_and_adds_up_to_the_whole_rule(
    service: FaceService,
    store: Store,
    clip: Ingested,
    other_clip: Ingested,
    content_store: ContentStore,
    temp_db: Database,
) -> None:
    for one in (clip, other_clip):
        await content_store.record_probe(one.asset.id, width=16, height=16, duration_ms=1000)
    configured = await service.configuration()
    current = replace(
        a_pass_record(),
        settings_digest=configured.digest,
        settings_shape=configured.shape,
        settings_density=configured.density,
    )
    await store.replace_pass(clip.asset.id, [], [], current)

    async def counted() -> tuple[int, int, int]:
        never, before = await service.backlog()
        whole = await content_store.count_lacking(
            [
                replace(
                    store.lack(
                        configured.digest, shape=configured.shape, density=configured.density
                    ),
                    product=VerdictProduct.FACES.value,
                )
            ]
        )
        return never, before, whole.each[0]

    assert await counted() == (1, 0, 1), "one never scanned, one scanned under the rule in force"
    await temp_db.execute(
        "UPDATE face_scans SET quality_version = ? WHERE asset_id = ?",
        (QUALITY_VERSION - 1, clip.asset.id),
    )
    assert await counted() == (1, 1, 2), "an older quality rule is the second reason"
    await content_store.record_verdict(
        other_clip.asset.id, VerdictProduct.FACES, code="no_copy", reason="gone"
    )
    assert await counted() == (0, 1, 1), "a file given up on is not waiting to be looked at"


async def test_the_best_description_of_each_appearance_is_what_matching_reads(
    store: Store, clip: Ingested
) -> None:
    track_ids = await record(store, clip.asset.id, count=2)

    best = await store.best_face_per_track()

    assert sorted(track_id for track_id, _ in best) == sorted(track_ids)


async def test_deleting_a_file_takes_its_faces_with_it(
    store: Store, content_store: ContentStore, clip: Ingested, temp_db: Database
) -> None:
    await record(store, clip.asset.id)

    await temp_db.execute("DELETE FROM assets WHERE id = ?", (clip.asset.id,))

    assert await store.tracks_of(clip.asset.id) == []
    assert await store.scan_of(clip.asset.id) is None


async def test_the_same_picture_offered_twice_for_one_person_is_one_reference(
    store: Store, temp_db: Database
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")

    first = await store.add_reference(
        person,
        vector=person_vector(0),
        quality=0.9,
        crop=b"a picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )
    second = await store.add_reference(
        person,
        vector=person_vector(0),
        quality=0.9,
        crop=b"a picture",
        origin=FaceOrigin.PACK,
        recognizer="test-recognizer",
    )

    assert first is not None
    assert second is None
    assert len(await store.references(person)) == 1


async def test_a_batch_of_references_lands_in_one_go_under_the_same_identity_rule(
    store: Store, temp_db: Database
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")
    await store.add_reference(
        person,
        vector=person_vector(0),
        quality=0.9,
        crop=b"already here",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )

    added = await store.add_references(
        person,
        [
            (person_vector(0), 0.9, b"already here", None, None),
            (person_vector(1), 0.8, b"a new picture", None, 120),
            (person_vector(2), 0.7, None, "stated-identity", None),
            (person_vector(2), 0.7, None, "stated-identity", None),
        ],
        origin=FaceOrigin.PACK,
        recognizer="test-recognizer",
    )

    assert added == 2
    held = await store.references(person)
    assert len(held) == 3
    assert sum(1 for path in store.reference_root.rglob("*.jpg")) == 2, "one picture per face"
    with pytest.raises(ValueError, match="either a picture"):
        await store.add_references(
            person,
            [(person_vector(3), 0.5, None, None, None)],
            origin=FaceOrigin.PACK,
            recognizer="r",
        )


async def test_a_reference_of_numbers_alone_has_nothing_to_show_and_still_matches(
    store: Store, temp_db: Database
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")

    reference_id = await store.add_reference(
        person,
        vector=person_vector(0),
        quality=0.9,
        crop=None,
        digest="a-stated-identity",
        origin=FaceOrigin.PACK,
        recognizer="test-recognizer",
    )

    assert reference_id is not None
    assert await store.reference_picture(reference_id) is None
    assert len(await store.references(person)) == 1


async def test_a_reference_needs_either_a_picture_or_the_identity_of_one(
    store: Store, temp_db: Database
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")

    with pytest.raises(ValueError, match="either its picture or the identity"):
        await store.add_reference(
            person,
            vector=person_vector(0),
            quality=0.9,
            crop=None,
            origin=FaceOrigin.PACK,
            recognizer="test-recognizer",
        )


async def test_removing_a_persons_references_takes_their_pictures_too(
    store: Store, temp_db: Database
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")
    reference_id = await store.add_reference(
        person,
        vector=person_vector(0),
        quality=0.9,
        crop=b"a picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )
    assert reference_id is not None
    on_disk = store.crop_path(store.reference_root, reference_id)
    assert on_disk.is_file()

    removed = await store.remove_references(person_id=person)

    assert removed == 1
    assert not on_disk.exists()


async def test_removing_references_needs_to_be_told_whose(store: Store) -> None:
    with pytest.raises(ValueError, match="needs a person or a pack"):
        await store.remove_references()


async def test_people_are_matched_by_name_ignoring_case_and_never_created(
    store: Store, temp_db: Database
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")

    found = await store.existing_people(["ADA LOVELACE", "Nobody At All", "  "])

    assert found == {"ada lovelace": person}
    assert await store.existing_people([]) == {}


async def test_a_name_that_is_somebodys_alias_finds_them_and_a_shared_alias_finds_nobody(
    store: Store, temp_db: Database
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    grace = await make_person(temp_db, "Grace Hopper")
    countess = await make_person(temp_db, "Countess Lovelace")
    for person, alias in (
        (ada, "Ada Byron"),
        (ada, "Bryn Calloway"),
        (grace, "Bryn Calloway"),
        (grace, "Countess Lovelace"),
    ):
        await temp_db.execute(
            "INSERT INTO people_aliases (id, person_id, alias) VALUES (?, ?, ?)",
            (new_id(), person, alias),
        )

    found = await store.existing_people(["ada byron", "Bryn Calloway", "Countess Lovelace"])

    assert found == {"ada byron": ada, "countess lovelace": countess}


async def test_a_persons_name_is_read_and_a_missing_one_is_reported_as_missing(
    store: Store, temp_db: Database
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")

    assert await store.person_name(person) == "Ada Lovelace"
    assert await store.person_name("nobody") is None


async def test_deleting_everything_removes_every_row_and_every_picture(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")
    await record(store, clip.asset.id, count=2)
    await store.add_reference(
        person,
        vector=person_vector(0),
        quality=0.9,
        crop=b"a picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )

    await store.forget_everything(actor=Actor.sift("faces"))

    assert await store.tracks_of(clip.asset.id) == []
    assert await store.references() == []
    assert await store.scan_of(clip.asset.id) is None
    assert not store.detected_root.exists()
    assert not store.reference_root.exists()


async def test_deleting_everything_twice_is_not_an_error(store: Store) -> None:
    await store.forget_everything(actor=Actor.sift("faces"))
    await store.forget_everything(actor=Actor.sift("faces"))


async def test_the_faces_feature_being_wiped_is_written_down(
    store: Store, temp_db: Database, actors: Actors
) -> None:
    await store.forget_everything(actor=Actor.user(actors.admin.id))

    (event,) = await events_of_entity(temp_db, actors.admin, "setting", "faces.enabled")
    assert (event.verb, event.actor_kind) == ("forgot", "user")


async def test_the_wipe_counts_the_files_it_took_its_names_off(
    store: Store, clip: Ingested, temp_db: Database, actors: Actors
) -> None:
    by_hand = await make_person(temp_db, "Bryn Calloway")
    by_face = await make_person(temp_db, "Cassia Lynn")
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (clip.asset.id, by_hand)
    )
    track_id = (await record(store, clip.asset.id))[0]
    await store.attribute(track_id, by_face, confidence=0.9, attribution=Attribution.MATCHED)
    await store.reconcile_people(clip.asset.id)

    await store.forget_everything(actor=Actor.user(actors.admin.id))

    (event,) = await events_of_entity(temp_db, actors.admin, "setting", "faces.enabled")
    assert event.count == 1


async def test_a_stored_picture_path_that_points_outside_the_face_directory_is_refused(
    store: Store,
) -> None:
    with pytest.raises(ValueError, match="not inside"):
        store.resolve("../../etc/passwd")


async def test_pictures_are_fanned_out_rather_than_piled_into_one_directory(store: Store) -> None:
    path = store.crop_path(store.detected_root, "01ABCDEF")

    assert path.parent.name == "01"
    assert path.name == "01ABCDEF.jpg"


async def test_what_was_installed_is_recorded_and_updated_in_place(store: Store) -> None:
    await store.record_weight("accurate.detector", "rev-1", "digest-1", 100)
    await store.record_weight("accurate.detector", "rev-2", "digest-2", 200)

    rows = await store.weights()

    assert len(rows) == 1
    assert str(rows[0]["revision"]) == "rev-2"


async def test_who_is_in_a_file_is_the_distinct_people_across_its_faces(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")
    track_ids = await record(store, clip.asset.id, count=2)
    for track_id in track_ids:
        await store.attribute(track_id, person, confidence=0.9, attribution=Attribution.MATCHED)

    assert await store.people_with_faces(clip.asset.id) == [person]


async def test_taking_a_person_off_a_face_clears_the_confidence_that_went_with_it(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")
    track_id = (await record(store, clip.asset.id))[0]
    await store.attribute(track_id, person, confidence=0.9, attribution=Attribution.MATCHED)

    await store.attribute(track_id, None, confidence=0.9, attribution=None)

    track = await store.track(track_id)
    assert track is not None
    assert track.person_id is None
    assert track.confidence is None


async def test_the_whole_list_of_piles_can_be_read_without_a_page(
    store: Store, clip: Ingested
) -> None:
    await record(store, clip.asset.id, count=1)
    tracks = await store.tracks_of(clip.asset.id)
    middle = tuple(0.0 for _ in range(8))
    await store.replace_piles([(middle, [tracks[0].id])])

    assert len(await store.piles(None)) == 1
    assert len(await store.piles(None, limit=10, offset=0)) == 1
    assert len(await store.piles(PileStatus.OPEN, limit=10, offset=0)) == 1


async def test_the_faces_of_many_piles_are_built_off_the_loop_s_thread(
    store: Store, clip: Ingested, monkeypatch: pytest.MonkeyPatch
) -> None:
    await record(store, clip.asset.id, count=3)
    tracks = await store.tracks_of(clip.asset.id)
    made = await store.replace_piles(
        [(tuple(0.0 for _ in range(8)), [track.id for track in tracks])]
    )
    built_on: set[int] = set()
    real = store_records._track

    def watched(row: object) -> object:
        built_on.add(threading.get_ident())
        return real(row)  # type: ignore[arg-type]

    monkeypatch.setattr(store_piles, "_track", watched)

    held = await store.tracks_in_piles(made)

    assert len(held[made[0]]) == 3
    assert built_on and threading.get_ident() not in built_on


async def test_a_pile_can_be_read_by_its_own_identity(store: Store, clip: Ingested) -> None:
    await record(store, clip.asset.id, count=1)
    tracks = await store.tracks_of(clip.asset.id)
    made = await store.replace_piles([(tuple(0.0 for _ in range(8)), [tracks[0].id])])

    assert await store.pile_of(made[0]) is not None
    assert await store.pile_of("no-such-pile") is None


async def test_a_piles_faces_can_be_read_a_page_at_a_time(store: Store, clip: Ingested) -> None:
    await record(store, clip.asset.id, count=3)
    tracks = await store.tracks_of(clip.asset.id)
    made = await store.replace_piles(
        [(tuple(0.0 for _ in range(8)), [track.id for track in tracks])]
    )

    assert len(await store.pile_tracks(made[0])) == 3
    assert len(await store.pile_tracks(made[0], limit=2)) == 2
    assert len(await store.pile_tracks(made[0], limit=2, offset=2)) == 1
    assert await store.count_pile_tracks(made[0]) == 3
    assert await store.count_pile_tracks("no-such-pile") == 0


async def test_a_rebuild_keeps_the_piles_it_is_told_to_and_deletes_the_rest(
    store: Store, clip: Ingested
) -> None:
    first, second = await record(store, clip.asset.id, 2, distinct=True)
    old_a, old_b = await store.replace_piles(
        [(person_vector(0), [first]), (person_vector(2), [second])]
    )

    made = await store.replace_piles(
        [(person_vector(2, 1), [second]), (person_vector(5), [first])], kept={0: old_b}
    )

    assert made[0] == old_b, "the pile it was told to keep is the same pile"
    assert made[1] not in (old_a, old_b), "the other is new"
    assert {str(row["id"]) for row in await store.piles(PileStatus.OPEN)} == {old_b, made[1]}
    kept = await store.pile_of(old_b)
    assert kept is not None and recognize.unpack(bytes(kept["centroid"])) == pytest.approx(
        person_vector(2, 1), abs=1e-6
    )
    assert [track.id for track in await store.pile_tracks(old_b)] == [second]


async def test_a_rebuild_moves_a_bounded_number_of_faces_a_write(
    store: Store, clip: Ingested, monkeypatch: pytest.MonkeyPatch
) -> None:
    tracks = await record(store, clip.asset.id, count=7)
    monkeypatch.setattr(store_piles, "FACES_PER_WRITE", 3)
    moved: list[int] = []
    real = store.database.write

    def counting() -> object:
        moved.append(0)
        return real()

    monkeypatch.setattr(store.database, "write", counting)
    original = store_piles.PilesStore._write_pile

    async def writing(
        connection: object, pile_id: str, centroid: object, faces: list[str], **how: object
    ) -> None:
        moved[-1] += len(faces)
        await original(connection, pile_id, centroid, faces, **how)  # type: ignore[arg-type]

    monkeypatch.setattr(store_piles.PilesStore, "_write_pile", staticmethod(writing))
    sizes = (2, 1, 3, 1)
    groups, at = [], 0
    for size in sizes:
        groups.append((person_vector(size), tracks[at : at + size]))
        at += size
    olds = await store.replace_piles(groups)

    assert moved == [3, 3, 1, 0], "groups packed into writes of three faces, then the proposals"
    assert [len(await store.pile_tracks(pile)) for pile in olds] == list(sizes)

    moved.clear()
    made = await store.replace_piles([(person_vector(5), tracks)])

    assert moved == [3, 3, 1, 0, 0, 0]
    pile = await store.pile_of(made[0])
    assert pile is not None and int(pile["size"]) == 7
    assert [str(row["id"]) for row in await store.piles(PileStatus.OPEN)] == made
    assert [await store.pile_of(one) for one in olds] == [None] * 4


async def test_the_floor_pass_reads_only_refusals_a_lower_floor_would_accept(
    store: Store, temp_db: Database, content_store: ContentStore, library: Root, settings: Settings
) -> None:
    largest = {"a": 95, "b": 96, "c": 97, "d": 105, "e": 111, "f": 112, "g": None}
    ids: dict[str, str] = {}
    for name, refused in largest.items():
        target = Path(str(library.abs_path)) / f"{name}.mp4"
        target.write_bytes((CORPUS / "accepted.mp4").read_bytes() + name.encode())
        checked = verify_ingress(target, origin=Origin.SCAN, settings=settings)
        landed = await content_store.ingest(checked, root_id=library.id, rel_path=f"{name}.mp4")
        ids[name] = landed.asset.id
        await record(store, landed.asset.id, 1)
        await temp_db.execute(
            "UPDATE face_scans SET refused_largest = ? WHERE asset_id = ?",
            (refused, landed.asset.id),
        )

    band = await store.under_an_earlier_floor(96)

    assert band == sorted(ids[name] for name in ("c", "d", "e"))
    assert await store.under_an_earlier_floor(112) == []
    assert await store.under_an_earlier_floor(96, after=band[0], limit=1) == [band[1]]


async def test_a_heif_photo_whose_faces_were_read_from_one_tile_is_looked_at_again(
    service: FaceService,
    store: Store,
    temp_db: Database,
    content_store: ContentStore,
    clip: Ingested,
    other_clip: Ingested,
) -> None:
    await temp_db.execute(
        "UPDATE assets SET media_type = 'image', mime = 'image/heic' WHERE id = ?",
        (clip.asset.id,),
    )
    await record(store, clip.asset.id, 1)
    await record(store, other_clip.asset.id, 1)

    assert (await service.read_from_a_tile())[0] == [clip.asset.id], "no copy yet: a tile"
    assert await service.tile_pass_owed() is True

    await content_store.add_derivative(
        clip.asset.id, DerivativeKind.RENDITION, extension="jpg", size_bytes=1
    )
    await temp_db.execute(
        "UPDATE face_scans SET scanned_at = 0 WHERE asset_id = ?", (clip.asset.id,)
    )
    assert (await service.read_from_a_tile())[0] == [clip.asset.id], "older than its copy"

    await temp_db.execute(
        "UPDATE face_scans SET scanned_at = ? WHERE asset_id = ?",
        (4_000_000_000_000, clip.asset.id),
    )
    assert (await service.read_from_a_tile())[0] == []
    assert await service.tile_pass_owed() is False


async def _proposal_folder(temp_db: Database, clip: Ingested) -> str:
    row = await temp_db.fetch_one(
        "SELECT root_id FROM asset_locations WHERE asset_id = ?", (clip.asset.id,)
    )
    assert row is not None
    folder_id = new_id()
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) "
        "VALUES (?, ?, NULL, 'Hers', 'Hers')",
        (folder_id, str(row["root_id"])),
    )
    return folder_id


async def test_a_rebuild_carries_a_proposal_to_the_pile_that_holds_most_of_its_faces(
    store: Store, temp_db: Database, clip: Ingested
) -> None:
    faces = await record(store, clip.asset.id, 3, distinct=True)
    (old,) = await store.replace_piles([(person_vector(0), faces)])
    person = await make_person(temp_db, "Esme Wrenfield")
    folder = await _proposal_folder(temp_db, clip)
    assert await store.propose_pile(
        old, person, reason="folder", folder_id=folder, files=3, of_files=3
    )

    made = await store.replace_piles([(person_vector(5), faces[:2]), (person_vector(7), faces[2:])])

    rows = await temp_db.fetch_all(
        "SELECT pile_id, person_id, folder_id, files, state FROM face_pile_proposals", ()
    )
    assert [tuple(row) for row in rows] == [(made[0], person, folder, 3, "pending")]


async def test_a_rebuild_that_scatters_a_group_leaves_its_proposal_to_the_folder_pass(
    store: Store, temp_db: Database, clip: Ingested
) -> None:
    faces = await record(store, clip.asset.id, 2, distinct=True)
    (old,) = await store.replace_piles([(person_vector(0), faces)])
    person = await make_person(temp_db, "Esme Wrenfield")
    folder = await _proposal_folder(temp_db, clip)
    await store.propose_pile(old, person, reason="folder", folder_id=folder, files=2, of_files=2)

    await store.replace_piles([(person_vector(5), faces[:1]), (person_vector(7), faces[1:])])

    assert await temp_db.fetch_all("SELECT pile_id FROM face_pile_proposals", ()) == []


async def test_faces_in_no_pile_are_what_an_incremental_grouping_places(
    store: Store, temp_db: Database, clip: Ingested
) -> None:
    piled, gone, never, named = await record(store, clip.asset.id, 4, distinct=True)
    (pile,) = await store.replace_piles([(person_vector(0), [piled])])
    await store.add_piles([(person_vector(2), [gone])])
    await temp_db.execute("DELETE FROM face_piles WHERE id != ?", (pile,))
    person = await make_person(temp_db, "Ada Lovelace")
    await store.attribute(named, person, confidence=1.0, attribution=Attribution.CONFIRMED)

    loose = await store.unpiled("test-recognizer")

    assert sorted(track_id for track_id, _, _ in loose) == sorted([gone, never])
    assert await store.unpiled("another-model") == []


async def test_joining_nothing_or_a_named_face_leaves_a_piles_middle_where_it_was(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    first, second = await record(store, clip.asset.id, 2, distinct=True)
    (pile,) = await store.replace_piles([(person_vector(0), [first])])
    was = await store.pile_of(pile)
    assert was is not None
    person = await make_person(temp_db, "Ada Lovelace")
    for track_id in (first, second):
        await store.attribute(track_id, person, confidence=1.0, attribution=Attribution.CONFIRMED)

    await store.add_to_piles({pile: []})
    await store.add_to_piles({pile: [second]})

    now = await store.pile_of(pile)
    assert now is not None
    assert bytes(now["centroid"]) == bytes(was["centroid"])


async def test_joining_a_pile_moves_its_middle_and_its_count(store: Store, clip: Ingested) -> None:
    first, second, third = await record(store, clip.asset.id, 3, distinct=True)
    (pile,) = await store.replace_piles([(person_vector(0), [first])])
    was = await store.pile_of(pile)
    assert was is not None and int(was["size"]) == 1

    await store.add_to_piles({pile: [second, third]})

    now = await store.pile_of(pile)
    assert now is not None and int(now["size"]) == 3
    assert sorted(track.id for track in await store.pile_tracks(pile)) == sorted(
        [first, second, third]
    )
    expected = tracking.centroid([person_vector(0), person_vector(2), person_vector(4)])
    assert recognize.unpack(bytes(now["centroid"])) == pytest.approx(expected, abs=1e-6)
    await store.add_to_piles({})


async def test_an_incremental_grouping_moves_a_bounded_number_of_faces_a_write(
    store: Store, clip: Ingested, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, *joining = await record(store, clip.asset.id, 7, distinct=True)
    (pile,) = await store.replace_piles([(person_vector(0), [first])])
    monkeypatch.setattr(store_piles, "FACES_PER_WRITE", 2)
    writes = Writes(store.database, monkeypatch)

    await store.add_to_piles({pile: joining[:3]})

    assert writes.opened == 2
    now = await store.pile_of(pile)
    assert now is not None and int(now["size"]) == 4
    writes.fail_at = writes.opened + 2
    with pytest.raises(RuntimeError):
        await store.add_piles([(person_vector(3), joining[3:])])
    loose = {track_id for track_id, _, _ in await store.unpiled("test-recognizer")}
    assert loose == {joining[-1]}


async def test_setting_aside_nothing_makes_no_pile(store: Store) -> None:
    assert await store.set_aside([]) is None
    assert await store.set_aside(["no-such-track"]) is None


async def test_a_pile_with_nothing_unclaimed_left_in_it_is_dropped(
    store: Store, temp_db: Database, clip: Ingested
) -> None:
    await record(store, clip.asset.id, count=1)
    tracks = await store.tracks_of(clip.asset.id)
    made = await store.replace_piles([(tuple(0.0 for _ in range(8)), [tracks[0].id])])
    person_id = await make_person(temp_db, "Ada")

    assert await store.drop_empty_piles() == 0

    await store.attribute(tracks[0].id, person_id, confidence=1.0, attribution=None)

    assert await store.drop_empty_piles() == 1
    assert await store.pile_of(made[0]) is None


async def test_a_group_made_by_hand_is_kept_out_of_sight_while_its_faces_are_named(
    store: Store, temp_db: Database, clip: Ingested
) -> None:
    faces = await record(store, clip.asset.id, count=3, distinct=True)
    by_hand = await store.move_tracks(faces[:2], None)
    assert by_hand is not None
    person_id = await make_person(temp_db, "Ada")
    for face in faces[:2]:
        await store.attribute(
            face, person_id, confidence=1.0, attribution=Attribution.MATCHED, named_by=NamedBy.SIFT
        )

    assert await store.drop_empty_piles() == 0
    assert await store.pile_of(by_hand) is not None
    assert await store.piles(PileStatus.OPEN) == []

    for face in faces[:2]:
        await store.attribute(face, None, confidence=None, attribution=None)
    await store.drop_empty_piles()

    (again,) = await store.piles(PileStatus.OPEN)
    assert (again["id"], again["size"], again["by_hand"]) == (by_hand, 2, 1)

    await temp_db.execute("DELETE FROM face_tracks WHERE pile_id = ?", (by_hand,))
    assert await store.drop_empty_piles() == 1


async def test_a_pile_that_gains_an_unclaimed_face_after_it_was_found_empty_is_kept(
    store: Store, temp_db: Database, clip: Ingested, monkeypatch: pytest.MonkeyPatch
) -> None:
    await record(store, clip.asset.id, count=1)
    tracks = await store.tracks_of(clip.asset.id)
    made = await store.replace_piles([(tuple(0.0 for _ in range(8)), [tracks[0].id])])
    swept = temp_db.sweep_all

    async def found_empty(sql: str, *args: object, **kwargs: object) -> list[object]:
        if sql == store_grouping._EMPTIED_PILES:
            return [{"id": made[0]}]
        return list(await swept(sql, *args, **kwargs))  # type: ignore[arg-type]

    monkeypatch.setattr(temp_db, "sweep_all", found_empty)

    assert await store.drop_empty_piles() == 0
    assert await store.pile_of(made[0]) is not None
    assert (await store.tracks_of(clip.asset.id))[0].pile_id == made[0]


async def test_an_emptied_pile_of_many_named_faces_goes_a_few_faces_a_write(
    store: Store, temp_db: Database, clip: Ingested, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(store_grouping, "_FACES_PER_STEP", 1)
    monkeypatch.setattr(store_grouping, "_FACES_PER_WRITE", 1)
    await record(store, clip.asset.id, count=5)
    tracks = await store.tracks_of(clip.asset.id)
    made = await store.replace_piles([(tuple(0.0 for _ in range(8)), [t.id for t in tracks])])
    person_id = await make_person(temp_db, "Ada")
    for track in tracks:
        await store.attribute(track.id, person_id, confidence=1.0, attribution=None)
    writes = 0
    opened = temp_db.write

    def counted() -> object:
        nonlocal writes
        writes += 1
        return opened()

    monkeypatch.setattr(temp_db, "write", counted)

    assert await store.drop_empty_piles() == 1

    assert await store.pile_of(made[0]) is None
    assert all(t.pile_id is None for t in await store.tracks_of(clip.asset.id))
    assert len(tracks) >= 3
    assert writes >= len(tracks) + 1, "a face a write, and the counts' correction besides"


async def test_how_many_reference_faces_somebody_has(store: Store, temp_db: Database) -> None:
    person_id = await make_person(temp_db, "Ada")

    assert await store.reference_count(person_id) == 0

    await store.add_reference(
        person_id,
        vector=tuple(1.0 if index == 0 else 0.0 for index in range(8)),
        quality=0.9,
        crop=b"\xff\xd8\xff\xdb x",
        origin=FaceOrigin.CONFIRMED,
        recognizer="test-recognizer",
    )

    assert await store.reference_count(person_id) == 1


async def _cover_of(temp_db: Database, person: str) -> tuple[object, object, object]:
    row = await temp_db.fetch_one(
        "SELECT cover_asset_id, cover_track_id, cover_by_default FROM people WHERE id = ?",
        (person,),
    )
    assert row is not None
    return row["cover_asset_id"], row["cover_track_id"], row["cover_by_default"]


async def test_a_cover_taken_back_is_only_the_face_that_gave_it_and_the_default_returns(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")
    await temp_db.execute("UPDATE assets SET media_type = 'image' WHERE id = ?", (clip.asset.id,))
    tracks = await record(store, clip.asset.id, count=1)
    await temp_db.execute(
        "UPDATE people SET cover_asset_id = ?, cover_track_id = ? WHERE id = ?",
        (clip.asset.id, tracks[0], person),
    )
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id, source, decided_at) VALUES (?, ?, NULL, 0)",
        (clip.asset.id, person),
    )

    assert await store.take_back_a_cover(person, "another-face", actor=Actor.sift("faces")) is False
    assert await store.take_back_a_cover(person, tracks[0], actor=Actor.sift("faces")) is True

    assert await _cover_of(temp_db, person) == (clip.asset.id, None, clip.asset.id)


def test_where_a_cover_picture_is_written(store: Store) -> None:
    path = store.cover_path("01HXABCDEF")

    assert path.parent == store.cover_root / "01"
    assert path.name == "01HXABCDEF.jpg"


def a_pass_record(frames: int = 1) -> PassRecord:
    return PassRecord(
        status=ScanStatus.NONE_IDENTIFIED,
        depth="fast",
        coverage=1.0,
        frames_sampled=frames,
        detector="test-detector",
        recognizer="test-recognizer",
        settings_digest="abcd1234",
    )


async def test_a_resumed_pass_widens_the_appearance_it_had_already_found(
    store: Store, clip: Ingested
) -> None:
    tracks = await record(store, clip.asset.id, count=1)

    fresh = await store.extend_pass(
        clip.asset.id,
        [an_appearance(2000)],
        [[b"\xff\xd8\xff a later picture"]],
        [tracks[0]],
        a_pass_record(frames=2),
    )

    assert fresh == [], "the rejoined appearance was written as a face of its own"
    assert len(await store.tracks_of(clip.asset.id)) == 1
    assert len(await store.faces_of(tracks[0])) == 2
    widened = await store.track(tracks[0])
    assert widened is not None
    assert widened.ended_ms == 2000, "the appearance was not widened to where it was seen again"


async def test_an_appearance_seen_twice_is_written_down_once_when_it_is_set_aside(
    store: Store, clip: Ingested
) -> None:
    tracks = await record(store, clip.asset.id, count=1)
    await store.extend_pass(
        clip.asset.id,
        [an_appearance(2000)],
        [[b"\xff\xd8\xff a later picture"]],
        [tracks[0]],
        a_pass_record(frames=2),
    )
    aside = await store.set_aside(tracks)
    assert aside is not None

    assert await store.remember_ignored(aside) == 1
    assert len(await store.ignored_for(clip.asset.id)) == 1


async def test_an_appearance_seen_twice_is_written_down_once_when_it_is_grouped_by_hand(
    store: Store, clip: Ingested
) -> None:
    tracks = await record(store, clip.asset.id, count=1)
    await store.extend_pass(
        clip.asset.id,
        [an_appearance(2000)],
        [[b"\xff\xd8\xff a later picture"]],
        [tracks[0]],
        a_pass_record(frames=2),
    )
    made = await store.move_tracks(tracks, None)
    assert made is not None

    assert await store.remember_grouping(made) == 1
    assert len(await store.grouped_for(clip.asset.id)) == 1


async def test_setting_aside_a_pile_that_has_gone_writes_nothing(store: Store) -> None:
    assert await store.remember_ignored(NO_SUCH_PILE) == 0


async def test_putting_faces_back_into_a_pile_that_was_set_aside_needs_faces(store: Store) -> None:
    await store.set_aside_again(NO_SUCH_PILE, [], b"")

    assert await store.pile_of(NO_SUCH_PILE) is None


async def test_a_naming_cannot_be_written_down_against_a_face_with_no_description(
    store: Store, temp_db: Database, clip: Ingested
) -> None:
    from sift.kernel.ids import new_id

    person = await make_person(temp_db, "Ada Lovelace")
    track_id = new_id()
    await temp_db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, "
        "created_at) VALUES (?, ?, 0, 0, 1, 0.5, 0)",
        (track_id, clip.asset.id),
    )

    await store.remember_confirmation(track_id, person)

    assert await store.confirmations_for(clip.asset.id) == []


async def test_a_face_whose_picture_was_never_stored_takes_no_reference_back(
    store: Store, temp_db: Database, clip: Ingested
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")
    tracks = await record(store, clip.asset.id, count=1)
    await temp_db.execute(
        "UPDATE face_detections SET crop_path = '' WHERE track_id = ?", (tracks[0],)
    )
    await store.add_reference(
        person,
        vector=person_vector(0),
        quality=0.9,
        crop=b"a picture",
        origin=FaceOrigin.CONFIRMED,
        recognizer="test-recognizer",
    )

    assert await store.remove_references_from_track(person, tracks[0]) == 0
    assert await store.reference_count(person) == 1


async def _queued_scan(
    temp_db: Database, job_id: str, asset_id: str, state: str = "queued"
) -> None:
    await temp_db.execute(
        "INSERT INTO jobs (id, type, state, priority, payload, max_attempts, attempts, progress, "
        "created_at, updated_at) VALUES (?, 'face_scan', ?, 0, ?, 3, 0, 0, 0, 0)",
        (job_id, state, f'{{"asset_id": "{asset_id}"}}'),
    )


async def test_what_is_waiting_comes_back_as_ids_rather_than_as_rows(
    store: Store, temp_db: Database, clip: Ingested
) -> None:
    await _queued_scan(temp_db, "job-1", clip.asset.id)

    ids, waiting = await store.waiting_asset_ids(200)

    assert ids == [clip.asset.id]
    assert waiting == 1


async def test_a_scan_already_finished_is_not_still_waiting(
    store: Store, temp_db: Database, clip: Ingested
) -> None:
    await _queued_scan(temp_db, "job-1", clip.asset.id, state="done")

    ids, waiting = await store.waiting_asset_ids(200)

    assert ids == []
    assert waiting == 0


async def test_a_file_being_scanned_right_now_still_counts_as_waiting(
    store: Store, temp_db: Database, clip: Ingested
) -> None:
    await _queued_scan(temp_db, "job-1", clip.asset.id, state="running")

    _, waiting = await store.waiting_asset_ids(200)

    assert waiting == 1


async def test_the_sample_is_capped_while_the_count_stays_exact(
    store: Store, temp_db: Database, clip: Ingested
) -> None:
    for index in range(5):
        await _queued_scan(temp_db, f"job-{index}", clip.asset.id)

    ids, waiting = await store.waiting_asset_ids(2)

    assert len(ids) == 2
    assert waiting == 5


async def _stamp(database: Database, user_id: str) -> int:
    row = await database.fetch_one("SELECT cache_stamp FROM users WHERE id = ?", (user_id,))
    assert row is not None
    return int(row["cache_stamp"])


async def test_a_scan_naming_somebody_reaches_the_guest_that_person_was_shared_with(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    guest = await create_user(temp_db, Role.GUEST)
    person = await make_person(temp_db, "Ada Lovelace")
    await temp_db.execute(
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES (?, 'person', ?, ?, 'share', 0)",
        (new_id(), person, guest.id),
    )
    track_id = (await record(store, clip.asset.id))[0]
    await store.attribute(track_id, person, confidence=0.9, attribution=Attribution.MATCHED)

    await store.reconcile_people(clip.asset.id)
    after_naming = await _stamp(temp_db, guest.id)
    assert after_naming > 0, "the guest was never told the file had come into their reach"

    await store.attribute(track_id, None, confidence=None, attribution=None)
    await store.reconcile_people(clip.asset.id)

    assert await _stamp(temp_db, guest.id) > after_naming, (
        "the guest's picture addresses still work after the Person who reached them was withdrawn"
    )


async def test_a_scan_that_confirms_what_was_already_known_costs_nobody_anything(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    guest = await create_user(temp_db, Role.GUEST)
    person = await make_person(temp_db, "Ada Lovelace")
    await temp_db.execute(
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES (?, 'person', ?, ?, 'share', 0)",
        (new_id(), person, guest.id),
    )
    track_id = (await record(store, clip.asset.id))[0]
    await store.attribute(track_id, person, confidence=0.9, attribution=Attribution.MATCHED)
    await store.reconcile_people(clip.asset.id)
    settled = await _stamp(temp_db, guest.id)

    await store.reconcile_people(clip.asset.id)

    assert await _stamp(temp_db, guest.id) == settled, "an unchanged rescan invalidated the grid"


async def test_a_stored_path_outside_the_face_directory_abandons_the_whole_removal(
    store: Store, clip: Ingested
) -> None:
    track_ids = await record(store, clip.asset.id, count=1)
    await store._db.execute(
        "UPDATE face_detections SET crop_path = ? WHERE track_id = ?",
        ("../../etc/passwd", track_ids[0]),
    )

    with pytest.raises(ValueError, match="inside the face directory"):
        await store.remove_faces(track_ids)

    held = await store._db.fetch_all("SELECT id FROM face_tracks WHERE id = ?", (track_ids[0],))
    assert len(held) == 1


async def test_every_measurement_lands_in_its_own_column(
    store: Store, temp_db: Database, clip: Ingested
) -> None:
    detailed = Quality(
        pixels=137,
        sharpness=411.5,
        frontality=0.73,
        score=0.61,
        accepted=True,
        containment=0.97,
        strength=18.25,
        agreement=0.42,
    )
    appearance = an_appearance(0)
    faces = (replace(appearance.faces[0], quality=detailed),)
    await store.replace_pass(
        clip.asset.id,
        [replace(appearance, faces=faces)],
        [[b"\xff\xd8\xff picture"]],
        PassRecord(
            status=ScanStatus.NONE_IDENTIFIED,
            depth="fast",
            coverage=1.0,
            frames_sampled=1,
            detector="test-detector",
            recognizer="test-recognizer",
            settings_digest="abcd1234",
        ),
    )

    rows = await temp_db.fetch_all(
        "SELECT quality, pixels, sharpness, frontality, containment, strength, agreement "
        "FROM face_detections"
    )

    assert len(rows) == 1
    assert rows[0]["quality"] == pytest.approx(0.61)
    assert rows[0]["pixels"] == 137
    assert rows[0]["sharpness"] == pytest.approx(411.5)
    assert rows[0]["frontality"] == pytest.approx(0.73)
    assert rows[0]["containment"] == pytest.approx(0.97)
    assert rows[0]["strength"] == pytest.approx(18.25)
    assert rows[0]["agreement"] == pytest.approx(0.42)


async def test_asking_about_no_files_at_all_answers_without_a_statement(store: Store) -> None:
    assert await store.tracks_in_files([]) == {}
    assert await store.tracks_in_piles([]) == {}
    assert await store.reconcile_people_of([]) == {}


async def test_writing_no_statuses_takes_no_turn_at_the_writer(store: Store) -> None:
    await store.set_statuses({})


async def test_a_read_about_nobody_answers_nothing_rather_than_asking(store: Store) -> None:
    assert await store.attributed_page([], attribution=None, limit=5, offset=0) == []
    assert await store.pile_proposals([]) == []


async def test_a_proposal_is_answered_accepted_refused_or_pending_and_nothing_else(
    store: Store,
) -> None:
    with pytest.raises(ValueError, match="accepted or refused"):
        await store.settle_pile_proposal("pile", "person", state="maybe")


async def test_an_appearance_with_no_face_left_has_no_standing_to_carry(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    kept, emptied = await record(store, clip.asset.id, 2, distinct=True)
    await temp_db.execute("DELETE FROM face_detections WHERE track_id = ?", (emptied,))

    assert [one.track_id for one in await store.standing_of(clip.asset.id)] == [kept]


async def _rejected_memories(temp_db: Database) -> int:
    row = await temp_db.fetch_one("SELECT COUNT(*) AS n FROM face_rejected", ())
    assert row is not None
    return int(row["n"])


async def test_a_no_said_twice_is_remembered_once_and_retires_no_starter_the_second_time(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")
    (track_id,) = await record(store, clip.asset.id)

    assert await store.reject(track_id, person)
    starter = await store.add_reference(
        person,
        vector=person_vector(0),
        quality=1.0,
        crop=b"a box picture",
        origin=FaceOrigin.SEED,
        recognizer="test-recognizer",
        source="FansDB",
    )
    assert await store.reject(track_id, person)

    assert await _rejected_memories(temp_db) == 1
    row = await temp_db.fetch_one("SELECT retired_at FROM face_references WHERE id = ?", (starter,))
    assert row is not None and row["retired_at"] is None


async def test_a_no_about_an_appearance_with_no_face_left_is_kept_with_nothing_to_remember(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")
    (track_id,) = await record(store, clip.asset.id)
    await temp_db.execute("DELETE FROM face_detections WHERE track_id = ?", (track_id,))

    assert await store.reject(track_id, person)

    assert (await store.rejections()).get(track_id) == {person}
    assert await _rejected_memories(temp_db) == 0


async def test_measuring_a_file_again_restamps_the_group_its_faces_are_in(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    (track_id,) = await record(store, clip.asset.id)
    face = (await store.faces_of(track_id))[0]
    (pile,) = await store.add_piles([(face.vector, [track_id])])

    await store.remeasure_file(
        clip.asset.id,
        [
            Remeasured(
                id=face.id,
                previous=recognize.pack(face.vector),
                embedding=recognize.pack(person_vector(5)),
                strength=17.0,
            )
        ],
        gone=[],
        recognizer="newest",
    )

    row = await temp_db.fetch_one("SELECT recognizer FROM face_piles WHERE id = ?", (pile,))
    assert row is not None and row["recognizer"] == "newest"
