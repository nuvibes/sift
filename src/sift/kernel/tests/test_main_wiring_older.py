# SPDX-License-Identifier: AGPL-3.0-or-later
"""What has the files a task never got to looked for, and which tasks begin on them by themselves."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from sift.kernel.tests.test_main_wiring import (
    _capture_settings_reaction,
    _CatchUpContent,
    _ChosenShape,
    _Fetches,
    _Hub,
    _Marks,
    _Recognition,
    _Segments,
    _Sets,
    _SettledQueue,
    _Tiles,
)
from sift.slices import importing, media_jobs, semantic
from sift.wiring import catch_up, work_ahead
from sift.wiring import products as products_wiring

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("key", ["tasks.faces.when", importing.GENERATE_KEY, semantic.ENABLED_KEY])
async def test_what_starts_a_task_by_itself_has_the_older_files_looked_for(
    key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A When, the old switch it was, or a feature turned on."""
    react, parts = _capture_settings_reaction(monkeypatch, _Hub(**{key: True}))

    await react({key})

    assert (importing.OLDER_FILES, 0) in parts["queue"].settled


async def test_a_start_has_the_older_files_looked_for_after_all_it_owes(tmp_path: Path) -> None:
    queue = _SettledQueue()

    await catch_up.catch_up(
        _CatchUpContent(probes=True),  # type: ignore[arg-type]
        queue,  # type: ignore[arg-type]
        _Marks(),  # type: ignore[arg-type]
        _Fetches(),  # type: ignore[arg-type]
        _ChosenShape(),  # type: ignore[arg-type]
        tmp_path,
        _Recognition(),  # type: ignore[arg-type]
        _Segments(),  # type: ignore[arg-type]
        _Sets(),  # type: ignore[arg-type]
        _Tiles(),  # type: ignore[arg-type]
        older_files=True,
    )

    assert queue.asked == [media_jobs.KEEP_PROBES, importing.OLDER_FILES]


async def test_a_run_nobody_pressed_is_counted_ahead_over_the_library() -> None:
    """It names every folder for its own figures; a count over them would be one more to keep."""
    payload = {"products": ["previews"], "roots": ["r1", "r2"], "older": True}
    assert work_ahead._asked_for([payload]) == (["previews"], None)


@pytest.mark.parametrize(("when", "begins"), [("work", True), ("quiet", False), ("press", False)])
async def test_only_as_files_are_imported_begins_a_task_by_itself(
    when: str, begins: bool, clean_handlers: None
) -> None:
    """And a download of models that ends has the older files looked for."""
    heard: dict[str, Any] = {}
    asked: list[str] = []

    class _Queue:
        def listen_for_settled(self, job_type: str, listener: Any, **_how: Any) -> None:
            heard[job_type] = listener

        async def enqueue_when_settled(self, job_type: str, **_how: Any) -> str:
            asked.append(job_type)
            return "job"

        def listen_for_called_off(self, listener: Any) -> None:
            heard["called off"] = listener

    class _Library:
        async def roots(self) -> list[Any]:
            return [SimpleNamespace(id="r1")]

    registry = importing.ProductRegistry(night_start=cast(Any, None))
    hub = _Hub(**{"tasks.faces.when": when})
    older = products_wiring._older_files(
        registry,
        cast(Any, SimpleNamespace(gates={"face_scan": ("faces.enabled",)})),
        cast(Any, SimpleNamespace(library=_Library(), content=None, database=None)),
        cast(Any, hub),
        cast(Any, _Queue()),
    )

    assert await older.begins("faces") is begins
    assert await older.folders() == ["r1"]
    assert heard.pop("called off") == older.call_off
    assert registry.pressed == older.pressed
    assert older.set_by("faces") == {"tasks.faces.when"}, "with no product of that name here"
    registry.register(cast(Any, SimpleNamespace(key="faces", governed_by="face_scan")))
    assert older.set_by("faces") == {"tasks.faces.when", "faces.enabled"}
    assert len(heard) == 3
    for listener in heard.values():
        await listener("a job")
    assert asked == [importing.OLDER_FILES] * 3
