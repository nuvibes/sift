# SPDX-License-Identifier: AGPL-3.0-or-later
"""Models copied in while Sift was stopped: at the next start, the files' tasks parked for lack of
them run again, whichever kind came, and a start with nothing new starts none."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.ids import new_id
from sift.kernel.jobs import (
    WAITS_FOR_A_SIGN_IN,
    JobContext,
    JobQueue,
    JobState,
    register_handler,
)
from sift.kernel.jobs.families import Family
from sift.kernel.tests.test_main_wiring import (
    _CatchUpContent,
    _ChosenShape,
    _Fetches,
    _Marks,
    _Recognition,
    _Segments,
    _Sets,
    _Tiles,
)
from sift.slices import faces
from sift.slices.importing import IDENTIFY_FILE, ProductRegistry
from sift.slices.importing.jobs import ARRIVED
from sift.slices.importing.parked import ParkedFiles
from sift.slices.importing.tests.test_build import Made, a_probed_file, registry_of
from sift.testing.fixtures import LibraryRoot
from sift.wiring import catch_up

pytestmark = pytest.mark.anyio

MISSING = "Its models aren't here."
KINDS = ("faces", "meaning", "watermarks")


class Policy:
    """The import switches: the work wanted for a file that lands."""

    def __init__(self, *wanted: str) -> None:
        self.wanted = wanted

    async def allowed_among(self, job_type: str, asset_ids: Sequence[str]) -> set[str]:
        return set(asset_ids) if job_type in self.wanted else set()


class Library:
    """One read file with its parked task, and which kinds of model are on the disk."""

    def __init__(self, queue: JobQueue, content: ContentStore, file: str) -> None:
        self.queue, self.content, self.file = queue, content, file
        self.here: set[str] = set()
        self.made = {key: Made(key, {file}, family=Family.IDENTIFY) for key in KINDS}
        self.policy = Policy(*KINDS)

    def _products(self) -> ProductRegistry:
        registry = registry_of()

        def why(key: str) -> object:
            async def cannot_run() -> str | None:
                return None if key in self.here else MISSING

            return cannot_run

        for key, made in self.made.items():
            registry.register(
                replace(made.product(), cannot_run=why(key), governed_by=key)  # type: ignore[arg-type]
            )
        # A product with no models is never what a parked task waits for.
        registry.register(Made("pictures", {self.file}).product())
        return registry

    async def park(
        self, payload: dict[str, object], words: str = faces.MODELS_NOT_INSTALLED
    ) -> str:
        job_id = await self.queue.enqueue(IDENTIFY_FILE, {"asset_id": self.file, **payload})
        worker = new_id()
        job = await self.queue.claim(worker)
        assert job is not None and job.id == job_id
        assert await self.queue.block(job_id, worker, words)
        return job_id

    async def start(self, tmp_path: Path) -> None:
        missing = None if "faces" in self.here else faces.MODELS_NOT_INSTALLED
        await catch_up.catch_up(
            _CatchUpContent(),  # type: ignore[arg-type]
            self.queue,
            _Marks(),  # type: ignore[arg-type]
            _Fetches(),  # type: ignore[arg-type]
            _ChosenShape(),  # type: ignore[arg-type]
            tmp_path,
            _Recognition(missing=missing),  # type: ignore[arg-type]
            _Segments(),  # type: ignore[arg-type]
            _Sets(),  # type: ignore[arg-type]
            _Tiles(),  # type: ignore[arg-type]
            parked=ParkedFiles(self._products(), self.policy, self.content),
        )

    async def state(self, job_id: str) -> JobState:
        job = await self.queue.get(job_id)
        assert job is not None
        return job.state


@pytest.fixture
async def library(
    job_queue: JobQueue,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    clean_handlers: None,
) -> Library:
    async def nothing(_context: JobContext) -> None:
        return None

    register_handler(
        IDENTIFY_FILE,
        nothing,
        name="Identifying file",
        family=Family.IDENTIFY,
        carries_products=True,
    )
    file = await a_probed_file(library_root, content_store, settings, "a.mp4")
    return Library(job_queue, content_store, file)


@pytest.mark.parametrize("payload", [{"products": list(KINDS)}, {ARRIVED: True}])
@pytest.mark.parametrize("kind", KINDS)
async def test_models_copied_in_while_stopped_start_the_task_parked_without_them(
    library: Library, tmp_path: Path, kind: str, payload: dict[str, object]
) -> None:
    parked = await library.park(payload)
    library.here = {kind}

    await library.start(tmp_path)

    assert await library.state(parked) is JobState.QUEUED


@pytest.mark.parametrize("payload", [{"products": list(KINDS)}, {ARRIVED: True}])
async def test_a_start_with_nothing_new_starts_nothing(
    library: Library, tmp_path: Path, payload: dict[str, object]
) -> None:
    """No models at all; then those already tried on the file, whose task waits for the faces'."""
    parked = await library.park(payload)
    await library.start(tmp_path)
    assert await library.state(parked) is JobState.BLOCKED

    library.here = {"meaning", "watermarks"}
    for key in library.here:
        library.made[key].lacking.clear()
    await library.start(tmp_path)

    assert await library.state(parked) is JobState.BLOCKED


async def test_models_the_parked_task_was_never_to_use_start_nothing(
    library: Library, tmp_path: Path
) -> None:
    """A press for faces alone, and a file that landed where the switches leave Smart Search off."""
    library.here = {"meaning"}
    pressed = await library.park({"products": ["faces"]})
    await library.start(tmp_path)
    assert await library.state(pressed) is JobState.BLOCKED

    await library.queue.cancel(pressed)
    library.policy = Policy("faces")
    landed = await library.park({ARRIVED: True})
    await library.start(tmp_path)
    assert await library.state(landed) is JobState.BLOCKED


async def test_a_task_past_the_first_page_of_the_parked_is_reached(
    library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.slices.importing import parked as parked_files

    monkeypatch.setattr(parked_files, "MAX_PAGE_SIZE", 1)
    library.here = {"meaning"}
    wants = await library.park({"products": ["faces", "meaning"]})
    # Newer, so read first, and lacking nothing that has come.
    await library.park({"products": ["faces"], "again": True})

    await library.start(tmp_path)

    assert await library.state(wants) is JobState.QUEUED


async def test_a_task_0_2_8_parked_for_the_models_starts_once_they_are_here(
    library: Library, tmp_path: Path
) -> None:
    """0.2.8 released a task by its type, so an update can find it waiting in words since changed."""
    parked = await library.park(
        {"products": list(KINDS)},
        "The recognition models haven't been downloaded yet. This will run as soon as they are"
        " downloaded.",
    )
    await library.start(tmp_path)
    assert await library.state(parked) is JobState.BLOCKED
    library.here.add("faces")
    await library.start(tmp_path)
    assert await library.state(parked) is JobState.QUEUED


@pytest.mark.parametrize(
    "stored",
    [
        "Waiting for your password to unlock the stash-box keys.",
        "Waiting for your password to unlock the saved cookies for example.org.",
        "Waiting for someone to sign in",
    ],
)
def test_a_task_0_2_8_parked_for_a_sign_in_is_known_by_its_words(stored: str) -> None:
    assert stored.startswith(WAITS_FOR_A_SIGN_IN)
