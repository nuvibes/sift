# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person's strength is the library's own rate, and Sift files no more of its own picks of her
than pictures people gave."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401 (the receipts' table)
from sift.kernel.access import Repository, Role
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.workbench import DOER, Named, Recorded
from sift.slices.faces import store_strength, tuning
from sift.slices.faces.models import Attribution
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.service import FaceService, Strength
from sift.slices.faces.service_learning import PICKS_RETIRED_QUEUE, RetiredPickRecords
from sift.slices.faces.store import Store
from sift.slices.faces.store_strength import Counted
from sift.slices.faces.tests.conftest import person_vector
from sift.slices.faces.tests.test_learning_edges import _appearances
from sift.slices.faces.tests.test_rematch_questions import (  # noqa: F401 (fixtures)
    library,
    picture,
)
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration


def _strength(references: int, **counted: int) -> Strength:
    return Strength(
        references=references,
        target=tuning.GOOD_REFERENCES,
        floor=tuning.FEWEST_REFERENCES,
        counted=Counted(**counted),
    )


@pytest.mark.parametrize(
    ("references", "counted", "verdict"),
    [
        (0, {}, "none"),
        (2, {"matched": 9}, "few"),
        (3, {}, "unseen"),
        (3, {"matched": 4, "no": 6}, "weak"),
        (3, {"matched": 5, "no": 5}, "fair"),
        (3, {"matched": 3, "yes": 3, "asked": 1, "no": 1}, "good"),
        (3, {"matched": 9, "asked": 1}, "strong"),
        (3, {"matched": 9, "asked": 100}, "strong"),
    ],
)
def test_the_band_is_the_rate_above_the_floor(
    references: int, counted: dict[str, int], verdict: str
) -> None:
    assert _strength(references, **counted).verdict == verdict


def test_a_yes_counts_as_right_a_no_as_wrong_and_an_open_question_as_nothing() -> None:
    strength = _strength(5, matched=6, asked=2, yes=1, no=1)

    assert strength.rate == pytest.approx(7 / 8)
    assert strength.fraction == pytest.approx(7 / 8)
    assert _strength(5).fraction == 0.0


async def _reference(store: Store, person: str, origin: FaceOrigin, index: int) -> None:
    await store.add_reference(
        person,
        vector=person_vector(0, index),
        quality=1.0,
        crop=f"{origin.value} {index}".encode(),
        origin=origin,
        recognizer="test-recognizer",
    )


async def test_her_reading_counts_her_pictures_by_origin_and_her_faces_by_outcome(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
) -> None:
    for index in range(2):
        await _reference(store, person, FaceOrigin.ADDED, index)
    await _reference(store, person, FaceOrigin.CONFIRMED, 5)
    tracks = await _appearances(
        store, picture.asset.id, [[person_vector(0, n)] for n in range(10, 14)]
    )
    await store.attribute(tracks[0], person, confidence=0.9, attribution=Attribution.MATCHED)
    await store.attribute(tracks[1], person, confidence=0.5, attribution=Attribution.SUGGESTED)
    await store.attribute(tracks[2], person, confidence=0.9, attribution=Attribution.CONFIRMED)
    await temp_db.execute(
        "INSERT INTO face_rejections (track_id, person_id, created_at) VALUES (?, ?, 0)",
        (tracks[3], person),
    )

    strength = await service.recognition_of(person)
    wall = (await service.reference_strengths()).people[person]

    assert strength.counted == Counted(imported=2, confirmed=1, matched=1, asked=1, yes=1, no=1)
    assert strength.rate == pytest.approx(2 / 3)
    assert strength.verdict == "fair"
    assert wall.counted == strength.counted


async def test_a_viewers_counts_of_everybody_read_no_face_and_leave_out_what_the_vault_hides(
    service: FaceService,
    store: Store,
    access: Repository,
    person: str,
    clip: Ingested,
    other_clip: Ingested,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The numbers are the ones her own page counts face by face, from the kept counts."""
    admin = await create_user(temp_db, Role.ADMIN)
    opened = replace(admin, show_hidden=True)
    await _reference(store, person, FaceOrigin.ADDED, 0)
    for asset in (clip.asset.id, other_clip.asset.id):
        faces = await _appearances(store, asset, [[person_vector(0, n)] for n in range(10, 14)])
        for face, state in zip(
            faces, (Attribution.MATCHED, Attribution.SUGGESTED, Attribution.CONFIRMED), strict=False
        ):
            await store.attribute(face, person, confidence=0.9, attribution=state)
        await store.reject(faces[3], person)
    assert await access.set_asset_vault(opened, clip.asset.id, vault=True)
    asked: list[str] = []
    real = temp_db.fetch_all

    async def heard(sql: Any, *args: Any, **kwargs: Any) -> Any:
        asked.append(str(sql))
        return await real(sql, *args, **kwargs)

    for viewer, each in ((admin, 1), (opened, 2)):
        page = (await service.recognition_of(person, viewer)).counted
        with monkeypatch.context() as patched:
            patched.setattr(temp_db, "fetch_all", heard)
            wall = (await service.reference_strengths(viewer)).people[person].counted
        assert wall == page == Counted(imported=1, matched=each, asked=each, yes=each, no=each)
    assert not [one for one in asked if "FROM face_tracks" in one], asked


async def test_sift_files_no_more_of_its_own_picks_than_people_gave(
    store: Store, person: str
) -> None:
    await _reference(store, person, FaceOrigin.CONFIRMED, 1)
    faces = [
        (f"track {n}", f"file {n}", person_vector(0, 20 + n), 0.9, f"pick {n}".encode(), 120)
        for n in range(3)
    ]

    made = await store.add_recognized_references(person, faces, recognizer="test-recognizer")

    assert list(made) == ["track 0"]


async def test_the_pictures_a_person_gave_are_counted_whatever_way_they_came(
    service: FaceService, store: Store, person: str
) -> None:
    for index, origin in enumerate(FaceOrigin):
        await _reference(store, person, origin, index)
    faces = [
        (f"track {n}", f"file {n}", person_vector(0, 20 + n), 0.9, f"pick {n}".encode(), 120)
        for n in range(4)
    ]

    assert await store.given_reference_counts(recognizer="test-recognizer") == {person: 3}
    assert await store.given_reference_counts(recognizer="another") == {}
    # One pick is held already.
    made = await store.add_recognized_references(person, faces, recognizer="test-recognizer")
    assert list(made) == ["track 0", "track 1"]
    assert await store.picks_over_cap() == []


async def test_picks_past_the_cap_go_oldest_first_with_a_history_line(
    service: FaceService, store: Store, person: str, temp_db: Database
) -> None:
    service._recorder = WorkbenchStore(temp_db)
    for index in range(3):
        await _reference(store, person, FaceOrigin.CONFIRMED, index)
    faces = [
        (f"track {n}", f"file {n}", person_vector(0, 20 + n), 0.9, f"pick {n}".encode(), 120)
        for n in range(3)
    ]
    made = await store.add_recognized_references(person, faces, recognizer="test-recognizer")
    await temp_db.execute(
        "DELETE FROM face_references WHERE person_id = ? AND origin = 'confirmed' "
        "AND id IN (SELECT id FROM face_references WHERE origin = 'confirmed' LIMIT 2)",
        (person,),
    )

    assert await store.picks_over_cap() == [(person, 2)]
    assert await service.settle_picks() == 2
    assert await store.picks_over_cap() == []
    left = await temp_db.fetch_all(
        "SELECT id FROM face_references WHERE person_id = ? AND origin = 'recognized'", (person,)
    )
    assert [str(row["id"]) for row in left] == [made["track 2"]]
    said = await temp_db.fetch_all(
        "SELECT title FROM workbench_decisions WHERE queue = ?", (PICKS_RETIRED_QUEUE,)
    )
    assert len(said) == 1
    assert str(said[0]["title"]).startswith("Sift removed 2 faces from the reference pictures of ")


async def test_a_retired_pick_is_final_in_history() -> None:
    records = RetiredPickRecords()

    assert records.reversible is False
    assert await records.pictures_of(None, "{}") == ()  # type: ignore[arg-type]
    assert await records.reverse(None, "r1", "{}") is False  # type: ignore[arg-type]


async def test_picks_already_gone_when_their_turn_comes_take_nothing_and_say_nothing(
    service: FaceService, person: str, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another write took them between the count and this one: no History line about none."""
    service._recorder = WorkbenchStore(temp_db)

    async def over() -> list[tuple[str, int]]:
        return [(person, 2)]

    async def nothing(*_args: object) -> list[str]:
        return []

    monkeypatch.setattr(service._store, "picks_over_cap", over)
    monkeypatch.setattr(service._store, "retire_picks_on", nothing)

    assert await service.settle_picks() == 0
    said = await temp_db.fetch_all(
        "SELECT title FROM workbench_decisions WHERE queue = ?", (PICKS_RETIRED_QUEUE,)
    )
    assert said == []


def _retired(payload: object, detail: str = "") -> Recorded:
    return Recorded(
        id="01R",
        queue=PICKS_RETIRED_QUEUE,
        payload=json.dumps(payload),
        title="",
        detail=detail,
        decided_at=0,
    )


def test_a_retired_pick_line_names_the_person_and_counts_the_faces() -> None:
    records = RetiredPickRecords()

    one = records.worded(_retired({"person_id": "01P", "references": ["r1"]}))
    many = records.worded(
        _retired({"person_id": "01P", "references": [f"r{n}" for n in range(1200)]}, "Kept.")
    )

    assert one is not None and one.more == ()
    assert one.said == (
        DOER,
        " removed 1 face from the reference pictures of ",
        Named(kind="person", id="01P"),
    )
    assert many is not None and many.more == ("Kept.",)
    assert many.said[1] == " removed 1,200 faces from the reference pictures of "
    assert records.worded(_retired({"person_id": "01P", "references": []})) is None
    assert records.worded(_retired({"references": ["r1"]})) is None


def test_a_count_with_no_person_or_no_field_adds_to_nobody() -> None:
    found: dict[str, dict[str, int]] = {}

    store_strength._add(found, None, "matched", 3)
    store_strength._add(found, "01P", None, 3)
    assert found == {}
    store_strength._add(found, "01P", "matched", 3)
    assert found == {"01P": {"matched": 3}}
