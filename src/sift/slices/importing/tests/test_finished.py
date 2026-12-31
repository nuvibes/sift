# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether the library still owes a file anything: what a folder's rule waits for before it moves
the file. A file a pass gave up on is finished; so is one only lacking what nothing will make."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Within, wanted_outside
from sift.slices.importing.products import (
    FinishedFiles,
    ProductRegistry,
    lacking_on_page,
    unfinished_among,
)
from sift.testing.fixtures import LibraryRoot

from .test_build import Made, a_probed_file, registry_of

pytestmark = pytest.mark.anyio


class _Policy:
    """The import policy, refusing one job type for one file."""

    def __init__(self, refused: tuple[str, str] | None = None) -> None:
        self.refused = refused
        self.asked: list[tuple[str, str]] = []

    async def allowed_among(self, job_type: str, asset_ids: Sequence[str]) -> set[str]:
        self.asked += [(job_type, one) for one in asset_ids]
        return {one for one in asset_ids if (job_type, one) != self.refused}


async def test_a_file_a_pass_gave_up_on_is_finished_and_one_still_lacking_is_not(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> None:
    lacking, given_up, whole = [
        await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "abc"
    ]
    registry = registry_of(Made("pictures", {lacking, given_up}))
    await content_store.record_verdict(given_up, "pictures", code="no_frame", reason="No frame.")

    finished = FinishedFiles(registry, _Policy(), content_store)

    assert await finished.unfinished_among([lacking, given_up, whole]) == {lacking}


async def test_what_is_switched_off_or_not_ready_is_owed_to_nobody(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> None:
    a, b = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "ab"]
    registry = registry_of(Made("pictures", {a}, on=False), Made("faces", {b}))
    faces = registry.get("faces")
    assert faces is not None

    async def not_ready() -> None:
        return None

    # A product whose feature is not ready makes nothing, so nothing is lacking it.
    registry._products["faces"] = dataclasses.replace(faces, lack=not_ready)

    assert (
        await unfinished_among(registry, content_store, [a, b], wanted=_Policy().allowed_among)
        == set()
    )


async def test_work_a_folder_refuses_is_not_waited_for(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> None:
    a, b = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "ab"]
    registry = registry_of(Made("faces", {a, b}))
    faces = registry.get("faces")
    assert faces is not None
    registry._products["faces"] = dataclasses.replace(faces, governed_by="face_scan")
    policy = _Policy(refused=("face_scan", a))

    assert await unfinished_among(registry, content_store, [a, b], wanted=policy.allowed_among) == {
        b
    }
    assert sorted(policy.asked) == sorted([("face_scan", a), ("face_scan", b)])


async def test_a_folder_that_turns_work_on_is_waited_for_while_the_library_has_it_off(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> None:
    """The policy answers per file: the library's switch is only its word for silent folders."""
    a, b = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "ab"]
    registry = registry_of(Made("faces", {a, b}, on=False))
    faces = registry.get("faces")
    assert faces is not None
    registry._products["faces"] = dataclasses.replace(faces, governed_by="face_scan")
    policy = _Policy(refused=("face_scan", b))

    assert await unfinished_among(registry, content_store, [a, b], wanted=policy.allowed_among) == {
        a
    }


async def test_nothing_is_asked_about_a_product_no_file_lacks(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> None:
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    registry = registry_of(Made("pictures", {a}), Made("faces", set()))
    faces = registry.get("faces")
    assert faces is not None
    registry._products["faces"] = dataclasses.replace(faces, governed_by="face_scan")
    policy = _Policy()

    assert await unfinished_among(registry, content_store, [a], wanted=policy.allowed_among) == {a}
    assert policy.asked == []


class _Refusing:
    """A folder policy whose folders refuse one job type."""

    def __init__(self, job_type: str, roots: list[str]) -> None:
        self.job_type, self.roots = job_type, roots

    async def folder_term(self, job_type: str, *, as_if_on: bool = False) -> Within | None:
        return wanted_outside([self.roots]) if job_type == self.job_type else None


async def test_a_page_walked_for_one_product_offers_no_other_its_folder_refuses(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> None:
    """The page and the count name the same files: work a folder refuses is not handed out."""
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    made = registry_of(Made("pictures", {a}), Made("faces", {a}))
    registry = ProductRegistry(
        night_start=made.night_start, policy=_Refusing("face_scan", [library_root.id])
    )
    for product in made:
        governed = "face_scan" if product.key == "faces" else None
        registry.register(dataclasses.replace(product, governed_by=governed))

    lacking = await lacking_on_page(registry, ["pictures", "faces"], [a], content_store)

    assert lacking.by_file == {a: ["pictures"]}
