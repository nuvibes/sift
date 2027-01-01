# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import pytest

from sift.kernel.jobs.queue import JobCanceled
from sift.kernel.ledger import Actor
from sift.slices.semantic import jobs as semantic_jobs
from sift.slices.semantic.records import LibrarySet
from sift.slices.semantic.service import Readiness

pytestmark = pytest.mark.unit


@dataclass
class Job:
    id: str = "the-run"


@dataclass
class Queue:
    settled: list[tuple[str, ...]] = field(default_factory=list)
    unblocked: list[str | None] = field(default_factory=list)

    async def settle_into(self, job_types: Sequence[str], *, priority: int = 0) -> None:
        self.settled.append(tuple(job_types))

    async def unblock(
        self, *, job_type: str | None = None, waiting_for: str | None = None
    ) -> list[str]:
        self.unblocked.append(job_type)
        return ["parked"]


@dataclass
class Context:
    job: Job = field(default_factory=Job)
    queue: Queue = field(default_factory=Queue)
    payload: dict[str, Any] = field(default_factory=dict)
    progress: float | None = None
    note: str | None = None
    canceled: bool = False
    children: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    async def set_progress(self, value: float) -> None:
        self.progress = value

    async def set_note(self, value: str) -> None:
        self.note = value

    async def enqueue_child(self, job_type: str, payload: dict[str, Any] | None = None) -> str:
        self.children.append((job_type, payload or {}))
        return f"child-{len(self.children)}"

    async def raise_if_canceled(self) -> None:
        if self.canceled:
            raise JobCanceled("cancelled")


def ready(**overrides: Any) -> Readiness:
    values: dict[str, Any] = {
        "supported": True,
        "enabled": True,
        "ready": True,
        "family": "compact",
        "device": "cpu",
        "problem": None,
    }
    values.update(overrides)
    return Readiness(**values)


class Recording:
    def __init__(
        self, *, switched_on: bool = True, readiness: Readiness | None = None, frames: int = 3
    ) -> None:
        self.frames = frames
        self.switched_on = switched_on
        self._readiness = readiness or ready()
        self.described: list[str] = []
        self.installed: list[str] = []
        self.forced: list[bool] = []

    async def enabled(self) -> bool:
        return self.switched_on

    async def readiness(self) -> Readiness:
        return self._readiness

    async def describe_asset(self, asset_id: str, *, on_hold: bool = False) -> int:
        self.described.append(asset_id)
        return self.frames

    async def library_set(self) -> LibrarySet:
        return LibrarySet(reading="standard")

    async def install_models(
        self, *, progress: Any = None, force: bool = False, on_file: Any = None
    ) -> list[str]:
        self.forced.append(force)
        if progress is not None:
            progress(10, 100)
        return self.installed


async def test_describing_one_file_runs_it_and_reports_it_finished() -> None:
    service = Recording()
    context = Context(payload={"asset_id": "asset-1"})

    await semantic_jobs.describe(context, service=service)  # type: ignore[arg-type]

    assert service.described == ["asset-1"]
    assert context.progress == 1.0


async def test_a_description_written_asks_for_the_passes_that_read_descriptions() -> None:
    context = Context(payload={"asset_id": "asset-1"})
    await semantic_jobs.describe(context, service=Recording(), settles_into=("shoots_look",))  # type: ignore[arg-type]
    assert context.queue.settled == [("shoots_look",)]

    quiet = Context(payload={"asset_id": "asset-2"})
    await semantic_jobs.describe(quiet, service=Recording(frames=0), settles_into=("shoots_look",))  # type: ignore[arg-type]
    assert quiet.queue.settled == []


async def test_a_file_queued_before_the_switch_went_off_is_not_described() -> None:
    service = Recording(switched_on=False)
    context = Context(payload={"asset_id": "asset-1"})

    await semantic_jobs.describe(context, service=service)  # type: ignore[arg-type]

    assert service.described == []


async def test_fetching_the_models_reports_it_finished() -> None:
    service = Recording()
    service.installed = ["compact.pictures"]
    context = Context()

    await semantic_jobs.fetch_models(context, service=service)  # type: ignore[arg-type]

    assert context.progress == 1.0


@pytest.mark.parametrize("arrived", [["compact.pictures"], []])
async def test_the_models_arriving_release_the_files_parked_on_another_product(
    monkeypatch: pytest.MonkeyPatch, arrived: list[str]
) -> None:
    monkeypatch.setattr("sift.kernel.jobs.registered_product_carriers", lambda: {"makes_several"})
    service = Recording()
    service.installed = arrived
    context = Context()

    await semantic_jobs.fetch_models(context, service=service)  # type: ignore[arg-type]

    assert context.queue.unblocked == (["makes_several"] if arrived else [])


async def test_the_models_are_not_fetched_for_a_feature_nobody_switched_on() -> None:
    service = Recording(switched_on=False)
    context = Context()

    await semantic_jobs.fetch_models(context, service=service)  # type: ignore[arg-type]

    assert context.progress is None


async def test_a_download_publishes_its_progress_while_it_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    monkeypatch.setattr(semantic_jobs, "_PROGRESS_TICK", 0.01)

    class Slow(Recording):
        async def install_models(
            self, *, progress: Any = None, force: bool = False, on_file: Any = None
        ) -> list[str]:
            if progress is not None:
                progress(50, 100)
            await asyncio.sleep(0.05)
            return ["compact.pictures"]

    context = Context()

    await semantic_jobs.fetch_models(context, service=Slow())  # type: ignore[arg-type]

    assert context.progress == 1.0


async def test_cancelling_a_download_stops_it_asking_for_more(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    monkeypatch.setattr(semantic_jobs, "_PROGRESS_TICK", 0.01)
    told_to_stop: list[bool] = []

    class Watching(Recording):
        async def install_models(
            self, *, progress: Any = None, force: bool = False, on_file: Any = None
        ) -> list[str]:
            for _ in range(20):
                await asyncio.sleep(0.01)
                if progress is not None:
                    told_to_stop.append(progress(10, 100))
                    if not told_to_stop[-1]:
                        return []
            return []

    context = Context(canceled=True)

    with pytest.raises(JobCanceled):
        await semantic_jobs.fetch_models(context, service=Watching())  # type: ignore[arg-type]

    assert False in told_to_stop


async def test_a_download_that_has_not_started_publishes_no_progress(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    monkeypatch.setattr(semantic_jobs, "_PROGRESS_TICK", 0.01)
    published: list[float] = []

    class Silent(Recording):
        async def install_models(
            self, *, progress: Any = None, force: bool = False, on_file: Any = None
        ) -> list[str]:
            await asyncio.sleep(0.05)
            return []

    class Watching(Context):
        async def set_progress(self, value: float) -> None:
            published.append(value)
            self.progress = value

    await semantic_jobs.fetch_models(Watching(), service=Silent())  # type: ignore[arg-type]

    assert published == [1.0]


async def test_the_bar_says_which_file_of_the_set_is_arriving(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    monkeypatch.setattr(semantic_jobs, "_PROGRESS_TICK", 0.01)
    seen: list[tuple[float, str | None]] = []

    class ThreeFiles(Recording):
        async def install_models(
            self, *, progress: Any = None, force: bool = False, on_file: Any = None
        ) -> list[str]:
            for index, role in enumerate(("picture reader", "word reader", "vocabulary")):
                if on_file is not None:
                    on_file(index, 3, role)
                for _ in range(3):
                    await asyncio.sleep(0.01)
                    if progress is not None:
                        progress(50, 100)
            return ["a", "b", "c"]

    class Watching(Context):
        async def set_note(self, value: str) -> None:
            self.note = value
            seen.append((self.progress or 0.0, value))

    await semantic_jobs.fetch_models(Watching(), service=ThreeFiles())  # type: ignore[arg-type]

    notes = [note for _fraction, note in seen]
    assert "picture reader, 1 of 3" in notes
    assert "word reader, 2 of 3" in notes
    assert "vocabulary, 3 of 3" in notes
    fractions = [fraction for fraction, _note in seen]
    assert fractions == sorted(fractions)
    assert max(fractions) <= 1.0


async def test_a_repair_asks_for_the_files_to_be_fetched_again() -> None:
    service = Recording()
    context = Context(payload={"again": True})

    await semantic_jobs.fetch_models(context, service=service)  # type: ignore[arg-type]

    assert service.forced == [True]


async def test_an_ordinary_fetch_does_not_ask_for_them_again() -> None:
    service = Recording()

    await semantic_jobs.fetch_models(Context(), service=service)  # type: ignore[arg-type]

    assert service.forced == [False]


async def test_deleting_the_index_is_done_for_whoever_pressed_it() -> None:
    cleared: list[object] = []

    class Clearing:
        async def clear_index(self, actor: object) -> None:
            cleared.append(actor)

    pressed = Context()
    pressed.pressed_by = "user-1"  # type: ignore[attr-defined]
    unpressed = Context()
    unpressed.pressed_by = None  # type: ignore[attr-defined]

    await semantic_jobs.forget(pressed, service=Clearing())  # type: ignore[arg-type]
    await semantic_jobs.forget(unpressed, service=Clearing())  # type: ignore[arg-type]

    assert cleared == [Actor.user("user-1"), None]
    assert pressed.progress == 1.0 and unpressed.progress == 1.0
