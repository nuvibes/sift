# SPDX-License-Identifier: AGPL-3.0-or-later
"""A recognized face that a rescan scores under its line: a name somebody gave stays, and one Sift
gave becomes a question with a receipt, never a face with nobody on it and nothing said."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable

import pytest

# For its side effect: registering the table the receipts are written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Role, Viewer
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.workbench import DOER, Named, Reversal
from sift.slices.faces import recognize
from sift.slices.faces.frames import Frame
from sift.slices.faces.models import Attribution, NamedBy, Vector
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.queue import IdentifiedRecords
from sift.slices.faces.receipts import NO_LONGER_SURE
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.store_records import StoredTrack
from sift.slices.faces.tests import test_service
from sift.slices.faces.tests.conftest import FakeDetector, FakeRecognizer, make_person, unit
from sift.slices.faces.tests.test_service import Scripted, install_reader
from sift.slices.faces.tests.test_service_review import _one_face_named_by_a_scan
from sift.slices.faces.tests.test_worded import _receipt
from sift.slices.faces.worded import identified_said
from sift.slices.workbench.store import Decision
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration

clip = test_service.clip
library = test_service.library

Rescan = Callable[[], Awaitable[StoredTrack]]

#: What the face is like against her picture: under the line for her name but over the line for
#: asking, and under both.
WONDERS, NOTHING = 0.5, 0.2


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, Role.ADMIN)


@pytest.fixture
def written(service: FaceService, temp_db: Database) -> WorkbenchStore:
    record = WorkbenchStore(temp_db)
    service._recorder = record
    return record


@pytest.fixture
async def rescan(
    service: FaceService,
    store: Store,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
    written: WorkbenchStore,
) -> Rescan:
    """The clip's one face recognized as her by a first scan, and the press that scans it again."""
    frame = await _one_face_named_by_a_scan(service, store, clip, detector, recognizer, person)

    async def again() -> StoredTrack:
        await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
        await service.scan(clip.asset.id, again=True)
        (now,) = await store.tracks_of(clip.asset.id)
        return now

    return again


def _like(score: float) -> Vector:
    """A picture the face scores `score` against (it is described as `person_vector(0)`)."""
    return unit([score, 0.0, (1 - score**2) ** 0.5, *[0.0] * 5])


async def _only_picture(store: Store, temp_db: Database, person: str, score: float) -> None:
    await temp_db.execute("DELETE FROM face_references WHERE person_id = ?", (person,))
    await store.add_reference(
        person,
        vector=_like(score),
        quality=1.0,
        crop=b"another-picture",
        origin=FaceOrigin.ADDED,
        recognizer="test-recognizer",
    )


async def _given_by(temp_db: Database, giver: NamedBy) -> None:
    await temp_db.execute("UPDATE face_tracks SET named_by = ?", (giver.value,))


async def _no_longer_sure(written: WorkbenchStore) -> list[Decision]:
    receipts, _total = await written.recent(limit=20, offset=0)
    return [one for one in receipts if json.loads(one.payload).get("act") == NO_LONGER_SURE]


@pytest.mark.parametrize("score", [WONDERS, NOTHING])
async def test_a_name_somebody_gave_stays_when_a_rescan_scores_it_lower(
    store: Store,
    temp_db: Database,
    person: str,
    rescan: Rescan,
    written: WorkbenchStore,
    score: float,
) -> None:
    await _given_by(temp_db, NamedBy.PERSON)
    await _only_picture(store, temp_db, person, score)

    for _again in range(2):
        now = await rescan()
        assert (now.person_id, now.attribution) == (person, Attribution.MATCHED)
        assert now.named_by is NamedBy.PERSON
    assert await _no_longer_sure(written) == []


@pytest.mark.parametrize("score", [WONDERS, NOTHING])
async def test_a_name_sift_gave_becomes_a_question_with_one_receipt_whose_undo_holds(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    person: str,
    rescan: Rescan,
    written: WorkbenchStore,
    admin: Viewer,
    score: float,
) -> None:
    (before,) = await store.tracks_of(clip.asset.id)
    await _only_picture(store, temp_db, person, score)
    now = await rescan()

    assert (now.person_id, now.attribution, now.named_by) == (person, Attribution.SUGGESTED, None)
    asked = pytest.approx(score, abs=1e-3) if score == WONDERS else None
    assert now.confidence == asked
    assert await temp_db.fetch_all("SELECT * FROM asset_people") == []
    (receipt,) = await _no_longer_sure(written)
    name = await store.person_name(person)
    assert receipt.title == f"Sift is no longer sure about 1 face of {name}"
    assert "Needs your input" in receipt.detail
    payload = json.loads(receipt.payload)
    assert payload["track_ids"] == [now.id]
    assert payload["confidence"] == {now.id: before.confidence}
    about = await temp_db.fetch_all(
        "SELECT kind, subject_id FROM workbench_decision_subjects WHERE decision_id = ?",
        (receipt.id,),
    )
    assert {tuple(one) for one in about} == {("person", person), ("asset", clip.asset.id)}
    said = identified_said(_receipt(payload, receipt.title))
    assert said is not None
    assert [one if isinstance(one, str) else type(one) for one in said.said[1:]] == [
        " is no longer sure about 1 face of ",
        Named,
    ]
    assert said.said[0] is DOER
    (picture,) = await IdentifiedRecords(service).pictures_of(admin, receipt.payload)
    assert picture.id == now.id and picture.href is not None and "matched" not in picture.href

    assert await written.mark_reversed(receipt.id)
    assert await IdentifiedRecords(service).reverse(admin, receipt.id, receipt.payload)
    back = await store.track(now.id)
    assert back is not None
    assert (back.person_id, back.attribution) == (person, Attribution.MATCHED)
    assert back.confidence == before.confidence
    await service.rematch()
    held = await rescan()
    assert (held.person_id, held.attribution) == (person, Attribution.MATCHED)
    assert len(await _no_longer_sure(written)) <= 1


async def test_the_undo_reaches_a_face_that_lost_its_question_and_never_one_answered_since(
    service: FaceService,
    store: Store,
    temp_db: Database,
    person: str,
    rescan: Rescan,
    written: WorkbenchStore,
    admin: Viewer,
) -> None:
    """A re-match keeps the question; the Undo reaches a face with no question left; a No, or
    another name, stops it."""
    await _only_picture(store, temp_db, person, NOTHING)
    now = await rescan()
    (receipt,) = await _no_longer_sure(written)
    records = IdentifiedRecords(service)

    assert await service.rematch() == 0
    await temp_db.execute(
        "UPDATE face_tracks SET person_id = NULL, attribution = NULL, confidence = NULL"
    )
    assert await records.reverse(admin, receipt.id, receipt.payload)
    back = await store.track(now.id)
    assert back is not None and back.attribution is Attribution.MATCHED

    other = await make_person(temp_db, "Orla Tennant")
    for answer in (person, other):
        await service.confirm(now.id, answer)
        told = await records.reverse(admin, receipt.id, receipt.payload)
        assert isinstance(told, Reversal) and told.put_back == 0
        assert told.said == "The face has been named again since."
        still = await store.track(now.id)
        assert still is not None
        assert (still.person_id, still.attribution) == (answer, Attribution.CONFIRMED)

    await service.refuse_face(admin, now.id, person)
    await temp_db.execute(
        "UPDATE face_tracks SET person_id = NULL, attribution = NULL, named_by = NULL"
    )
    assert not await records.reverse(admin, receipt.id, receipt.payload)


async def test_a_face_learned_from_leaves_her_pictures_with_its_name(
    store: Store, temp_db: Database, clip: Ingested, person: str, rescan: Rescan
) -> None:
    await _only_picture(store, temp_db, person, NOTHING)
    await temp_db.execute(
        "INSERT INTO face_references (id, person_id, crop_path, crop_digest, embedding, quality,"
        " origin, recognizer, asset_id, created_at)"
        " VALUES (?, ?, 'crop.jpg', 'learned', ?, 1.0, 'recognized', 'test-recognizer', ?, 0)",
        (new_id(), person, recognize.pack(_like(NOTHING)), clip.asset.id),
    )
    assert (await rescan()).attribution is Attribution.SUGGESTED
    left = await temp_db.fetch_all("SELECT origin FROM face_references")
    assert [str(row["origin"]) for row in left] == ["added"]


@pytest.mark.parametrize("giver", list(NamedBy))
async def test_a_no_wins_over_the_name_that_was_there(
    store: Store,
    temp_db: Database,
    clip: Ingested,
    person: str,
    rescan: Rescan,
    recognizer: FakeRecognizer,
    written: WorkbenchStore,
    giver: NamedBy,
) -> None:
    """Somebody said this face of the file is not her, so no older name is put back over it."""
    await _given_by(temp_db, giver)
    await temp_db.execute(
        "INSERT INTO face_rejected (id, asset_id, person_id, embedding, recognizer, created_at)"
        " VALUES (?, ?, ?, ?, 'test-recognizer', 0)",
        (new_id(), clip.asset.id, person, recognize.pack(recognizer.rule(None))),
    )
    assert (await rescan()).person_id is None
    assert await _no_longer_sure(written) == []

    other = await make_person(temp_db, "Orla Tennant")
    await _only_picture(store, temp_db, other, WONDERS)
    await temp_db.execute(
        "UPDATE face_tracks SET person_id = ?, attribution = 'matched', named_by = ?",
        (person, giver.value),
    )
    assert (await rescan()).person_id == other
    assert await _no_longer_sure(written) == []


async def _recognized(written: WorkbenchStore) -> list[str]:
    receipts, _total = await written.recent(limit=20, offset=0)
    return [one.title for one in receipts if one.title.startswith("Sift recognized ")]


async def test_a_name_sift_gave_moves_to_who_the_face_is_recognized_as_now_with_its_line(
    store: Store, temp_db: Database, person: str, rescan: Rescan, written: WorkbenchStore
) -> None:
    await _only_picture(store, temp_db, person, WONDERS)
    other = await make_person(temp_db, "Orla Tennant")
    await _only_picture(store, temp_db, other, 1.0)
    before = await _recognized(written)
    now = await rescan()
    assert (now.person_id, now.attribution) == (other, Attribution.MATCHED)
    assert now.named_by is NamedBy.SIFT
    (said, *older) = await _recognized(written)
    assert older == before and "Orla Tennant" in said
    assert await _no_longer_sure(written) == []


@pytest.mark.parametrize("score", [1.0, WONDERS])
async def test_a_name_somebody_gave_outranks_a_rescan_that_names_or_asks_about_somebody_else(
    store: Store,
    temp_db: Database,
    clip: Ingested,
    person: str,
    rescan: Rescan,
    written: WorkbenchStore,
    score: float,
) -> None:
    (before,) = await store.tracks_of(clip.asset.id)
    await _given_by(temp_db, NamedBy.PERSON)
    await _only_picture(store, temp_db, person, NOTHING)
    other = await make_person(temp_db, "Orla Tennant")
    await _only_picture(store, temp_db, other, score)
    lines = await _recognized(written)

    for _again in range(2):
        now = await rescan()
        assert (now.person_id, now.attribution) == (person, Attribution.MATCHED)
        assert (now.named_by, now.confidence) == (NamedBy.PERSON, before.confidence)
    assert await _recognized(written) == lines
    on_file = await temp_db.fetch_all("SELECT person_id FROM asset_people")
    assert [str(row["person_id"]) for row in on_file] == [person]


async def test_a_name_sift_gave_leaves_a_line_when_a_rescan_asks_about_somebody_else(
    service: FaceService,
    store: Store,
    temp_db: Database,
    person: str,
    rescan: Rescan,
    written: WorkbenchStore,
    admin: Viewer,
) -> None:
    """The person is off the file and no naming says so, so the name has a line of its own."""
    await _only_picture(store, temp_db, person, NOTHING)
    other = await make_person(temp_db, "Orla Tennant")
    await _only_picture(store, temp_db, other, WONDERS)
    now = await rescan()
    assert (now.person_id, now.attribution) == (other, Attribution.SUGGESTED)
    (receipt,) = await _no_longer_sure(written)
    assert json.loads(receipt.payload)["person_id"] == person

    assert await IdentifiedRecords(service).reverse(admin, receipt.id, receipt.payload)
    back = await store.track(now.id)
    assert back is not None
    assert (back.person_id, back.attribution) == (person, Attribution.MATCHED)
    assert back.named_by is NamedBy.PERSON


async def test_who_asked_long_ago_does_not_turn_a_recognized_face_into_a_question(
    rescan: Rescan, temp_db: Database, person: str
) -> None:
    """The word for who asked stays on a face once it is answered, and is read beside a question
    alone."""
    await temp_db.execute("UPDATE face_tracks SET asked_by = 'undone'")
    now = await rescan()
    assert (now.person_id, now.attribution) == (person, Attribution.MATCHED)


@pytest.mark.parametrize("score", [WONDERS, NOTHING])
async def test_the_question_a_rescan_asks_stands_through_a_re_match_and_another_rescan(
    service: FaceService,
    store: Store,
    temp_db: Database,
    person: str,
    rescan: Rescan,
    score: float,
) -> None:
    """Under the line for asking too: a name Sift took back is never dropped unasked."""
    await _only_picture(store, temp_db, person, score)
    asked = await rescan()

    await service.rematch()
    again = await rescan()
    await service.rematch()

    now = await store.track(again.id)
    assert now is not None and asked.attribution is Attribution.SUGGESTED
    assert (now.person_id, now.attribution) == (person, Attribution.SUGGESTED)
    askers = await temp_db.fetch_all("SELECT asked_by FROM face_tracks WHERE id = ?", (now.id,))
    assert [one["asked_by"] for one in askers] == ["unsure"]
