# SPDX-License-Identifier: AGPL-3.0-or-later
"""A switch to another recognition model writes a line for every name it did not give again, and
for every named face it had to remove."""

from __future__ import annotations

import json
from collections.abc import Callable

import pytest

# For its side effect: registering the table the ledger is written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Viewer
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.slices.faces import jobs
from sift.slices.faces.frames import Frame
from sift.slices.faces.models import NamedBy
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.queue import IdentifiedRecords
from sift.slices.faces.receipts import NO_LONGER_SURE, NOT_FOUND_AGAIN
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests import test_a_model_switch_keeps_names as switching
from sift.slices.faces.tests.test_a_model_switch_keeps_names import (
    NEW_MODEL,
    _people_on,
    _standing,
    _three_names,
)
from sift.slices.faces.tests.test_groups_may_be import admin  # noqa: F401 (a fixture, by name)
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
    """Cleo's face is found to be Cleo by the new model; then a second switch clears it again and
    somebody says it is not Cleo before the match."""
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
    """A match can run between two pages of it, against pictures only half measured."""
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


async def test_a_named_face_whose_picture_is_missing_is_removed_with_a_line(
    service: FaceService,
    store: Store,
    temp_db: Database,
    bench: WorkbenchStore,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
) -> None:
    """There is nothing to describe again, whoever named the face."""
    faces, (ada, beatrix, _cleo) = await _three_names(service, store, temp_db, clip)
    for track_id in faces[:2]:
        (face,) = await store.faces_of(track_id)
        (path,) = store._resolve_all([face.crop_path])
        path.unlink()
    switch()

    await service.remeasure()
    await _match_again(service)

    assert [track.id for track in await _standing(store, clip)] == faces[2:]
    lines = {line.title: line for line in await _lines(bench)}
    assert set(lines) == {
        "Sift removed 1 face of Ada with no stored picture",
        "Sift removed 1 face of Beatrix with no stored picture",
        "Sift is no longer sure about 1 face of Cleo",
    }
    records = IdentifiedRecords(service)
    for name, person, face_id in (("Ada", ada, faces[0]), ("Beatrix", beatrix, faces[1])):
        payload = lines[f"Sift removed 1 face of {name} with no stored picture"].payload
        assert records.is_final(payload), "no face is left to put the name on"
        assert json.loads(payload)["person_id"] == person
        assert json.loads(payload)["track_ids"] == [face_id]


async def test_a_picture_sift_learned_from_a_name_goes_when_the_switch_clears_the_name(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
) -> None:
    """Kept, it would be the new model's proof of the very name it is asked about."""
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
    """The scan cut the face again, so the line names the face it is now."""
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
