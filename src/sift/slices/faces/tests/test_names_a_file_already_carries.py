# SPDX-License-Identifier: AGPL-3.0-or-later
"""A name a pass put on a file backs a likeness to that person, and holds back no other."""

from __future__ import annotations

import pytest

import sift.slices.workbench.schema  # noqa: F401 (its tables hold the receipts)
from sift.kernel.access import Role
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.slices.faces import store_people, tuning
from sift.slices.faces.models import AskedBy, Attribution, Vector
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.queue import IdentifiedRecords
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import make_person, person_vector, unit
from sift.slices.faces.tests.test_rematch_questions import (  # noqa: F401 (fixtures)
    _asked_by,
    _described,
    _one_face,
    library,
    picture,
)
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration

FOLDER = Store.FILED_BY_A_PASS[0]


def _like(likeness: float) -> Vector:
    """A face this like somebody described by `person_vector(0)`, and like nobody else here."""
    return unit([likeness, 0.0, 0.0, 0.0, 0.0, 0.0, (1 - likeness**2) ** 0.5, 0.0])


async def _filed(
    database: Database, asset_id: str, person_id: str, source: str | None = FOLDER
) -> None:
    await database.execute(
        "INSERT INTO asset_people (asset_id, person_id, source, decided_at) VALUES (?, ?, ?, 0)",
        (asset_id, person_id, source),
    )


async def _standing(store: Store, track_id: str) -> tuple[str | None, Attribution | None]:
    track = await store.track(track_id)
    assert track is not None
    return track.person_id, track.attribution


async def _judged(service: FaceService, how: str, track_id: str, asset_id: str) -> None:
    """The face judged by a scan of its file, or by a re-match."""
    if how == "scan":
        await service._attribute([track_id], await service.configuration(), asset_id=asset_id)
    else:
        await service.rematch()


@pytest.mark.parametrize("how", ["scan", "rematch"])
@pytest.mark.parametrize(
    ("likeness", "filed", "now"),
    [
        (0.46, True, Attribution.MATCHED),
        (0.46, False, Attribution.SUGGESTED),
        (0.41, True, Attribution.MATCHED),
        (0.41, False, None),
        (0.39, True, None),
    ],
)
async def test_a_face_like_the_person_its_file_carries_is_named(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
    how: str,
    likeness: float,
    filed: bool,
    now: Attribution | None,
) -> None:
    await _described(store, person, person_vector(0))
    track_id = await _one_face(store, picture.asset.id, _like(likeness))
    if filed:
        await _filed(temp_db, picture.asset.id, person)

    await _judged(service, how, track_id, picture.asset.id)

    assert await _standing(store, track_id) == (None if now is None else person, now)


@pytest.mark.parametrize("source", [None, "handle"])
async def test_a_name_no_pass_put_on_the_file_backs_nothing(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
    source: str | None,
) -> None:
    await _described(store, person, person_vector(0))
    track_id = await _one_face(store, picture.asset.id, _like(0.46))
    await _filed(temp_db, picture.asset.id, person, source)

    await service.rematch()

    assert await _standing(store, track_id) == (person, Attribution.SUGGESTED)


async def test_a_person_known_by_starters_alone_is_still_only_asked_about(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
) -> None:
    await store.add_reference(
        person,
        vector=person_vector(0),
        quality=1.0,
        crop=b"starter",
        origin=FaceOrigin.SEED,
        recognizer="test-recognizer",
    )
    asked = await _one_face(store, picture.asset.id, _like(0.7))
    await _filed(temp_db, picture.asset.id, person)

    await service.rematch()
    assert await _standing(store, asked) == (person, Attribution.SUGGESTED)

    under = await _one_face(store, picture.asset.id, _like(0.41))
    await service.rematch()
    assert await _standing(store, under) == (None, None)


async def test_the_name_on_the_file_backs_nobody_but_the_closest_person(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
) -> None:
    other = await make_person(temp_db, "Bryn Calloway")
    await _described(store, person, person_vector(0))
    await _described(store, other, person_vector(4))
    face = unit([0.41, 0.0, 0.0, 0.0, 0.43, 0.0, 0.8, 0.0])
    track_id = await _one_face(store, picture.asset.id, face)
    await _filed(temp_db, picture.asset.id, person)

    await service.rematch()

    assert await _standing(store, track_id) == (None, None)


@pytest.mark.parametrize("likeness", [0.41, 0.46])
async def test_a_question_sift_asked_is_named_once_the_file_carries_the_person(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
    likeness: float,
) -> None:
    """In one step: a question withdrawn and then named would leave two lines in History."""
    written = WorkbenchStore(temp_db)
    service._recorder = written
    await _described(store, person, person_vector(0))
    track_id = await _one_face(store, picture.asset.id, _like(likeness))
    await store.attribute(
        track_id,
        person,
        confidence=likeness,
        attribution=Attribution.SUGGESTED,
        asked_by=AskedBy.MATCH,
    )
    await _filed(temp_db, picture.asset.id, person)

    assert await service.rematch() == 1

    assert await _standing(store, track_id) == (person, Attribution.MATCHED)
    _receipts, total = await written.recent(limit=5, offset=0)
    assert total == 1


@pytest.mark.parametrize("likeness", [0.41, 0.46])
@pytest.mark.parametrize("asked_by", [AskedBy.GROUP, AskedBy.UNDONE])
async def test_a_question_only_a_person_may_answer_stays_one_in_a_file_that_carries_her(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
    asked_by: AskedBy,
    likeness: float,
) -> None:
    await _described(store, person, person_vector(0))
    track_id = await _one_face(store, picture.asset.id, _like(likeness))
    await store.attribute(
        track_id, person, confidence=0.5, attribution=Attribution.SUGGESTED, asked_by=asked_by
    )
    await _filed(temp_db, picture.asset.id, person)

    await service.rematch()

    assert await _standing(store, track_id) == (person, Attribution.SUGGESTED)


async def test_undoing_a_name_the_file_backed_lasts_past_the_next_rematch(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    await _described(store, person, person_vector(0))
    track_id = await _one_face(store, picture.asset.id, _like(0.41))
    await _filed(temp_db, picture.asset.id, person)
    assert await service.rematch() == 1
    (receipt,), _total = await written.recent(limit=5, offset=0)

    admin = await create_user(temp_db, Role.ADMIN)
    assert await IdentifiedRecords(service).reverse(admin, receipt.id, receipt.payload) is True
    await service.rematch()

    assert await _standing(store, track_id) == (person, Attribution.SUGGESTED)
    assert await _asked_by(temp_db, track_id) == "undone"


@pytest.mark.parametrize("how", ["scan", "rematch", "question"])
async def test_a_file_carrying_somebody_else_holds_no_name_back_and_keeps_theirs(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
    how: str,
) -> None:
    other = await make_person(temp_db, "Bryn Calloway")
    await _described(store, person, person_vector(0), pictures=tuning.STRONG_REFERENCES)
    track_id = await _one_face(store, picture.asset.id, _like(0.56))
    await _filed(temp_db, picture.asset.id, other)
    await _answered_as(temp_db, picture.asset.id, other)
    if how == "question":
        await store.attribute(
            track_id,
            person,
            confidence=0.56,
            attribution=Attribution.SUGGESTED,
            asked_by=AskedBy.MATCH,
        )

    await _judged(service, how, track_id, picture.asset.id)

    assert await _standing(store, track_id) == (person, Attribution.MATCHED)
    kept = await temp_db.fetch_one(
        "SELECT source FROM asset_people WHERE asset_id = ? AND person_id = ?",
        (picture.asset.id, other),
    )
    assert kept is not None and kept["source"] == FOLDER


async def _answered_as(database: Database, asset_id: str, person_id: str) -> None:
    """The file put in a folder of its own, answered as this person."""
    row = await database.fetch_one(
        "SELECT root_id FROM asset_locations WHERE asset_id = ?", (asset_id,)
    )
    assert row is not None
    await database.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, NULL, ?, ?)",
        ("folder", row["root_id"], "folder", "folder"),
    )
    await database.execute(
        "UPDATE asset_locations SET folder_id = 'folder' WHERE asset_id = ?", (asset_id,)
    )
    await database.execute(
        "INSERT INTO folder_people (folder_id, person_id, created_at) VALUES ('folder', ?, 0)",
        (person_id,),
    )


@pytest.mark.parametrize(
    ("pictures", "look_alike", "now"),
    [
        (tuning.STRONG_REFERENCES, False, Attribution.MATCHED),
        (tuning.STRONG_REFERENCES, True, Attribution.SUGGESTED),
        (tuning.STRONG_REFERENCES - 1, False, Attribution.SUGGESTED),
    ],
)
async def test_the_line_is_lower_for_somebody_well_described_who_looks_like_nobody_else(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
    pictures: int,
    look_alike: bool,
    now: Attribution,
) -> None:
    other = await make_person(temp_db, "Bryn Calloway")
    alike = unit([0.46, 0.0, 0.0, (1 - 0.46**2) ** 0.5, 0.0, 0.0, 0.0, 0.0])
    await _described(store, person, person_vector(0), pictures=pictures)
    await _described(store, other, alike if look_alike else person_vector(3))
    track_id = await _one_face(store, picture.asset.id, _like(0.51))

    await service.rematch()

    assert await _standing(store, track_id) == (person, now)


async def test_whom_the_passes_filed_is_read_a_bounded_number_of_files_a_turn(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A re-match asks for every unnamed face's file in one go, and gathers the rows of each read
    on the event loop."""
    asked: list[str] = []
    real = store._db.fetch_all

    async def counted(sql: str, params: tuple[str, ...]) -> object:
        asked.append(params[0])
        return await real(sql, params)

    monkeypatch.setattr(store._db, "fetch_all", counted)
    monkeypatch.setattr(store_people, "_FILES_A_TURN", 3)

    assert await store.filed_by_a_pass(f"a{at % 7}" for at in range(20)) == {}

    assert [one.count('"') // 2 for one in asked] == [3, 3, 1]
