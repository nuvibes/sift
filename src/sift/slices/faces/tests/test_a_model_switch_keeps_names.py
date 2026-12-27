# SPDX-License-Identifier: AGPL-3.0-or-later
"""A switch to another recognition model keeps every name somebody gave and clears Sift's own."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest

from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.slices.faces import weights
from sift.slices.faces.frames import Frame
from sift.slices.faces.models import Attribution, NamedBy
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.store_records import StoredTrack
from sift.slices.faces.tests import test_service
from sift.slices.faces.tests.conftest import (
    FakeDetector,
    FakeRecognizer,
    make_person,
)
from sift.slices.faces.tests.test_service import (
    Scripted,
    by_shade,
    install_reader,
    three_people_frame,
)

pytestmark = pytest.mark.integration

clip = test_service.clip
library = test_service.library

MATCHED, CONFIRMED = Attribution.MATCHED, Attribution.CONFIRMED

NEW_MODEL = "test-recognizer-2"


@pytest.fixture
async def shown(
    service: FaceService, clip: Ingested, detector: FakeDetector, recognizer: FakeRecognizer
) -> Frame:
    """The clip scanned: one moment of three people, each described apart from the others."""
    frame, boxes = three_people_frame()
    detector.placed = {0: [(box, 0.9) for box in boxes]}
    recognizer.rule = by_shade({210: 0, 170: 2, 130: 4})
    await install_reader(service, Scripted([frame]))
    await service.scan(clip.asset.id)
    return frame


async def _standing(store: Store, clip: Ingested) -> list[StoredTrack]:
    """The clip's faces, left to right."""
    placed = [
        ((await store.faces_of(track.id))[0].box.x, track)
        for track in await store.tracks_of(clip.asset.id)
    ]
    return [track for _x, track in sorted(placed, key=lambda one: one[0])]


async def _three_names(
    service: FaceService, store: Store, temp_db: Database, clip: Ingested
) -> tuple[list[str], list[str]]:
    """The three faces, and who each is: one confirmed, one named by a person through a group,
    one named by Sift."""
    people = [await make_person(temp_db, name) for name in ("Ada", "Beatrix", "Cleo")]
    faces = [track.id for track in await _standing(store, clip)]
    await service.confirm(faces[0], people[0])
    for face, person, giver in zip(
        faces[1:], people[1:], (NamedBy.PERSON, NamedBy.SIFT), strict=True
    ):
        await store.attribute(face, person, confidence=0.9, attribution=MATCHED, named_by=giver)
    await service._settle(clip.asset.id)
    assert await _people_on(temp_db, clip) == set(people)
    return faces, people


async def _people_on(temp_db: Database, clip: Ingested) -> set[str]:
    rows = await temp_db.fetch_all(
        "SELECT person_id FROM asset_people WHERE asset_id = ?", (clip.asset.id,)
    )
    return {str(row["person_id"]) for row in rows}


@pytest.fixture
def switch(recognizer: FakeRecognizer, monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """The new model, in the settings and loaded: it describes every face as nobody the old one
    knew."""

    def press() -> None:
        detector_weight, recognizer_weight = weights.pairing("accurate")
        pair = (detector_weight, replace(recognizer_weight, revision=NEW_MODEL))
        monkeypatch.setattr(weights, "pairing", lambda _family: pair)
        recognizer.revision = NEW_MODEL
        recognizer.rule = by_shade({210: 1, 170: 3, 130: 5})

    return press


async def test_a_switch_keeps_the_names_somebody_gave_and_clears_the_one_sift_gave(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
) -> None:
    """The faces are the same rows, so a name stays where it is. How sure the old model was goes:
    a new model's lines would read that number as its own."""
    faces, (ada, beatrix, _cleo) = await _three_names(service, store, temp_db, clip)
    switch()

    await service.remeasure()

    now = await _standing(store, clip)
    assert [track.id for track in now] == faces
    assert [(track.person_id, track.attribution, track.named_by) for track in now] == [
        (ada, CONFIRMED, NamedBy.PERSON),
        (beatrix, MATCHED, NamedBy.PERSON),
        (None, None, None),
    ]
    assert [track.confidence for track in now] == [1.0, None, None]
    assert await _people_on(temp_db, clip) == {ada, beatrix}


async def test_the_match_after_a_switch_reads_only_the_face_left_unnamed(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
) -> None:
    """To the new model, the face somebody named and the one left unnamed each look exactly like
    somebody else."""
    _faces, (ada, beatrix, _cleo) = await _three_names(service, store, temp_db, clip)
    switch()
    await service.remeasure()
    dora, edith = [await make_person(temp_db, name) for name in ("Dora", "Edith")]
    _confirmed, given, unnamed = await _standing(store, clip)
    for alike, track in ((dora, given), (edith, unnamed)):
        (face,) = await store.faces_of(track.id)
        await store.add_reference(
            alike,
            vector=face.vector,
            quality=1.0,
            crop=alike.encode(),
            origin=FaceOrigin.ADDED,
            recognizer=NEW_MODEL,
        )

    await service.rematch()

    now = await _standing(store, clip)
    assert [track.person_id for track in now] == [ada, beatrix, edith]
    assert now[1].named_by is NamedBy.PERSON and now[2].named_by is not NamedBy.PERSON


async def test_a_scan_that_meets_the_new_model_first_keeps_the_same_names(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    switch: Callable[[], None],
    shown: Frame,
) -> None:
    """A file scanned before the pass reaches it is measured by the scan, which then cuts every
    face again: the name moves to the new row."""
    faces, (ada, beatrix, _cleo) = await _three_names(service, store, temp_db, clip)
    switch()
    await install_reader(service, Scripted([shown]))

    await service.scan(clip.asset.id, again=True)

    now = await _standing(store, clip)
    assert not {track.id for track in now} & set(faces)
    assert [(track.person_id, track.named_by) for track in now] == [
        (ada, NamedBy.PERSON),
        (beatrix, NamedBy.PERSON),
        (None, None),
    ]
    assert await _people_on(temp_db, clip) == {ada, beatrix}
