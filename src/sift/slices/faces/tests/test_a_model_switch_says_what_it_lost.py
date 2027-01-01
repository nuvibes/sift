# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Callable

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Viewer
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.jobs.families import AGAIN
from sift.slices.faces import jobs
from sift.slices.faces.frames import Frame
from sift.slices.faces.models import NamedBy
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.queue import IdentifiedRecords
from sift.slices.faces.receipts import NO_LONGER_SURE, NOT_FOUND_AGAIN
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests import test_a_model_switch_keeps_names as switching
from sift.slices.faces.tests.conftest import make_person, person_vector
from sift.slices.faces.tests.test_a_model_switch_keeps_names import (
    NEW_MODEL,
    _people_on,
    _standing,
    _three_names,
)
from sift.slices.faces.tests.test_groups_may_be import admin  # noqa: F401
from sift.slices.faces.tests.test_jobs import Context
from sift.slices.faces.tests.test_service import Scripted, install_reader
from sift.slices.workbench.store import Decision
from sift.slices.workbench.store import Store as WorkbenchStore

pytestmark = pytest.mark.integration

clip = switching.clip
library = switching.library
shown = switching.shown
switch = switching.switch


@pytest.fixture
async def bench(service: FaceService, temp_db: Database) -> WorkbenchStore:
    bench = WorkbenchStore(temp_db)
    service._recorder = bench
    return bench


async def _lines(bench: WorkbenchStore) -> list[Decision]:
    receipts, _total = await bench.recent(limit=50, offset=0)
    return [
        one
        for one in receipts
        if json.loads(one.payload).get("act") in (NO_LONGER_SURE, NOT_FOUND_AGAIN)
    ]


async def _match_again(service: FaceService) -> None:
    await jobs.rematch(Context(), service=service)  # type: ignore[arg-type]


async def test_a_name_the_new_model_does_not_give_again_is_one_line_whose_undo_puts_it_back(
    service: FaceService,
    store: Store,
    temp_db: Database,
    bench: WorkbenchStore,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
    admin: Viewer,  # noqa: F811
) -> None:
    faces, (ada, beatrix, cleo) = await _three_names(service, store, temp_db, clip)
    switch()
    await service.remeasure()
    assert await _lines(bench) == [], "the new model has not been asked yet"

    await _match_again(service)
    await _match_again(service)

    (line,) = await _lines(bench)
    assert line.title == "Sift is no longer sure about 1 face of Cleo"
    assert json.loads(line.payload)["track_ids"] == [faces[2]]
    assert await _people_on(temp_db, clip) == {ada, beatrix}

    assert await bench.mark_reversed(line.id)
    assert await IdentifiedRecords(service).reverse(admin, line.id, line.payload)
    now = (await _standing(store, clip))[2]
    assert (now.person_id, now.named_by, now.confidence) == (cleo, NamedBy.PERSON, None)
    assert await _people_on(temp_db, clip) == {ada, beatrix, cleo}


async def test_a_name_given_again_or_answered_since_has_no_line(
    service: FaceService,
    store: Store,
    temp_db: Database,
    bench: WorkbenchStore,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
) -> None:
    faces, (_ada, _beatrix, cleo) = await _three_names(service, store, temp_db, clip)
    switch()
    await service.remeasure()
    (face,) = await store.faces_of(faces[2])
    await store.add_reference(
        cleo,
        vector=face.vector,
        quality=1.0,
        crop=b"cleo",
        origin=FaceOrigin.ADDED,
        recognizer=NEW_MODEL,
    )

    await _match_again(service)

    assert (await _standing(store, clip))[2].person_id == cleo
    assert await _lines(bench) == []

    await temp_db.execute("UPDATE face_scans SET recognizer = 'older'")
    await service.remeasure()
    await store.reject(faces[2], cleo)
    await _match_again(service)

    assert (await _standing(store, clip))[2].person_id is None
    assert await _lines(bench) == []


async def test_nothing_is_said_while_the_switch_is_still_measuring(
    service: FaceService,
    store: Store,
    temp_db: Database,
    bench: WorkbenchStore,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
) -> None:
    _faces, (_ada, _beatrix, cleo) = await _three_names(service, store, temp_db, clip)
    switch()
    await service.remeasure()
    (face,) = await store.faces_of((await _standing(store, clip))[0].id)
    await store.add_reference(
        cleo,
        vector=face.vector,
        quality=1.0,
        crop=b"older",
        origin=FaceOrigin.ADDED,
        recognizer="older",
    )

    await _match_again(service)
    assert await _lines(bench) == []

    await temp_db.execute("DELETE FROM face_references WHERE recognizer = 'older'")
    await _match_again(service)
    assert [line.title for line in await _lines(bench)] == [
        "Sift is no longer sure about 1 face of Cleo"
    ]


async def _lose_the_pictures(store: Store, track_ids: list[str]) -> None:
    for track_id in track_ids:
        for face in await store.faces_of(track_id):
            (path,) = store._resolve_all([face.crop_path])
            path.unlink()


async def _the_reference_of(temp_db: Database, person_id: str) -> tuple[str, str | None, str]:
    (row,) = await temp_db.fetch_all(
        "SELECT id, crop_path, recognizer FROM face_references WHERE person_id = ?", (person_id,)
    )
    return str(row["id"]), row["crop_path"], str(row["recognizer"])


async def test_only_a_face_sift_named_goes_with_its_picture(
    service: FaceService,
    store: Store,
    temp_db: Database,
    bench: WorkbenchStore,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
) -> None:
    faces, (ada, beatrix, cleo) = await _three_names(service, store, temp_db, clip)
    await _lose_the_pictures(store, faces)
    switch()

    page = await service.remeasure()
    await _match_again(service)

    assert list(page.to_scan) == [clip.asset.id]
    now = await _standing(store, clip)
    assert [(track.id, track.person_id) for track in now] == [(faces[0], ada), (faces[1], beatrix)]
    assert await _people_on(temp_db, clip) == {ada, beatrix}
    (line,) = await _lines(bench)
    assert line.title == "Sift removed 1 face of Cleo with no stored picture"
    assert IdentifiedRecords(service).is_final(line.payload), "no face is left to name"
    assert json.loads(line.payload)["person_id"] == cleo
    assert json.loads(line.payload)["track_ids"] == [faces[2]]


async def test_the_scan_asked_for_gives_the_faces_their_pictures_back(
    service: FaceService,
    store: Store,
    temp_db: Database,
    bench: WorkbenchStore,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
) -> None:
    faces, (ada, beatrix, _cleo) = await _three_names(service, store, temp_db, clip)
    await _lose_the_pictures(store, faces)
    switch()
    asked = Context()
    await jobs.remeasure(asked, service=service)  # type: ignore[arg-type]
    assert (jobs.FACE_SCAN, {"asset_id": clip.asset.id, AGAIN: True}) in asked.children

    await install_reader(service, Scripted([shown]))
    await service.scan(clip.asset.id, again=True)

    now = await _standing(store, clip)
    assert not {track.id for track in now} & set(faces)
    assert [(track.person_id, track.named_by) for track in now] == [
        (ada, NamedBy.PERSON),
        (beatrix, NamedBy.PERSON),
        (None, None),
    ]
    for track in now:
        (face,) = await store.faces_of(track.id)
        assert await store.picture_bytes(face.crop_path) is not None


async def test_a_persons_own_reference_picture_stays_and_is_cut_again(
    service: FaceService,
    store: Store,
    temp_db: Database,
    bench: WorkbenchStore,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
) -> None:
    _faces, (ada, _beatrix, _cleo) = await _three_names(service, store, temp_db, clip)
    given, picture, _ = await _the_reference_of(temp_db, ada)
    store.resolve(str(picture)).unlink()
    switch()

    page = await service.remeasure()

    assert (page.remaining, list(page.to_scan)) == (0, [clip.asset.id])
    assert (await _the_reference_of(temp_db, ada))[:2] == (given, None)

    await install_reader(service, Scripted([shown]))
    await service.scan(clip.asset.id, again=True)

    again, picture, model = await _the_reference_of(temp_db, ada)
    assert (again, model) == (given, NEW_MODEL)
    assert await store.picture_bytes(picture) is not None


async def test_a_picture_the_person_already_has_is_not_given_to_a_second_reference(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
) -> None:
    faces, (ada, _beatrix, _cleo) = await _three_names(service, store, temp_db, clip)
    given, picture, _ = await _the_reference_of(temp_db, ada)
    (face,) = await store.faces_of(faces[0])
    crop = await store.picture_bytes(face.crop_path)
    store.resolve(str(picture)).unlink()
    await temp_db.execute(
        "UPDATE face_references SET crop_digest = 'another cut' WHERE id = ?", (given,)
    )
    second = await store.add_reference(
        ada,
        vector=person_vector(0),
        quality=1.0,
        crop=crop,
        origin=FaceOrigin.CONFIRMED,
        recognizer="test-recognizer",
    )
    assert second is not None
    switch()
    await service.remeasure()

    await install_reader(service, Scripted([shown]))
    await service.scan(clip.asset.id, again=True)

    rows = await temp_db.fetch_all(
        "SELECT id, crop_path FROM face_references WHERE person_id = ?", (ada,)
    )
    assert {str(row["id"]): row["crop_path"] is not None for row in rows} == {
        given: False,
        second: True,
    }


async def test_a_persons_own_reference_with_no_file_behind_it_stays_and_asks_for_no_scan(
    service: FaceService, store: Store, temp_db: Database, switch: Callable[[], None]
) -> None:
    person = await make_person(temp_db, "Orla Tennant")
    given = await store.add_reference(
        person,
        vector=person_vector(0),
        quality=1.0,
        crop=b"given",
        origin=FaceOrigin.CONFIRMED,
        recognizer="test-recognizer",
    )
    _, picture, _ = await _the_reference_of(temp_db, person)
    store.resolve(str(picture)).unlink()
    switch()

    page = await service.remeasure()

    assert list(page.to_scan) == []
    assert (await _the_reference_of(temp_db, person))[:2] == (given, None)


async def test_a_reference_sift_found_for_itself_goes_with_its_picture(
    service: FaceService, store: Store, temp_db: Database, switch: Callable[[], None]
) -> None:
    person = await make_person(temp_db, "Orla Tennant")
    reference_id = await store.add_reference(
        person,
        vector=person_vector(0),
        quality=1.0,
        crop=b"found",
        origin=FaceOrigin.RECOGNIZED,
        recognizer="test-recognizer",
    )
    found, picture, _ = await _the_reference_of(temp_db, person)
    assert found == reference_id
    store.resolve(str(picture)).unlink()
    switch()

    await service.remeasure()

    assert await store.references(person) == []


async def test_a_picture_sift_learned_from_a_name_goes_when_the_switch_clears_the_name(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
) -> None:
    faces, (_ada, _beatrix, cleo) = await _three_names(service, store, temp_db, clip)
    (face,) = await store.faces_of(faces[2])
    (other,) = await store.faces_of(faces[0])
    given, own = [await store.picture_bytes(one.crop_path) for one in (other, face)]
    assert given is not None and own is not None and given != own
    await store.add_reference(
        cleo,
        vector=face.vector,
        quality=1.0,
        crop=given,
        origin=FaceOrigin.ADDED,
        recognizer="older",
    )
    learned = await store.add_recognized_references(
        cleo,
        [(faces[2], clip.asset.id, face.vector, 0.9, own, None)],
        recognizer="older",
    )
    assert len(learned) == 1
    switch()

    await service.remeasure()

    assert set(learned.values()).isdisjoint(await store.own_reference_ids(cleo))


async def test_a_scan_that_meets_the_new_model_first_writes_the_same_line(
    service: FaceService,
    store: Store,
    temp_db: Database,
    bench: WorkbenchStore,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
) -> None:
    faces, _people = await _three_names(service, store, temp_db, clip)
    switch()
    await install_reader(service, Scripted([shown]))
    await service.scan(clip.asset.id, again=True)
    await service.remeasure()

    await _match_again(service)

    (line,) = await _lines(bench)
    assert line.title == "Sift is no longer sure about 1 face of Cleo"
    now = (await _standing(store, clip))[2].id
    assert now != faces[2]
    assert json.loads(line.payload)["track_ids"] == [now]


async def test_a_face_such_a_scan_no_longer_finds_is_said_to_be_gone(
    service: FaceService,
    store: Store,
    temp_db: Database,
    bench: WorkbenchStore,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
) -> None:
    faces, _people = await _three_names(service, store, temp_db, clip)
    switch()
    await service.remeasure()
    await temp_db.execute("DELETE FROM face_tracks WHERE id = ?", (faces[2],))

    await _match_again(service)

    (line,) = await _lines(bench)
    assert line.title == "Sift didn't find 1 face of Cleo again"
    assert IdentifiedRecords(service).is_final(line.payload)


@pytest.mark.parametrize("face_gone", [False, True], ids=["face there", "face gone"])
async def test_a_person_deleted_meanwhile_is_not_named(
    service: FaceService,
    store: Store,
    temp_db: Database,
    bench: WorkbenchStore,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
    face_gone: bool,
) -> None:
    faces, (_ada, _beatrix, cleo) = await _three_names(service, store, temp_db, clip)
    switch()
    await service.remeasure()
    if face_gone:
        await temp_db.execute("DELETE FROM face_tracks WHERE id = ?", (faces[2],))
    await temp_db.execute("DELETE FROM people WHERE id = ?", (cleo,))

    await _match_again(service)

    assert await _lines(bench) == []
    assert await store.names_set_aside() == []
