# SPDX-License-Identifier: AGPL-3.0-or-later
"""What Sift will not learn from its own names: a face turned away, a picture that has gone, a
picture she already holds, and a second face of hers in a file it already learned from."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import sift.slices.workbench.schema  # noqa: F401 (its tables hold the receipts)
from sift.kernel.access import Viewer
from sift.kernel.access.sentences import learning_run
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.slices.faces import recognize
from sift.slices.faces.models import Appearance, Attribution, ScanStatus, Vector
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.queue import IdentifiedRecords
from sift.slices.faces.receipts import LEARNED_FROM
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import PassRecord, Store
from sift.slices.faces.tests.conftest import person_vector
from sift.slices.faces.tests.test_groups_may_be import admin  # noqa: F401 (fixture)
from sift.slices.faces.tests.test_rematch_questions import (  # noqa: F401 (fixtures)
    _described_face,
    library,
    picture,
)
from sift.slices.workbench.store import Store as WorkbenchStore

pytestmark = pytest.mark.integration

#: Enough faces people confirmed of her for Sift to learn from its own names.
WELL_KNOWN = 1000


async def _appearances(store: Store, asset_id: str, faces: list[list[Vector]]) -> list[str]:
    """One appearance per list, each face of it with a picture of its own."""
    return await store.replace_pass(
        asset_id,
        [
            Appearance(
                started_ms=0,
                ended_ms=0,
                seen_in=1,
                quality=0.8,
                faces=tuple(_described_face(vector) for vector in vectors),
            )
            for vectors in faces
        ],
        [
            [f"picture {index} {face}".encode() for face in range(len(vectors))]
            for index, vectors in enumerate(faces)
        ],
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


async def _named(store: Store, track_id: str, person: str, sure: float = 0.9) -> None:
    await store.attribute(track_id, person, confidence=sure, attribution=Attribution.MATCHED)


async def _learn(service: FaceService, person: str, *, run: str | None = None) -> int:
    # Confirmed pictures of her, so Sift's own picks have room under the cap.
    for index in range(3):
        await service._store.add_reference(
            person,
            vector=person_vector(0, 50 + index),
            quality=1.0,
            crop=f"confirmed {index}".encode(),
            origin=FaceOrigin.CONFIRMED,
            recognizer="test-recognizer",
        )
    return await service.learn_from_recognitions(
        {person: WELL_KNOWN}, await service.configuration(), run=run
    )


async def _learned(database: Database, person: str) -> list[bytes]:
    rows = await database.fetch_all(
        "SELECT embedding FROM face_references WHERE person_id = ? AND origin = 'recognized'",
        (person,),
    )
    return [bytes(row["embedding"]) for row in rows]


async def test_a_face_turned_away_is_passed_over_for_the_next_clearest(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
) -> None:
    """With nothing recording, as well: the reference is filed all the same."""
    turned, square = person_vector(0, 1), person_vector(0, 2)
    (track,) = await _appearances(store, picture.asset.id, [[turned, square]])
    clearest = await temp_db.fetch_one(
        "SELECT id FROM face_detections WHERE track_id = ? AND embedding = ?",
        (track, recognize.pack(turned)),
    )
    assert clearest is not None
    await temp_db.execute(
        "UPDATE face_detections SET quality = 0.99, frontality = 0.0 WHERE id = ?",
        (clearest["id"],),
    )
    await _named(store, track, person)

    assert await _learn(service, person) == 1
    assert await _learned(temp_db, person) == [recognize.pack(square)]


@pytest.mark.parametrize("why", ["gone", "held"])
async def test_a_picture_gone_or_one_she_already_holds_teaches_nothing(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
    why: str,
) -> None:
    (track,) = await _appearances(store, picture.asset.id, [[person_vector(0, 1)]])
    await _named(store, track, person)
    if why == "gone":
        row = await temp_db.fetch_one(
            "SELECT crop_path FROM face_detections WHERE track_id = ?", (track,)
        )
        assert row is not None
        Path(store.resolve(str(row["crop_path"]))).unlink()
    else:
        await store.add_reference(
            person,
            vector=person_vector(0),
            quality=1.0,
            crop=b"picture 0 0",
            origin=FaceOrigin.CONFIRMED,
            recognizer="test-recognizer",
        )

    assert await _learn(service, person) == 0
    assert await _learned(temp_db, person) == []


async def test_one_file_teaches_one_face_of_her_the_surest(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
) -> None:
    less, more = person_vector(0, 1), person_vector(0, 2)
    tracks = await _appearances(store, picture.asset.id, [[less], [more]])
    await _named(store, tracks[0], person, sure=0.9)
    await _named(store, tracks[1], person, sure=0.95)

    assert await _learn(service, person) == 1
    assert await _learned(temp_db, person) == [recognize.pack(more)]


async def test_what_sift_learns_is_filed_a_page_a_turn_sized_by_the_turn_before(
    service: FaceService,
    person: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Five faces to learn go to the writer in the pacer's pages, with its pause before each."""
    from types import SimpleNamespace

    from sift.kernel import db_writer
    from sift.slices.faces import service_learning

    made: list[SimpleNamespace] = []
    slept: list[float] = []
    pages: list[int] = []

    def pacer(first: int, *, most: int) -> SimpleNamespace:
        made.append(SimpleNamespace(size=2, pause=0.5, first=first, most=most))
        return made[-1]

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    face = SimpleNamespace(
        quality=1.0, turned=lambda _line: False, crop_path="x", pixels=64, vector=person_vector(0)
    )
    store = service._store

    async def to_learn(_person: str, **_: object) -> list[tuple[str, str, float]]:
        return [(f"track-{n}", f"file-{n}", 0.95) for n in range(5)]

    async def faces_of_many(tracks: list[str]) -> dict[str, list[SimpleNamespace]]:
        return {track: [face] for track in tracks}

    async def picture_bytes(_path: str) -> bytes:
        return b"picture"

    async def add(_person: str, rows: list[tuple[str, ...]], **more: object) -> dict[str, str]:
        assert more["pacer"] is made[0]
        pages.append(len(rows))
        return {row[0]: f"reference of {row[0]}" for row in rows}

    async def nothing(*_: object, **__: object) -> None:
        return None

    monkeypatch.setattr(service_learning, "PagePacer", pacer)
    monkeypatch.setattr(service_learning, "sleep", sleep)
    monkeypatch.setattr(store, "recognitions_to_learn", to_learn)
    monkeypatch.setattr(store, "faces_of_many", faces_of_many)
    monkeypatch.setattr(store, "picture_bytes", picture_bytes)
    monkeypatch.setattr(store, "add_recognized_references", add)
    monkeypatch.setattr(service, "settle_picks", nothing)
    monkeypatch.setattr(service, "_record_learned", nothing)

    learned = await service.learn_from_recognitions(
        {person: WELL_KNOWN}, await service.configuration()
    )

    assert learned == 5
    assert pages == [2, 2, 1]
    assert slept == [0.5, 0.5, 0.5]
    assert (made[0].first, made[0].most) == (
        db_writer.PRESS_FIRST_PAGE,
        service_learning._LEARNED_PER_WRITE,
    )


async def test_filing_what_sift_learned_tells_the_pacer_how_long_the_turn_held_the_writer(
    store: Store,
    person: str,
) -> None:
    told: list[float] = []

    class Pacer:
        def held(self, held_ms: float) -> None:
            told.append(held_ms)

    made = await store.add_recognized_references(
        person,
        [("no-such-track", "no-such-file", person_vector(0), 1.0, b"picture", 64)],
        recognizer="test-recognizer",
        pacer=Pacer(),  # type: ignore[arg-type]
    )

    assert made == {}
    assert len(told) == 1 and told[0] > 0


async def test_the_undo_of_what_sift_learned_takes_the_pictures_out_and_leaves_the_names(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
    admin: Viewer,  # noqa: F811
) -> None:
    service._recorder = WorkbenchStore(temp_db)
    (track,) = await _appearances(store, picture.asset.id, [[person_vector(0, 2)]])
    await _named(store, track, person)
    assert await _learn(service, person, run="this-pass") == 1
    (receipt,), _total = await WorkbenchStore(temp_db).recent(limit=1, offset=0)
    held = json.loads(receipt.payload)
    # The pass is still named, on a run History keeps apart from what the pass recognized.
    assert (held["act"], held["run"]) == (LEARNED_FROM, learning_run("this-pass"))
    assert held["run"].startswith("this-pass")
    assert "Undo removes the face from the reference pictures and clears no name." in receipt.detail

    assert await WorkbenchStore(temp_db).mark_reversed(receipt.id)
    assert await IdentifiedRecords(service).reverse(admin, receipt.id, receipt.payload)

    assert await _learned(temp_db, person) == []
    named = await store.track(track)
    assert named is not None
    assert (named.person_id, named.attribution) == (person, Attribution.MATCHED)


async def test_the_undo_of_a_name_sift_learned_from_takes_the_picture_out_with_the_name(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
) -> None:
    (track,) = await _appearances(store, picture.asset.id, [[person_vector(0, 2)]])
    await _named(store, track, person)
    assert await _learn(service, person) == 1

    assert await service.unmatch([track], person) == 1

    assert await _learned(temp_db, person) == []
    asked = await store.track(track)
    assert asked is not None and asked.attribution is Attribution.SUGGESTED
