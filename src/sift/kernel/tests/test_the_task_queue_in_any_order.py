# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable, Coroutine, Iterable, Iterator
from dataclasses import dataclass
from random import Random
from typing import Any, ClassVar

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import Job, JobQueue, WaitsFor, register_handler
from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.recovery import recover
from sift.kernel.jobs.registry import watched_job_types
from sift.testing.fixtures import FakeClock

PLAIN, OTHER, WATCHED = "queue_plain", "queue_other", "queue_watched"
KINDS = (PLAIN, OTHER, WATCHED)
LIVE = {"queued", "running", "blocked", "paused"}
STALE = 60
A_DAY = 86_400

ENDINGS = (
    "finish",
    "fail",
    "fail_for_good",
    "miss_something",
    "put_off",
    "put_back",
    "hear",
    "die",
)
PRESSES = ("pause", "resume", "cancel", "retry")
PRESSES_ON_ALL = (
    "cancel_all",
    "retry_failed",
    "retry_canceled",
    "clear_failed",
    "clear_canceled",
    "what_was_missing_comes",
    "speed_test_begins",
    "speed_test_ends",
)
STARTS_AGAIN = ("closed", "closing", "killed")

EMPTYING = (
    "DELETE FROM jobs",
    "DELETE FROM job_tallies",
    "DELETE FROM job_family_tallies",
    "DELETE FROM job_holds",
)

COUNTS = (
    (
        "SELECT type, state, n FROM job_tallies WHERE n <> 0",
        "SELECT type, state, COUNT(*) FROM jobs GROUP BY type, state",
    ),
    (
        "SELECT root_id, type, state, SUM(n) FROM job_family_tallies GROUP BY root_id, type, state",
        "SELECT root_id, type, state, COUNT(*) FROM jobs GROUP BY root_id, type, state",
    ),
)


@dataclass(slots=True)
class Task:
    kind: str
    parent: str | None
    most: int
    not_before: int | None = None
    state: str = "queued"
    tries: int = 0
    stop: str | None = None
    worker: str | None = None
    beat: int = 0
    kept_paused: bool = False

    @property
    def asked_to_pause(self) -> bool:
        return self.stop in ("pause", "benchmark")

    def leaves_its_worker(self, state: str, *, charged: bool = False) -> None:
        self.state, self.worker = state, None
        self.stop = "benchmark" if state == "paused" and self.stop == "benchmark" else None
        if not charged:
            self.tries = max(self.tries - 1, 0)

    def back_in_line(self, *, charged: bool = False) -> None:
        self.leaves_its_worker("paused" if self.asked_to_pause else "queued", charged=charged)


class TheQueue:
    database: ClassVar[Database]
    do: ClassVar[Callable[[Coroutine[Any, Any, Any]], Any]]
    played: ClassVar[Counter[str]]

    def __init__(self) -> None:
        self.clock = FakeClock()
        self.tasks: dict[str, Task] = {}
        self.in_hand: dict[str, str] = {}
        self.workers = 0
        self.pause = Pause()
        self.told: list[str] = []
        self.due_to_be_told: list[str] = []
        self.ran(self._empty())
        self.queue = self._a_queue()
        for kind in (PLAIN, PLAIN, OTHER, WATCHED):
            self._queue_one(kind, most=2)

    def ran(self, work: Coroutine[Any, Any, Any]) -> Any:
        return type(self).do(work)

    def read(self, sql: str) -> set[tuple[Any, ...]]:
        return {tuple(row) for row in self.ran(self.database.fetch_all(sql))}

    async def _empty(self) -> None:
        async with self.database.write() as connection:
            for emptying in EMPTYING:
                await connection.execute(emptying)

    def _a_queue(self) -> JobQueue:
        queue = JobQueue(self.database, clock=self.clock.now)

        async def heard(job_id: str) -> None:
            self.told.append(job_id)

        for kind in KINDS:
            queue.listen_for_settled(kind, heard)
        return queue

    @property
    def now(self) -> int:
        return int(self.clock.now())

    def those(self, *states: str) -> list[str]:
        return [one for one, task in self.tasks.items() if task.state in states]

    def ended(self, job_id: str, state: str) -> None:
        self.tasks[job_id].leaves_its_worker(state, charged=True)
        self.tasks[job_id].kept_paused = False
        self.due_to_be_told.append(job_id)

    def _queue_one(
        self, kind: str, *, most: int, not_before: int | None = None, parent: str | None = None
    ) -> None:
        job_id = self.ran(
            self.queue.enqueue(
                kind,
                {"n": len(self.tasks)},
                max_attempts=most,
                parent_id=parent,
                run_after=not_before,
            )
        )
        self.tasks[job_id] = Task(kind, parent, most, not_before)

    def queue_one(self, *, kind: str, most: int, later: bool, under: int | None) -> None:
        running = self.those("running")
        parent = running[under % len(running)] if running and under is not None else None
        self._queue_one(kind, most=most, not_before=self.now + 30 if later else None, parent=parent)
        self.played["a child" if parent else "a task"] += 1
        self.look()

    def start_one(self) -> str | None:
        self.workers += 1
        worker = f"worker-{self.workers}"
        waiting = [
            one
            for one in self.those("queued")
            if (self.tasks[one].not_before or 0) <= self.now
            and not self.pause.holds(self.tasks[one].kind)
        ]
        job: Job | None = self.ran(
            self.queue.claim(
                worker,
                limits=dict.fromkeys(self.pause.types, 0),
                pause=self.pause,
                only=watched_job_types() if self.pause.everything else None,
            )
        )
        if job is None:
            assert not waiting, f"{waiting} could run and no worker got it"
            return None
        assert job.id in waiting, f"{self.tasks[job.id]} was handed out"
        task = self.tasks[job.id]
        assert not task.kept_paused, f"{task} was paused by a person and runs"
        task.state, task.worker, task.beat, task.stop = "running", worker, self.now, None
        task.tries += 1
        self.in_hand[job.id] = worker
        return job.id

    def workers_start(self, *, several: int) -> None:
        for _ in range(several):
            if self.start_one() is None:
                break
        self.look()

    def a_worker_is_through(self, *, pick: int, how: str) -> None:
        if not self.in_hand and self.start_one() is None:
            return
        job_id = list(self.in_hand)[pick % len(self.in_hand)]
        worker, task = self.in_hand[job_id], self.tasks.get(job_id)
        mine = task if task is not None and task.worker == worker else None
        self.played[how if mine else f"{how} too late"] += 1
        if getattr(self, f"_{how}")(job_id, worker, mine) is not False:
            del self.in_hand[job_id]
        self.look()

    def _finish(self, job_id: str, worker: str, mine: Task | None) -> None:
        assert self.ran(self.queue.complete(job_id, worker)) is (mine is not None)
        if mine:
            self.ended(job_id, "done")

    def _fail(self, job_id: str, worker: str, mine: Task | None) -> None:
        state = self.ran(self.queue.fail(job_id, worker, "No", retry_in=45))
        assert (state is not None) is (mine is not None)
        if mine is None:
            return
        if mine.asked_to_pause:
            mine.back_in_line()
        elif mine.tries >= mine.most:
            self.ended(job_id, "failed")
        else:
            mine.not_before = self.now + 45
            mine.back_in_line(charged=True)
        assert str(state) == mine.state

    def _fail_for_good(self, job_id: str, worker: str, mine: Task | None) -> None:
        state = self.ran(self.queue.fail(job_id, worker, "Never", permanent=True))
        assert (state is not None) is (mine is not None)
        if mine:
            self.ended(job_id, "failed")

    def _miss_something(self, job_id: str, worker: str, mine: Task | None) -> None:
        landed = self.ran(
            self.queue.block(job_id, worker, "Waiting for a model", WaitsFor.FACE_MODELS)
        )
        assert landed is (mine is not None)
        if mine:
            self.played["paused and missing something"] += mine.stop == "pause"
            mine.leaves_its_worker("paused" if mine.stop == "pause" else "blocked")

    def _put_off(self, job_id: str, worker: str, mine: Task | None) -> None:
        landed = self.ran(self.queue.hold(job_id, worker, "Busy", retry_in=20))
        assert landed is (mine is not None)
        if mine:
            mine.not_before = self.now + 20
            mine.back_in_line()

    def _put_back(self, job_id: str, worker: str, mine: Task | None) -> None:
        assert self.ran(self.queue.put_back(job_id, worker)) is (mine is not None)
        if mine:
            mine.back_in_line()

    def _hear(self, job_id: str, worker: str, mine: Task | None) -> bool:
        beat = self.ran(self.queue.beat(job_id, worker))
        assert (beat is not None) is (mine is not None)
        if beat is None or mine is None:
            return True
        mine.beat = self.now
        if beat.stop is None:
            return False
        self.played[f"stopped for {mine.stop}"] += 1
        assert self.ran(self.queue.pause_running(job_id, worker, "Paused"))
        mine.back_in_line() if mine.stop in ("resume", "held") else mine.leaves_its_worker("paused")
        return True

    def _die(self, job_id: str, worker: str, mine: Task | None) -> None:
        return None

    def press(self, *, pick: int, what: str) -> None:
        if not self.tasks:
            return
        job_id = list(self.tasks)[pick % len(self.tasks)]
        self.played[f"{what} on {self.tasks[job_id].state}"] += 1
        getattr(self, f"_{what}")(job_id, self.tasks[job_id])
        self.look()

    def _pause(self, job_id: str, task: Task) -> None:
        said = self.ran(self.queue.pause(job_id))
        assert said is (task.state in ("queued", "running") or task.stop == "benchmark")
        if said:
            self.played["paused while the speed test holds it"] += task.stop == "benchmark"
            task.kept_paused = True
            task.stop = "pause" if task.state == "running" else None
            task.state = "running" if task.state == "running" else "paused"

    def _resume(self, job_id: str, task: Task) -> None:
        said = self.ran(self.queue.resume(job_id))
        assert said is (task.state == "paused" or (task.worker is not None and task.asked_to_pause))
        if said:
            task.kept_paused = False
            if task.state == "paused":
                task.state, task.stop, task.not_before = "queued", None, None
            else:
                task.stop = "resume"

    def _cancel(self, job_id: str, task: Task) -> None:
        tree = {job_id}
        while more := {
            one for one, each in self.tasks.items() if each.parent in tree and one not in tree
        }:
            tree |= more
        going = tree & set(self.those(*LIVE))
        assert set(self.ran(self.queue.cancel(job_id))) == going
        for one in going:
            self.ended(one, "canceled")
        if going and task.state == "done":
            task.state = "canceled"

    def _retry(self, job_id: str, task: Task) -> None:
        said = self.ran(self.queue.retry(job_id))
        assert said is (task.state in ("failed", "canceled"))
        if said:
            task.state, task.tries = "queued", 0

    def press_on_all(self, *, what: str) -> None:
        self.played[what] += 1
        getattr(self, f"_{what}")()
        self.look()

    def _cancel_all(self) -> None:
        going = self.those(*LIVE)
        assert self.ran(self.queue.cancel_everything()).rows == len(going)
        for one in going:
            self.ended(one, "canceled")
        for one in going:
            while (parent := self.tasks[one].parent) is not None:
                one = parent
            if self.tasks[one].state == "done":
                self.tasks[one].state = "canceled"

    def _retry_all(self, state: str, work: Coroutine[Any, Any, Any]) -> None:
        found = self.those(state)
        assert self.ran(work).rows == len(found)
        for one in found:
            self.tasks[one].state, self.tasks[one].tries = "queued", 0

    def _retry_failed(self) -> None:
        self._retry_all("failed", self.queue.retry_failed())

    def _retry_canceled(self) -> None:
        self._retry_all("canceled", self.queue.retry_canceled())

    def _leaves(self, state: str) -> list[str]:
        parents = {task.parent for task in self.tasks.values()}
        return [one for one in self.those(state) if one not in parents]

    def _clear_failed(self) -> None:
        self.ran(self.queue.clear_failed())
        for one in self._leaves("failed"):
            del self.tasks[one]

    def _clear_canceled(self) -> None:
        self.ran(self.queue.clear_canceled())
        while gone := self._leaves("canceled"):
            for one in gone:
                del self.tasks[one]

    def _what_was_missing_comes(self) -> None:
        found = self.those("blocked")
        assert sorted(self.ran(self.queue.unblock())) == sorted(found)
        for one in found:
            self.tasks[one].state = "queued"

    def _speed_test_begins(self) -> None:
        for one in self.those("queued"):
            if (self.tasks[one].not_before or 0) <= self.now:
                self.tasks[one].state, self.tasks[one].stop = "paused", "benchmark"
        self.ran(self.queue.pause_waiting_for_benchmark())
        for one in self.those("running"):
            asked = self.ran(self.queue.pause(one, for_benchmark=True))
            assert asked is (self.tasks[one].stop != "pause")
            self.tasks[one].stop = "benchmark" if asked else "pause"

    def _speed_test_ends(self) -> None:
        self.ran(self.queue.resume_after_benchmark())
        for task in self.tasks.values():
            if task.stop != "benchmark":
                continue
            if task.state == "paused":
                task.state, task.stop, task.not_before = "queued", None, None
            else:
                task.stop = "resume"

    def pause_or_run_kinds(self, *, everything: bool, kind: str | None) -> None:
        self.pause = Pause(everything=everything, types=frozenset({kind} if kind else ()))
        self.ran(self.queue.follow_the_pause(self.pause))
        for one in self.those("running"):
            task = self.tasks[one]
            held = self.pause.holds(task.kind)
            if held and task.stop in (None, "resume"):
                task.stop = "held"
            elif not held and task.stop == "held":
                task.stop = "resume"
        self.look()

    def time_goes_by(self, *, seconds: int) -> None:
        self.clock.advance(seconds)
        silent = [one for one in self.those("running") if self.tasks[one].beat < self.now - STALE]
        self.ran(self.queue.reclaim(stale_after=STALE, error="It stopped answering"))
        self.played["taken from a silent worker"] += len(silent)
        self.taken_back(silent, charged=True)
        self.look()

    def taken_back(self, job_ids: list[str], *, charged: bool) -> None:
        for one in job_ids:
            task = self.tasks[one]
            if charged and task.tries >= task.most and not task.asked_to_pause:
                self.ended(one, "failed")
            else:
                task.back_in_line(charged=charged)

    def sift_starts_again(self, *, how: str) -> None:
        if not self.in_hand:
            return
        self.played[how] += 1
        running = self.those("running")
        if how == "closed":
            self.ran(self.queue.release_running())
        elif how == "closing":
            self.ran(self.queue.mark_stopping())
        self.in_hand.clear()
        self.queue = self._a_queue()
        self.ran(recover(self.queue))
        self.ran(self.queue.tell_settled_at_start())
        self.taken_back(running, charged=how == "killed")
        for one in self.those("paused"):
            if self.tasks[one].stop == "benchmark":
                task = self.tasks[one]
                task.state, task.stop, task.not_before = "queued", None, None
        self.look()

    def look(self) -> None:
        rows = self.ran(
            self.database.fetch_all(
                "SELECT id, state, attempts, stop_wanted, claimed_by, heartbeat_at, waits_for FROM jobs"
            )
        )
        stands = {
            row["id"]: (row["state"], row["attempts"], row["stop_wanted"], row["claimed_by"])
            for row in rows
        }
        assert stands == {
            one: (task.state, task.tries, task.stop, task.worker)
            for one, task in self.tasks.items()
        }
        assert all((row["heartbeat_at"] is None) is (row["claimed_by"] is None) for row in rows)
        assert all((row["waits_for"] is None) is (row["state"] != "blocked") for row in rows)
        assert sorted(self.told) == sorted(self.due_to_be_told), "each ending is told once"

    def everything_can_end(self) -> None:
        for kept, counted in COUNTS:
            assert self.read(kept) == self.read(counted), kept
        self.ran(self.queue.follow_the_pause(Pause()))
        self.ran(self.queue.unblock())
        for one, task in self.tasks.items():
            if task.state == "paused" or task.asked_to_pause:
                self.ran(self.queue.resume(one))
        self.clock.advance(A_DAY)
        self.ran(self.queue.reclaim(stale_after=STALE, error="It stopped answering"))
        while (job := self.ran(self.queue.claim("the-last"))) is not None:
            assert self.ran(self.queue.complete(job.id, "the-last"))
        left = self.ran(self.queue.counts())
        assert not LIVE & {state for state, n in left.items() if n}, f"{left} can never end"


@pytest.fixture
def a_queue_to_play(tmp_path: Any) -> Iterator[None]:
    with asyncio.Runner() as runner:
        database = Database(tmp_path / "queue.sqlite3")
        runner.run(database.connect())
        runner.run(database.initialize_schema())
        TheQueue.database = database
        TheQueue.do = staticmethod(runner.run)
        TheQueue.played = Counter()
        try:
            yield
        finally:
            runner.run(database.close())


def the_kinds() -> None:
    async def handler(_: Any) -> None:
        return None

    for kind in KINDS:
        register_handler(kind, handler, name="Test task", watched=kind == WATCHED)


type Step = tuple[str, dict[str, Any]]

STEPS: dict[str, tuple[int, Callable[[Random], dict[str, Any]]]] = {
    "queue_one": (
        3,
        lambda by: {
            "kind": by.choice(KINDS),
            "most": by.randint(1, 3),
            "later": by.random() < 0.3,
            "under": by.choice((None, by.randrange(12))),
        },
    ),
    "workers_start": (4, lambda by: {"several": by.randint(1, 3)}),
    "a_worker_is_through": (8, lambda by: {"pick": by.randrange(12), "how": by.choice(ENDINGS)}),
    "press": (8, lambda by: {"pick": by.randrange(12), "what": by.choice(PRESSES)}),
    "press_on_all": (4, lambda by: {"what": by.choice(PRESSES_ON_ALL)}),
    "pause_or_run_kinds": (
        2,
        lambda by: {"everything": by.random() < 0.2, "kind": by.choice((None, None, *KINDS))},
    ),
    "time_goes_by": (2, lambda by: {"seconds": by.choice((25, 50, 90))}),
    "sift_starts_again": (1, lambda by: {"how": by.choice(STARTS_AGAIN)}),
}


def a_game(number: int, steps: int = 40) -> list[Step]:
    by = Random(number)
    named = by.choices(list(STEPS), [often for often, _ in STEPS.values()], k=steps)
    return [(one, STEPS[one][1](by)) for one in named]


def what_goes_wrong(steps: list[Step]) -> AssertionError | None:
    queue = TheQueue()
    try:
        for name, given in steps:
            getattr(queue, name)(**given)
        queue.everything_can_end()
    except AssertionError as wrong:
        return wrong
    return None


def play(games: Iterable[int]) -> None:
    for number in games:
        steps = a_game(number)
        wrong = what_goes_wrong(steps)
        if wrong is None:
            continue
        for at in reversed(range(len(steps))):
            shorter = steps[:at] + steps[at + 1 :]
            if (still := what_goes_wrong(shorter)) is not None:
                steps, wrong = shorter, still
        told = "\n".join(f"  {name} {given}" for name, given in steps)
        pytest.fail(f"game {number}, as short as it gets:\n{told}\n{wrong}")


@pytest.mark.usefixtures("a_queue_to_play")
def test_no_order_of_presses_endings_and_restarts_loses_a_task() -> None:
    the_kinds()
    play(range(100))

    must = {
        "a task",
        "a child",
        *ENDINGS,
        *(f"{how} too late" for how in ENDINGS),
        *PRESSES_ON_ALL,
        *STARTS_AGAIN,
        *(f"{what} on {state}" for what in ("pause", "resume", "cancel") for state in LIVE),
        *(f"stopped for {why}" for why in ("pause", "benchmark", "held")),
        "retry on failed",
        "retry on canceled",
        "paused and missing something",
        "paused while the speed test holds it",
        "taken from a silent worker",
    }
    assert sorted(one for one in must if not TheQueue.played[one]) == [], "never played"
