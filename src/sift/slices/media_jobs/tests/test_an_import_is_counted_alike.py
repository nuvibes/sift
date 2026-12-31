# SPDX-License-Identifier: AGPL-3.0-or-later
"""An import's Identify tasks name no products, and are the work of every pass they are for."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.jobs import JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.holding import Holding, Pause
from sift.kernel.jobs.queue import LiveWork
from sift.kernel.jobs.registry import products_of_job
from sift.kernel.jobs.switchboard import Switchboard
from sift.slices.media_jobs.activity_families import WAITING_FOR_QUIET_HOURS, _families
from sift.slices.media_jobs.activity_wire import KindOfWork
from sift.slices.media_jobs.pass_row import FamilyOfWork
from sift.slices.media_jobs.presses import Presses
from sift.slices.media_jobs.tests.test_api import app, client, sign_in
from sift.testing.jobs import seed_job

pytestmark = pytest.mark.integration

__all__ = ["app", "client"]

#: What an arriving file is read for: watermarks alone, and Smart Search beside it.
WATERMARKS = {"watermarks.enabled": True, "watermarks.read_on_import": True}
SMART_SEARCH = {"semantic.enabled": True, "semantic.describe_on_import": True}

FILES = [f"01HX00000000000000000000D{n}" for n in range(3)]


def _said(client: TestClient) -> dict[str, Any]:
    """Activity's passes, which the Tasks cards draw their work from."""
    families = client.get("/api/jobs").json()["families"]
    return {key: one["record"] for key, one in families.items()}


def _counts(record: dict[str, Any]) -> tuple[int, int]:
    """Its tasks waiting and running."""
    return record["waiting"], record["running"]


def _switch(client: TestClient, values: dict[str, bool]) -> None:
    answer = client.put("/api/settings", json={"values": values})
    assert answer.status_code == 204, answer.text


def _write(client: TestClient, statement: str, params: tuple[object, ...]) -> None:
    assert client.portal is not None
    database = client.app.state.database  # type: ignore[attr-defined]
    client.portal.call(database.execute, statement, params)


def test_an_imports_tasks_are_counted_in_every_pass_they_are_for(client: TestClient) -> None:
    sign_in(client, "admin")
    path = client.app.state.database.path  # type: ignore[attr-defined]
    # Blocked, which waits as a queued row does and no worker of the app takes.
    for one in FILES:
        payload: dict[str, object] = {"asset_id": one, "arrived": True}
        seed_job(path, one, state="blocked", job_type="identify_file", payload=payload)

    rows = _said(client)
    assert _counts(rows["identify"]) == (0, 0), "nothing is on"

    # The models are not here, so none can run; they are counted all the same.
    # Queued before a switch moved, they are the work of what the switches say now.
    _switch(client, WATERMARKS)
    rows = _said(client)
    assert _counts(rows["identify"]) == (3, 0) and _counts(rows["semantic"]) == (0, 0)

    _switch(client, SMART_SEARCH)
    rows = _said(client)
    assert _counts(rows["identify"]) == _counts(rows["semantic"]) == (3, 0)

    _write(
        client,
        "UPDATE jobs SET state = 'running', claimed_by = 'w', heartbeat_at = unixepoch(),"
        " started_at = unixepoch() WHERE id = ?",
        (FILES[0],),
    )
    rows = _said(client)
    # With no models here, one that starts finds that out and is blocked: nothing is worked on.
    assert rows["identify"]["state"] == rows["semantic"]["state"] == "cannot_run"
    assert _counts(rows["identify"]) == _counts(rows["semantic"]) == (2, 1)


async def test_a_row_is_the_work_of_what_it_names_before_what_its_kind_makes(
    clean_handlers: None,
) -> None:
    """A pause of a product still holds only what names it (`named`), as the claim reads it; a
    question that fails says nobody's, and never stops the read."""

    async def makes() -> list[str]:
        return ["faces", "meaning"]

    async def fails() -> list[str]:
        raise RuntimeError("no settings")

    async def nothing(_context: object) -> None:
        return None

    carrier: dict[str, Any] = {"name": "Test job", "carries_products": True}
    register_handler("asks", nothing, **carrier, unnamed_make=makes)
    register_handler("fails", nothing, **carrier, unnamed_make=fails)
    register_handler("plain", nothing, name="Test job")
    assert await products_of_job("asks", {"products": ["music"]}) == ("music",)
    assert await products_of_job("asks", {"arrived": True}) == ("faces", "meaning")
    assert await products_of_job("fails", {}) == ()
    assert await products_of_job("plain", {"products": ["music"]}) is None


async def _identify_row(held: int, pause: Pause, line: LiveWork) -> FamilyOfWork:
    async def nothing(_context: object) -> None:
        return None

    async def kept(_pause: Pause) -> None:
        return None

    register_handler(
        "file", nothing, name="Test job", family=Family.GENERATE, carries_products=True
    )
    holding = Holding(lambda: None, keep=kept)
    holding.restore(pause)
    pool: Any = SimpleNamespace(
        concurrency=4, limits={}, holding=holding, found_nothing_within=lambda seconds: False
    )
    queue: Any = object()
    rows = await _families(
        {"file": KindOfWork(done=0, outstanding=line.count, failed=0)},
        None,
        Switchboard(),
        pool,
        queue,
        held={"file": held},
        live=[line],
    )
    return rows["identify"]


@pytest.mark.parametrize(("held", "said"), [(3, WAITING_FOR_QUIET_HOURS), (2, None)])
async def test_a_pass_whose_every_carried_task_waits_for_quiet_hours_says_so(
    held: int, said: str | None, clean_handlers: None
) -> None:
    line = LiveWork("file", False, ("faces",), 3, 0, named=False)
    assert (await _identify_row(held, Pause(), line)).reason == said


@pytest.mark.parametrize("named", [True, False])
async def test_a_pause_of_a_product_holds_a_row_that_names_it_and_no_other(
    named: bool, clean_handlers: None
) -> None:
    """The claim passes over no row that names nothing, so the pass goes on."""
    line = LiveWork("file", False, ("faces",), 3, 0, named=named)
    pause = Pause(products=frozenset({"faces"}))
    assert (await _identify_row(0, pause, line)).paused is named


async def test_the_queues_grouped_reads_say_whose_an_unnamed_row_is(
    job_queue: JobQueue, clean_handlers: None
) -> None:
    async def makes() -> list[str]:
        return ["faces"]

    async def nothing(_context: object) -> None:
        return None

    register_handler("file", nothing, name="Test job", carries_products=True, unnamed_make=makes)
    await job_queue.enqueue("file", {"asset_id": "a", "arrived": True})
    await job_queue.enqueue("file", {"asset_id": "b", "products": ["music"]})
    live = await job_queue.live_products(["file"])
    assert {(one.products, one.named) for one in live} == {(("faces",), False), (("music",), True)}
    pressed = await job_queue.live_by_press(["file"])
    assert {(one.products, one.named) for one in pressed} == {
        (("faces",), False),
        (("music",), True),
    }


@pytest.mark.parametrize(("named", "left"), [(True, (2, 88, 0)), (False, (2, 0, 88))])
async def test_only_a_run_over_the_library_reaches_the_files_no_task_is_about(
    named: bool, left: tuple[int, int, int], clean_handlers: None
) -> None:
    """Ninety files lack faces and two have a task. Handed out by a run going over the library,
    whose tasks name what they make, the rest are coming; a file's own task on its way in
    reaches no other, and the rest wait for a press."""

    async def nothing(_context: object) -> None:
        return None

    family: dict[str, Any] = {"name": "Test job", "family": Family.IDENTIFY}
    register_handler("face_scan", nothing, **family)
    register_handler("identify_file", nothing, **family, carries_products=True)
    line = LiveWork(
        type="identify_file",
        pressed=False,
        products=("faces",),
        count=2,
        since=0,
        named=named,
    )
    queue: Any = object()
    rows = await _families(
        {
            "face_scan": KindOfWork(done=10, outstanding=0, failed=0, waiting=90, total=100),
            "identify_file": KindOfWork(done=0, outstanding=2, failed=0),
        },
        None,
        Switchboard(),
        None,
        queue,
        held={},
        live=[line],
        standing={"face_scan": 88},
        arriving={"face_scan": {"image": 2}},
        presses={Family.IDENTIFY: Presses()},
    )
    found = rows["identify"].record
    assert (found.left.queued, found.left.coming, found.left.on_request) == left
    assert (found.done, found.total, found.with_the_read) == (10, 100, None)


@pytest.mark.parametrize(
    ("reading", "coming", "state"), [(3, 90, "working"), (3, 0, "idle"), (0, 90, "idle")]
)
async def test_a_pass_whose_files_are_on_their_way_through_the_read_is_under_way(
    reading: int, coming: int, state: str, clean_handlers: None
) -> None:
    """An arriving file's own tasks fingerprint it, with no run of the pass begun: its row said its
    files start as files are imported, or waited for changes, while its count rose."""

    async def nothing(_context: object) -> None:
        return None

    register_handler("probe", nothing, name="Reading", family=Family.SCAN)
    register_handler("fingerprint_file", nothing, name="Printing", family=Family.FINGERPRINT)
    queue: Any = object()
    rows = await _families(
        {
            "probe": KindOfWork(done=10, outstanding=reading, failed=0, waiting=90, total=100),
            "fingerprint_file": KindOfWork(done=10, outstanding=0, failed=0, waiting=90, total=100),
        },
        None,
        Switchboard(),
        None,
        queue,
        held={},
        live=[],
        standing={"fingerprint_file": 90 - coming},
        coming={"fingerprint_file": coming},
    )
    assert rows["fingerprint"].record.state == state
