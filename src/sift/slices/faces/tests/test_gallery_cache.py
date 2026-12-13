# SPDX-License-Identifier: AGPL-3.0-or-later
"""The reference gallery is built once, not once per file, held against a stamp read back off the
table, since six methods write a reference and a seventh would forget a flag."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

import pytest

from sift.kernel.content import Ingested
from sift.kernel.ids import new_id
from sift.slices.faces import tuning
from sift.slices.faces.models import Vector
from sift.slices.faces.recognize import pack
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import make_person, person_vector
from sift.slices.faces.tests.test_turned_faces import SQUARE_ON, _faces, library, picture

__all__ = ["library", "picture"]

pytestmark = [pytest.mark.integration]


async def _reference(store: Store, person_id: str) -> str:
    """One reference face for somebody, written the way the import path writes them."""
    reference_id = new_id()
    async with store._db.write() as connection:
        await connection.execute(
            "INSERT INTO face_references (id, person_id, crop_path, crop_digest, embedding,"
            " quality, origin, recognizer, pixels, created_at)"
            " VALUES (?, ?, ?, ?, ?, 1.0, 'added', 'buffalo_s', 100, 1)",
            (reference_id, person_id, f"{reference_id}.jpg", reference_id, b"\x00" * 8),
        )
    return reference_id


async def test_the_stamp_moves_when_a_reference_is_added(store: Store, person: str) -> None:
    before = await store.reference_stamp()

    await _reference(store, person)

    assert await store.reference_stamp() != before


async def test_the_stamp_moves_when_one_is_removed(store: Store, person: str) -> None:
    reference_id = await _reference(store, person)
    with_one = await store.reference_stamp()

    async with store._db.write() as connection:
        await connection.execute("DELETE FROM face_references WHERE id = ?", (reference_id,))

    assert await store.reference_stamp() != with_one


async def test_swapping_one_for_another_still_moves_the_stamp(store: Store, person: str) -> None:
    """A removal and an addition together leave the count, and the stamp still moves."""
    first = await _reference(store, person)
    before = await store.reference_stamp()

    async with store._db.write() as connection:
        await connection.execute("DELETE FROM face_references WHERE id = ?", (first,))
    await _reference(store, person)

    after = await store.reference_stamp()
    held = await store._db.fetch_one("SELECT COUNT(*) AS n FROM face_references", ())
    assert held is not None and held["n"] == 1, "the count is deliberately unchanged in this case"
    assert after != before, "and the stamp still has to move, or the cache goes stale silently"


async def test_a_retired_starter_moves_the_stamp(store: Store, person: str) -> None:
    reference_id = await _reference(store, person)
    before = await store.reference_stamp()

    async with store._db.write() as connection:
        await connection.execute(
            "UPDATE face_references SET retired_at = 5 WHERE id = ?", (reference_id,)
        )

    assert await store.reference_stamp() != before
    assert await store.references_moved_since(before) == [person]


async def test_an_unchanged_table_gives_the_same_stamp(store: Store, person: str) -> None:
    """Reading twice over untouched rows answers the same, or nothing is reused."""
    await _reference(store, person)

    assert await store.reference_stamp() == await store.reference_stamp()


async def test_workers_asking_together_build_the_gallery_once(service: FaceService) -> None:
    """A pass's workers all ask at its first file: one build, the others wait for its answer."""
    asked = 0
    real = service._store.reference_vectors

    async def slow(recognizer: str) -> list[tuple[str, str, bytes]]:
        nonlocal asked
        asked += 1
        await asyncio.sleep(0.05)
        return await real(recognizer)

    service._store.reference_vectors = slow  # type: ignore[method-assign]
    galleries = await asyncio.gather(*(service._gallery_for(1, "buffalo_s") for _ in range(6)))

    assert asked == 1
    assert all(one is galleries[0] for one in galleries)


async def _described(
    store: Store,
    person_id: str,
    vectors: list[Vector],
    origin: str,
    recognizer: str = "buffalo_s",
) -> list[str]:
    made = []
    async with store._db.write() as connection:
        for vector in vectors:
            reference_id = new_id()
            made.append(reference_id)
            await connection.execute(
                "INSERT INTO face_references (id, person_id, crop_path, crop_digest, embedding,"
                " quality, origin, recognizer, pixels, created_at)"
                " VALUES (?, ?, ?, ?, ?, 1.0, ?, ?, 100, 1)",
                (
                    reference_id,
                    person_id,
                    f"{reference_id}.jpg",
                    reference_id,
                    pack(vector),
                    origin,
                    recognizer,
                ),
            )
    return made


async def test_only_the_people_whose_references_moved_are_built_again(
    service: FaceService, store: Store
) -> None:
    """A held gallery reads again only the people moved since it was built, and comes out as the
    whole build: the same rows in the same order, the same starters, the same counts."""
    ada, bryn, cai, dora = [
        await make_person(store._db, name) for name in ("Ada", "Bryn", "Cai", "Dora")
    ]
    await _described(store, ada, [person_vector(0, v) for v in range(4)], "added")
    await _described(store, bryn, [person_vector(1, v) for v in range(3)], "confirmed")
    (starter,) = await _described(store, cai, [person_vector(2)], "seed")
    await _described(store, dora, [person_vector(3, v) for v in range(5)], "added")
    groups = tuning.MATCH_GROUPS
    first = await service._references_for(groups, "buffalo_s")
    whole, some = 0, []
    real_whole, real_some = store.reference_vectors, store.reference_vectors_of

    async def every(recognizer: str) -> list[tuple[str, str, bytes]]:
        nonlocal whole
        whole += 1
        return await real_whole(recognizer)

    async def these(recognizer: str, people: Sequence[str]) -> list[tuple[str, str, bytes]]:
        some.append(sorted(people))
        return await real_some(recognizer, people)

    store.reference_vectors = every  # type: ignore[method-assign]
    store.reference_vectors_of = these  # type: ignore[method-assign]
    await _described(store, bryn, [person_vector(4)], "added")
    async with store._db.write() as connection:
        await connection.execute("DELETE FROM face_references WHERE id = ?", (starter,))

    kept = await service._references_for(groups, "buffalo_s")
    service._gallery = None
    fresh = await service._references_for(groups, "buffalo_s")

    assert (whole, some) == (1, [sorted([bryn, cai])]), "the second build read two people"
    assert kept is not first and cai not in kept.gallery.people
    assert kept.gallery.people == fresh.gallery.people
    assert kept.gallery.vectors.tobytes() == fresh.gallery.vectors.tobytes()
    assert kept.gallery.starters_only == fresh.gallery.starters_only
    assert kept.counts == fresh.counts == await store.reference_counts(recognizer="buffalo_s")


async def test_a_file_scanned_reads_no_reference_and_no_other_files_refusals(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the references unmoved, matching one file's faces reads the stamp, these faces'
    refusals and the file's own rows: never a reference, never the library's refusals."""
    await _described(
        store, person, [person_vector(0, v) for v in range(3)], "added", "test-recognizer"
    )
    faces = await _faces(store, picture.asset.id, [(person_vector(0, 1), SQUARE_ON)])
    configured = await service.configuration()
    await service._attribute(faces, configured, asset_id=picture.asset.id)
    asked: list[str] = []
    for method in ("fetch_all", "fetch_one", "sweep_all"):
        real = getattr(store._db, method)

        def counted(sql: Any, *args: Any, _real: Any = real, **kwargs: Any) -> Any:
            asked.append(" ".join(str(getattr(sql, "sql", sql)).split()))
            return _real(sql, *args, **kwargs)

        monkeypatch.setattr(store._db, method, counted)

    await service._attribute(faces, configured, asset_id=picture.asset.id)

    reads = [one for one in asked if one.lstrip().upper().startswith(("SELECT", "WITH"))]
    assert not [one for one in reads if "face_references" in one], reads
    assert not [one for one in reads if "FROM face_rejections" in one], reads
    assert len(reads) <= 5, reads
