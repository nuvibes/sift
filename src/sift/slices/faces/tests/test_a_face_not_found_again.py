# SPDX-License-Identifier: AGPL-3.0-or-later
"""A named face that a rescan finds no more leaves a line where the name was somebody's, or where
the person leaves the file with the face. The line is final: no face is left to name."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable

import pytest

# For its side effect: registering the table the receipts are written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Role
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.vocabulary import Subject
from sift.kernel.workbench import DOER, Named, Workbench
from sift.slices.faces.frames import Frame
from sift.slices.faces.models import Attribution, NamedBy, Vector
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.queue import IdentifiedRecords
from sift.slices.faces.receipts import NO_LONGER_SURE, NOT_FOUND_AGAIN
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests import test_service
from sift.slices.faces.tests.conftest import (
    FakeDetector,
    FakeRecognizer,
    draw_face,
    make_person,
    noisy_frame,
    person_vector,
)
from sift.slices.faces.tests.test_service import Scripted, install_reader
from sift.slices.faces.tests.test_worded import _receipt
from sift.slices.faces.worded import identified_said
from sift.slices.workbench.store import Decision
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration

clip = test_service.clip
library = test_service.library

#: Scans the clip showing one face at each of these moments, described by the vector beside it.
Shows = Callable[[dict[int, Vector]], Awaitable[None]]


@pytest.fixture
def written(service: FaceService, temp_db: Database) -> WorkbenchStore:
    record = WorkbenchStore(temp_db)
    service._recorder = record
    return record


@pytest.fixture
async def shows(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
    written: WorkbenchStore,
) -> Shows:
    await store.add_reference(
        person,
        vector=person_vector(0),
        quality=1.0,
        crop=b"reference-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )
    frame = noisy_frame(400, 300, seed=14)
    # Each moment's face apart from the last, so position alone never joins two of them.
    places = [draw_face(frame, x=x, y=40, size=180) for x in (10, 210)]

    async def scan(faces: dict[int, Vector]) -> None:
        detector.placed = {at: [(box, 0.9)] for at, box in zip(sorted(faces), places, strict=False)}
        in_order = iter([faces[at] for at in sorted(faces)])
        recognizer.rule = lambda _chip: next(in_order)
        moments = sorted(faces) or [0]
        await install_reader(service, Scripted([Frame(frame, timestamp_ms=at) for at in moments]))
        await service.scan(clip.asset.id, again=True)

    return scan


async def _given_by(temp_db: Database, giver: NamedBy) -> None:
    await temp_db.execute("UPDATE face_tracks SET named_by = ?", (giver.value,))


async def _lines(written: WorkbenchStore) -> list[Decision]:
    receipts, _total = await written.recent(limit=20, offset=0)
    return [one for one in receipts if json.loads(one.payload).get("act") == NOT_FOUND_AGAIN]


async def _on_file(temp_db: Database) -> list[str]:
    rows = await temp_db.fetch_all("SELECT person_id FROM asset_people")
    return [str(row["person_id"]) for row in rows]


@pytest.mark.parametrize("giver", list(NamedBy))
async def test_a_person_who_leaves_the_file_with_the_face_leaves_a_final_line(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    person: str,
    shows: Shows,
    written: WorkbenchStore,
    giver: NamedBy,
) -> None:
    await shows({0: person_vector(0)})
    (face,) = await store.tracks_of(clip.asset.id)
    await _given_by(temp_db, giver)
    assert await _on_file(temp_db) == [person]
    await shows({})

    assert await _on_file(temp_db) == []
    (line,) = await _lines(written)
    name = await store.person_name(person)
    assert line.title == f"Sift didn't find 1 face of {name} again in clip.mp4"
    assert f"so {name} is no longer on the file" in line.detail
    payload = json.loads(line.payload)
    assert (payload["person_id"], payload["track_ids"]) == (person, [face.id])
    about = await temp_db.fetch_all(
        "SELECT kind, subject_id FROM workbench_decision_subjects WHERE decision_id = ?",
        (line.id,),
    )
    assert {tuple(one) for one in about} == {("person", person), ("asset", clip.asset.id)}

    bench = Workbench()
    records = IdentifiedRecords(service)
    bench.register_reverser(records)
    assert bench.is_final(records.name, line.payload)
    assert not bench.is_final(records.name, json.dumps({"act": NO_LONGER_SURE}))
    admin = await create_user(temp_db, Role.ADMIN)
    assert not await records.reverse(admin, line.id, line.payload)
    assert await records.pictures_of(admin, line.payload) == ()

    await shows({})
    assert len(await _lines(written)) == 1


async def test_a_face_somebody_named_is_told_while_the_person_stays_by_another(
    store: Store,
    temp_db: Database,
    clip: Ingested,
    person: str,
    shows: Shows,
    written: WorkbenchStore,
) -> None:
    """Two appearances too unlike to be one, and only the first is found again."""
    await store.add_reference(
        person,
        vector=person_vector(3),
        quality=1.0,
        crop=b"another-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )
    both = {0: person_vector(0), 60_000: person_vector(3)}
    for giver, lines in ((NamedBy.SIFT, 0), (NamedBy.PERSON, 1)):
        await shows(both)
        assert len(await store.tracks_of(clip.asset.id)) == 2
        await _given_by(temp_db, giver)
        await shows({0: person_vector(0)})
        assert await _on_file(temp_db) == [person]
        assert len(await _lines(written)) == lines
    (line,) = await _lines(written)
    assert f"{await store.person_name(person)} stays on the file" in line.detail


async def test_a_name_somebody_confirmed_is_told_when_the_face_is_somebody_else_now(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    person: str,
    shows: Shows,
    written: WorkbenchStore,
) -> None:
    await shows({0: person_vector(0)})
    (face,) = await store.tracks_of(clip.asset.id)
    await service.confirm(face.id, person)
    other = await make_person(temp_db, "Orla Tennant")
    await store.add_reference(
        other,
        vector=person_vector(4),
        quality=1.0,
        crop=b"another-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )
    await shows({0: person_vector(4)})
    assert await _on_file(temp_db) == [other]
    (line,) = await _lines(written)
    assert json.loads(line.payload)["person_id"] == person


async def test_an_appearance_joined_into_another_of_the_same_person_is_found(
    store: Store,
    temp_db: Database,
    clip: Ingested,
    person: str,
    shows: Shows,
    written: WorkbenchStore,
) -> None:
    """The one face a rescan made of two pairs with one of the two and covers the time of both."""
    await shows({0: person_vector(0), 60_000: person_vector(0)})
    (whole,) = await store.tracks_of(clip.asset.id)
    assert (whole.started_ms, whole.ended_ms) == (0, 60_000)
    await _given_by(temp_db, NamedBy.PERSON)
    await temp_db.execute("UPDATE face_tracks SET ended_ms = 0")
    await temp_db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, person_id,"
        " confidence, attribution, named_by, created_at)"
        " SELECT ?, asset_id, 60000, 60000, seen_in, quality, person_id, confidence, attribution,"
        " named_by, created_at FROM face_tracks",
        (second := new_id(),),
    )
    await temp_db.execute(
        "UPDATE face_detections SET track_id = ? WHERE timestamp_ms = 60000", (second,)
    )
    assert len(await store.standing_of(clip.asset.id)) == 2

    await shows({0: person_vector(0), 60_000: person_vector(0)})
    (now,) = await store.tracks_of(clip.asset.id)
    assert (now.person_id, now.attribution) == (person, Attribution.MATCHED)
    assert await _lines(written) == []


def test_the_line_names_the_person_and_the_file() -> None:
    """With no file to name, the stored title stands."""
    title = "Sift didn't find 2 faces of Esme Wrenfield again in clip.mp4"
    held: dict[str, object] = {"person_id": "01P", "track_ids": ["a", "b"]}
    who = Named(kind="person", id="01P")
    said = identified_said(_receipt(held, title, Subject(kind="asset", id="01F", name="clip.mp4")))
    assert said is not None
    file = Named(kind="asset", id="01F", recorded="clip.mp4")
    assert said.said == (DOER, " didn't find 2 faces of ", who, " again in ", file)
    assert identified_said(_receipt(held, title)) is None
