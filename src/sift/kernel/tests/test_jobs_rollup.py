# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pool's minute line and a run's tally of files opened (`kernel/jobs/rollup.py`)."""

from __future__ import annotations

import pytest
from structlog.testing import capture_logs

from sift.kernel import log as log_module
from sift.kernel.jobs import rollup
from sift.kernel.jobs.queue import JobState
from sift.kernel.jobs.rollup import EMPTY, FAILED, NOTHING, PAUSED, PUT_OFF, Minute, RunOpens
from sift.testing.logs import uncached_log

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _fresh_log(monkeypatch: pytest.MonkeyPatch) -> None:
    """The module's logger as nothing has used it, so a capture sees its lines in any order."""
    uncached_log(monkeypatch, rollup)


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _summary(wall: int, **figures: object) -> dict[str, object]:
    return {"wall_ms": wall, **figures}


class Queue:
    """What the minute asks of the queue."""

    def __init__(self, tallies: dict[str, dict[str, int]] | None = None) -> None:
        self.claim_stopped: str | None = None
        self.held_by: dict[str, str] = {}
        self.tallies = tallies or {}
        self.reads = 0

    async def counts_by_type(self) -> dict[str, dict[str, int]]:
        self.reads += 1
        if self.tallies.get("broken"):
            raise OSError("the tallies could not be read")
        return self.tallies


async def test_an_idle_worker_says_why_from_the_claim_and_the_minute_s_tallies() -> None:
    clock = Clock()
    minute = Minute(every=60, clock=clock)
    queue = Queue({"probe": {"queued": 5}, "faces": {"paused": 2}, "music": {"blocked": 1}})
    assert minute.why(NOTHING, queue, None) == EMPTY  # nothing read yet
    await minute.say_if_due(2, queue)  # the first idle reads the tallies, says nothing
    assert queue.reads == 1
    await minute.say_if_due(2, queue)
    assert queue.reads == 1, "the tallies are read once a minute, not per idle poll"
    assert minute.why(PAUSED, queue, None) == PAUSED
    assert minute.why(NOTHING, queue, None) == NOTHING  # work waits, the claim named no hold
    assert minute.why(NOTHING, queue, 5.0) == PUT_OFF
    queue.held_by = {"probe": "cap", "scan": "not_ready"}
    assert minute.why(NOTHING, queue, 5.0) == "held_cap"
    # The reason the most rows wait on, not the one the most kinds do.
    minute._queued = {"probe": 5, "faces": 1, "music": 1}
    queue.held_by = {"probe": "lane_full", "faces": "cap", "music": "cap"}
    assert minute.why(NOTHING, queue, None) == "held_lane_full"
    queue.held_by = {"probe": "cap"}
    queue.claim_stopped = "exclusive"
    assert minute.why(NOTHING, queue, None) == "exclusive"
    minute.idled("held_cap", 4.0)
    clock.now = 61
    with capture_logs() as logs:
        await minute.say_if_due(2, queue)
    (line,) = logs
    assert line["idle_s"] == {"held_cap": 4.0} and line["kinds"] == {}
    assert line["waiting"] == {
        "faces": {"queued": 0, "paused": 2, "blocked": 0, "held_by": None},
        "music": {"queued": 0, "paused": 0, "blocked": 1, "held_by": None},
        "probe": {"queued": 5, "paused": 0, "blocked": 0, "held_by": "cap"},
    }
    queue.tallies = {"broken": {"queued": 1}}
    clock.now = 200
    with capture_logs() as logs:
        await minute.say_if_due(2, queue)
    assert logs == []


async def test_a_minute_says_per_kind_what_finished_failed_and_where_the_time_went() -> None:
    clock = Clock()
    minute = Minute(every=60, clock=clock)
    for _ in range(3):
        minute.began("probe")
    minute.ended("probe", "done", _summary(100, writer_wait_ms=5, opens=1, stages={"x": 40}))
    minute.ended(
        "probe", "done", _summary(300, writer_held_ms=7, tool_read_bytes=10, screens_waits=2)
    )
    minute.ended("probe", "failed", _summary(200, stages={"x": 2, "y": 1}))
    minute.began("faces")
    minute.ended("faces", "retrying", _summary(100, step_wait_ms=9, model_wait_ms=4, model_waits=2))
    minute.idled(NOTHING, 2.0)
    minute.idled(PAUSED, 1.5)
    minute.idled(NOTHING, -1.0)
    clock.now = 30
    with capture_logs() as logs:
        await minute.say_if_due(4, Queue())
    assert logs == []
    clock.now = 61
    with capture_logs() as logs:
        await minute.say_if_due(4, Queue())
    (line,) = logs
    assert line["event"] == "jobs.minute"
    assert (line["seconds"], line["workers"], line["busy_s"]) == (61, 4, 0.7)
    assert line["idle_s"] == {NOTHING: 2.0, PAUSED: 1.5}
    probe = line["kinds"]["probe"]
    assert (probe["finished"], probe["failed"], probe["peak_running"]) == (2, 1, 3)
    assert (probe["p50_ms"], probe["p95_ms"], probe["max_ms"]) == (200, 300, 300)
    assert probe["outcomes"] == {"done": 2, "failed": 1}
    assert (probe["writer_wait_ms"], probe["writer_held_ms"], probe["opens"]) == (5, 7, 1)
    assert probe["tool_read_bytes"] == 10 and probe["stages"] == {"x": 42, "y": 1}
    assert (probe["screens_waits"], probe["storage_waits"]) == (2, 0)
    faces = line["kinds"]["faces"]
    assert (faces["failed"], faces["step_wait_ms"]) == (1, 9)
    assert (faces["model_wait_ms"], faces["model_waits"]) == (4, 2)


async def test_the_minute_so_far_is_read_without_ending_it() -> None:
    clock = Clock()
    minute = Minute(every=60, clock=clock)
    minute.began("faces")
    minute.began("probe")
    minute.ended("probe", "done", _summary(100, writer_wait_ms=5, screens_wait_ms=9))
    minute.began("probe")
    minute.ended(
        "probe", "gave_way", _summary(20, storage_wait_ms=7, step_wait_ms=3, model_wait_ms=2)
    )
    clock.now = 12
    # A kind still in its first job has nothing to read yet; the screens are not in it.
    probe = rollup.KindSoFar(
        1, 120, 1, writer_wait_ms=5, storage_wait_ms=7, step_wait_ms=3, model_wait_ms=2
    )
    assert minute.so_far() == minute.so_far() == rollup.SoFar(0.0, 12.0, {"probe": probe})
    await minute.say(2, Queue())
    assert minute.so_far() == rollup.SoFar(12.0, 0.0, {})


def test_the_minute_so_far_counts_the_jobs_past_the_times_it_keeps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rollup, "KEPT_TIMES", 2)
    minute = Minute(every=60, clock=Clock())
    for _ in range(5):
        minute.ended("probe", "done", _summary(30))
    assert minute.so_far().kinds["probe"].wall_ms == 150


async def test_a_quiet_minute_says_nothing_and_a_running_job_is_carried_into_the_next() -> None:
    clock = Clock()
    minute = Minute(every=60, clock=clock)
    minute.began("scan")
    minute.idled(FAILED, 3.0)
    with capture_logs() as logs:
        await minute.say(2, Queue())
    assert logs == []
    minute.ended("scan", "done", _summary(10))
    with capture_logs() as logs:
        await minute.say(2, Queue())
    (line,) = logs
    assert line["kinds"]["scan"]["peak_running"] == 1 and line["idle_s"] == {}


async def test_a_kind_s_times_are_bounded_and_the_latest_replace_the_oldest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rollup, "KEPT_TIMES", 2)
    minute = Minute(every=60, clock=Clock())
    for wall in (1, 2, 3, 4):
        minute.ended("probe", "done", _summary(wall))
    with capture_logs() as logs:
        await minute.say(1, Queue())
    assert logs[0]["kinds"]["probe"]["max_ms"] == 4
    assert minute._kinds == {}


def test_a_run_s_tally_counts_files_opened_once_twice_and_more_and_names_the_most() -> None:
    opens = RunOpens()
    opens.add("run", "A", "faces", 1, "/lib/a.jpg")
    opens.add("run", "A", "semantic", 1, "/lib/a.jpg")
    opens.add("run", "A", "fingerprint_file", 2, "/lib/a.jpg")
    opens.add("run", "B", "faces", 1, "/lib/b.jpg")
    opens.add("run", "B", "semantic", 1, "/lib/b.jpg")
    opens.add("run", "C", "faces", 1, "/lib/c.jpg")
    opens.add("run", "D", "faces", 0, "/lib/d.jpg")
    opens.add("run", None, "faces", 3, None)
    said = opens.said("run")["opened"]
    assert (said["once"], said["twice"], said["three_or_more"], said["untallied"]) == (1, 1, 1, 0)
    assert said["by_kind"] == {"faces": 3, "fingerprint_file": 2, "semantic": 2}
    assert said["most"] == [
        {"asset_id": "A", "opens": 4, "path": "/lib/a.jpg"},
        {"asset_id": "B", "opens": 2, "path": "/lib/b.jpg"},
    ]
    assert opens.said("run") == {}


def test_a_run_s_tally_is_bounded() -> None:
    opens = RunOpens(most=1)
    opens.add("run", "A", "faces", 1, None)
    opens.add("run", "B", "faces", 1, None)
    opens.add("run", "A", "faces", 1, None)
    said = opens.said("run")["opened"]
    assert (said["once"], said["twice"], said["untallied"]) == (0, 1, 1)


def test_the_tally_s_paths_follow_the_log_s_personal_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opens = RunOpens()
    opens.add("run", "A", "faces", 2, "C:/Users/someone/Pictures/a.jpg")
    said = opens.said("run")
    monkeypatch.setattr(log_module, "_redact_personal", True)
    hidden = log_module.redact(said)["opened"]["most"][0]
    assert "someone" not in str(hidden["path"]) and hidden["asset_id"] == "A"
    monkeypatch.setattr(log_module, "_redact_personal", False)
    shown = log_module.redact(said)["opened"]["most"][0]
    assert shown["path"] == "C:/Users/someone/Pictures/a.jpg"


def test_a_settled_job_s_word_and_where_it_raised() -> None:
    assert rollup.settled_as("done", paused=True, state=None) == "paused"
    assert rollup.settled_as("done", paused=False, state=JobState.FAILED) == "failed"
    assert rollup.settled_as("done", paused=False, state=JobState.QUEUED) == "retrying"
    assert rollup.settled_as("held", paused=False, state=None) == "held"
    assert rollup.where_raised(ValueError("no traceback")) is None
    try:
        raise ValueError("here")
    except ValueError as error:
        where = rollup.where_raised(error)
    assert where is not None and "test_jobs_rollup" in where


async def test_many_idle_workers_over_a_minute_boundary_say_one_line() -> None:
    import asyncio

    class Slow(Queue):
        async def counts_by_type(self) -> dict[str, dict[str, int]]:
            await asyncio.sleep(0)
            return await super().counts_by_type()

    clock = Clock()
    minute = Minute(every=60, clock=clock)
    queue = Slow({"probe": {"queued": 5}})
    await asyncio.gather(*(minute.say_if_due(23, queue) for _ in range(23)))
    assert queue.reads == 1
    clock.now = 61
    with capture_logs() as logs:
        await asyncio.gather(*(minute.say_if_due(23, queue) for _ in range(23)))
    (line,) = logs
    assert line["seconds"] == 61.0 and line["waiting"]["probe"]["queued"] == 5
