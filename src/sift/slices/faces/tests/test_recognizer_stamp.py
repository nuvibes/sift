# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Ingested, LibraryStore, Root
from sift.kernel.db import Database
from sift.kernel.ingress import Origin, verify_ingress
from sift.kernel.sampling import FACE_SAMPLING_VERSION
from sift.slices.faces.models import (
    Appearance,
    Box,
    Described,
    Detection,
    Quality,
    ScanStatus,
)
from sift.slices.faces.store import PassRecord, Remeasured, Store
from sift.slices.faces.tests.conftest import person_vector
from sift.slices.faces.tuning import QUALITY_VERSION

pytestmark = pytest.mark.integration

CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"

_THEN = "test-recognizer"
_NOW = "test-recognizer-two"


@pytest.fixture
async def library(library_store: LibraryStore, tmp_path: Path) -> Root:
    directory = tmp_path / "library"
    directory.mkdir()
    return await library_store.create_root(name="Clips", abs_path=directory)


@pytest.fixture
async def clip(content_store: ContentStore, library: Root, settings: Settings) -> Ingested:
    target = Path(str(library.abs_path)) / "clip.mp4"
    target.write_bytes((CORPUS / "accepted.mp4").read_bytes())
    checked = verify_ingress(target, origin=Origin.SCAN, settings=settings)
    return await content_store.ingest(checked, root_id=library.id, rel_path="clip.mp4")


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


def a_pass_record(recognizer: str = _THEN) -> PassRecord:
    return PassRecord(
        status=ScanStatus.NONE_IDENTIFIED,
        depth="fast",
        coverage=1.0,
        frames_sampled=1,
        detector="test-detector",
        recognizer=recognizer,
        settings_digest="abcd1234",
    )


async def _scanned(store: Store, asset_id: str, *, faces: int = 1) -> list[str]:
    return await store.replace_pass(
        asset_id,
        [an_appearance(index * 1000, who=index) for index in range(faces)],
        [[b"\xff\xd8\xff a picture"] for _ in range(faces)],
        a_pass_record(),
    )


async def test_a_scan_row_says_which_code_scored_and_sampled_it(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    await _scanned(store, clip.asset.id)

    row = await temp_db.fetch_one(
        "SELECT quality_version, sampling_version FROM face_scans WHERE asset_id = ?",
        (clip.asset.id,),
    )
    assert row is not None
    assert int(row["quality_version"]) == QUALITY_VERSION
    assert int(row["sampling_version"]) == FACE_SAMPLING_VERSION


async def test_a_naming_remembered_says_what_described_the_face(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    tracks = await _scanned(store, clip.asset.id)
    person = await _a_person(temp_db)

    await store.remember_confirmation(tracks[0], person)

    row = await temp_db.fetch_one("SELECT recognizer FROM face_confirmations", ())
    assert row is not None
    assert str(row["recognizer"]) == _THEN


async def test_a_face_set_aside_and_a_hand_grouping_say_it_too(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    tracks = await _scanned(store, clip.asset.id, faces=2)

    pile = await store.set_aside(tracks)
    assert pile is not None
    await store.remember_ignored(pile)
    moved = await store.move_tracks(tracks[:1], None)
    assert moved is not None
    await store.remember_grouping(moved)

    for statement in (
        "SELECT recognizer FROM face_ignored",
        "SELECT recognizer FROM face_grouping",
    ):
        rows = list(await temp_db.fetch_all(statement, ()))
        assert rows, statement
        assert {str(row["recognizer"]) for row in rows} == {_THEN}, statement


async def test_a_pile_says_what_described_the_faces_it_holds(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    tracks = await _scanned(store, clip.asset.id, faces=2)

    pile = await store.set_aside(tracks)

    row = await temp_db.fetch_one("SELECT recognizer FROM face_piles WHERE id = ?", (pile,))
    assert row is not None
    assert str(row["recognizer"]) == _THEN


async def test_a_model_swap_carries_the_stamp_onto_the_decision_it_rewrites(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    tracks = await _scanned(store, clip.asset.id)
    person = await _a_person(temp_db)
    await store.remember_confirmation(tracks[0], person)
    faces = await store.faces_of(tracks[0])
    previous = await temp_db.fetch_one(
        "SELECT embedding FROM face_detections WHERE id = ?", (faces[0].id,)
    )
    assert previous is not None

    await store.remeasure_file(
        clip.asset.id,
        [
            Remeasured(
                id=faces[0].id,
                previous=bytes(previous["embedding"]),
                embedding=b"\x01" * 32,
                strength=1.0,
            )
        ],
        gone=[],
        recognizer=_NOW,
    )

    row = await temp_db.fetch_one("SELECT recognizer, embedding FROM face_confirmations", ())
    assert row is not None
    assert str(row["recognizer"]) == _NOW
    assert bytes(row["embedding"]) == b"\x01" * 32


async def test_every_read_that_decides_a_scan_is_stale_asks_the_two_code_versions(
    store: Store, clip: Ingested, temp_db: Database
) -> None:
    await _scanned(store, clip.asset.id)
    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE face_scans SET quality_version = quality_version - 1 WHERE asset_id = ?",
            (clip.asset.id,),
        )

    digest = "abcd1234"
    assert await store.settled_count(digest) == 0
    assert await store.unsettled_among([clip.asset.id], digest) == {clip.asset.id}

    lacking = store.lack(digest)
    rows = await temp_db.fetch_all(
        "SELECT a.id FROM assets a WHERE"  # noqa: S608  # nosemgrep: sift-no-string-built-sql
        " " + lacking.condition,
        list(lacking.params),
    )
    assert [str(row["id"]) for row in rows] == [clip.asset.id]

    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE face_scans SET quality_version = quality_version + 1 WHERE asset_id = ?",
            (clip.asset.id,),
        )
    assert await store.settled_count(digest) == 1


async def _a_person(database: Database) -> str:
    from sift.kernel.ids import new_id

    person = new_id()
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
            (person, "Marisol Vane", "marisol vane"),
        )
    return person
