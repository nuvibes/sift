# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether the library still owes a file anything: what a folder's rule waits for before it moves
the file. A file a pass gave up on is finished; so is one only lacking what nothing will make."""

from __future__ import annotations

import dataclasses

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.slices.importing.products import FinishedFiles, unfinished_among
from sift.testing.fixtures import LibraryRoot

from .test_build import Made, a_probed_file, registry_of

pytestmark = pytest.mark.anyio


class _Policy:
    """The import policy, refusing one job type for one file."""

    def __init__(self, refused: tuple[str, str] | None = None) -> None:
        self.refused = refused
        self.asked: list[tuple[str, str | None]] = []

    async def allows(self, job_type: str, asset_id: str | None = None) -> bool:
        self.asked.append((job_type, asset_id))
        return (job_type, asset_id) != self.refused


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

    assert await unfinished_among(registry, content_store, [a, b], wanted=_Policy().allows) == set()


async def test_work_a_folder_refuses_is_not_waited_for(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> None:
    a, b = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "ab"]
    registry = registry_of(Made("faces", {a, b}))
    faces = registry.get("faces")
    assert faces is not None
    registry._products["faces"] = dataclasses.replace(faces, governed_by="face_scan")
    policy = _Policy(refused=("face_scan", a))

    assert await unfinished_among(registry, content_store, [a, b], wanted=policy.allows) == {b}
    assert sorted(policy.asked) == sorted([("face_scan", a), ("face_scan", b)])
