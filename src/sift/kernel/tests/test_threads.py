# SPDX-License-Identifier: AGPL-3.0-or-later
"""The threads kept for work somebody is waiting on: background work cannot take them. The test
that matters fills the ordinary pool and shows a serving read going through anyway."""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from collections.abc import AsyncIterator, Callable, Coroutine, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel import foreground, threads
from sift.kernel.jobs import JobContext, JobQueue, JobState, WorkerPool, register_handler
from sift.kernel.tests.jobs_helpers import wait_for_state
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS, until


@pytest.fixture(autouse=True)
def no_pool_left_open() -> Iterator[None]:
    """No test leaves a pool open for the next."""
    threads.close_serving_pool()
    threads.close_shared_pool()
    yield
    threads.close_serving_pool()
    threads.close_shared_pool()


# --- the pool everything else shares


def test_the_shared_pool_is_bigger_than_the_workers_that_fill_it() -> None:
    """The shared pool is bigger than the workers, or everything else queues behind jobs."""
    assert threads.shared_threads(8) > 8
    assert threads.shared_threads(64) > 64


def test_a_small_worker_count_still_gets_a_floor() -> None:
    """A one-worker machine still gets more than one thread to step off the loop with."""
    assert threads.shared_threads(1) == threads.MIN_SHARED_THREADS


async def test_sizing_the_shared_pool_takes_effect_and_says_when_it_changed() -> None:
    assert threads.size_shared_pool(8) is True
    assert threads._shared_size == threads.shared_threads(8)

    # The same number again: no new pool, since replacing one costs every thread.
    assert threads.size_shared_pool(8) is False

    assert threads.size_shared_pool(40) is True
    assert threads._shared_size == threads.shared_threads(40)


async def test_work_already_handed_to_the_old_pool_still_finishes() -> None:
    """Work queued in the replaced pool still finishes: a resize must not error real requests."""
    threads.size_shared_pool(4)
    running = threads._shared
    assert running is not None
    in_flight = running.submit(lambda: "finished anyway")

    threads.size_shared_pool(40)

    assert in_flight.result(timeout=EVENTUALLY_SECONDS) == "finished anyway"


async def test_the_loop_uses_the_pool_that_was_sized() -> None:
    """`asyncio.to_thread` lands in the sized pool."""
    threads.size_shared_pool(8)

    assert (await asyncio.to_thread(threading.current_thread)).name.startswith("sift-shared")


def test_a_small_machine_still_gets_enough_to_serve_with() -> None:
    """Below the floor the serving count stops falling, or a third request waits on two."""
    assert threads.serving_threads(1) == threads.MIN_SERVING_THREADS
    assert threads.serving_threads(2) == threads.MIN_SERVING_THREADS


def test_a_bigger_machine_gets_more_up_to_a_ceiling() -> None:
    assert threads.serving_threads(16) == 16
    assert threads.serving_threads(128) == threads.MAX_SERVING_THREADS


def test_the_size_does_not_come_from_the_job_workers() -> None:
    """The serving size takes cores and nothing else: grown with the worker setting, the sweep it
    is kept from would take it."""
    assert threads.serving_threads.__code__.co_varnames[:1] == ("cores",)


async def test_work_runs_and_answers_when_no_pool_is_open() -> None:
    """With no pool open (a test, a script) work runs on the ordinary pool."""
    assert await threads.on_serving_thread(len, "abcd") == 4


async def test_work_runs_and_answers_with_the_pool_open() -> None:
    threads.open_serving_pool()

    assert await threads.on_serving_thread(len, "abcde") == 5


async def test_keyword_arguments_reach_the_work() -> None:
    """Both paths through `on_serving_thread` pass keyword arguments."""
    threads.open_serving_pool()

    def add(first: int, *, second: int) -> int:
        return first + second

    assert await threads.on_serving_thread(add, 2, second=3) == 5


async def test_the_work_really_leaves_the_event_loop() -> None:
    """The work runs on a thread, not inline on the loop."""
    threads.open_serving_pool()
    here = threading.get_ident()

    assert await threads.on_serving_thread(threading.get_ident) != here


def test_opening_twice_does_not_strand_a_pool() -> None:
    """Opening twice does not strand the first pool's threads."""
    threads.open_serving_pool()
    first = threads._serving
    threads.open_serving_pool()

    assert threads._serving is first


def test_closing_when_nothing_is_open_is_not_an_error() -> None:
    threads.close_serving_pool()
    threads.close_serving_pool()


async def test_a_serving_read_goes_through_while_the_ordinary_pool_is_full() -> None:
    """With the ordinary pool's one thread taken, a serving read goes through and the same read on
    the ordinary pool does not, so the pool really was full."""
    loop = asyncio.get_running_loop()
    occupied = asyncio.Event()
    release = threading.Event()

    # Left for the loop's own teardown, which may still hand work to its default pool.
    only_one = ThreadPoolExecutor(max_workers=1)
    loop.set_default_executor(only_one)

    def hold() -> None:
        # Signalled through the loop, which is where the flag is read.
        loop.call_soon_threadsafe(occupied.set)
        release.wait(timeout=HELD_SECONDS)

    holding = loop.run_in_executor(only_one, hold)
    await occupied.wait()

    threads.open_serving_pool()
    try:
        assert (
            await asyncio.wait_for(
                threads.on_serving_thread(len, "abc"), timeout=EVENTUALLY_SECONDS
            )
            == 3
        )

        # The control: the ordinary pool is really full.
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.to_thread(len, "abc"), timeout=0.2)
    finally:
        release.set()
        await holding


# --- turns at computing ------------------------------------------------------------------------


@pytest.fixture
def one_turn() -> Iterator[None]:
    threads.set_turns(1)
    yield
    threads.set_turns(None)


class Held:
    """A long piece of work on a thread, let go by hand."""

    def __init__(self) -> None:
        self.began = threading.Event()
        self.let_go = threading.Event()

    def __call__(self) -> str:
        self.began.set()
        self.let_go.wait(HELD_SECONDS)
        return "done"


@contextlib.asynccontextmanager
async def _held() -> AsyncIterator[Held]:
    """One turn held by a background piece until the end."""
    piece = Held()
    holding = asyncio.create_task(threads.in_turn(piece))
    await until(piece.began.is_set, "the piece holding a turn began")
    try:
        yield piece
    finally:
        piece.let_go.set()
        await asyncio.gather(holding, return_exceptions=True)


async def _soon[T](work: asyncio.Task[T] | Coroutine[Any, Any, T]) -> T:
    return await asyncio.wait_for(work, EVENTUALLY_SECONDS)


async def _waits(work: asyncio.Task[Any]) -> None:
    """Every step it could take without a turn is taken, and it is still waiting."""
    for _ in range(5):
        await asyncio.sleep(0)
    line = threads._LINES[asyncio.get_running_loop()]
    assert not work.done() and line.waiting


async def test_background_pieces_compute_one_at_a_time_in_the_order_they_came(
    one_turn: None,
) -> None:
    at_once = most = 0
    order: list[int] = []

    def piece(which: int) -> None:
        nonlocal at_once, most
        at_once += 1
        most = max(most, at_once)
        order.append(which)
        time.sleep(0.005)
        at_once -= 1

    await asyncio.gather(*(threads.in_turn(piece, one) for one in range(8)))
    assert most == 1 and order == list(range(8))


async def test_without_a_limit_pieces_compute_together() -> None:
    async with _held(), _held():
        assert await _soon(threads.in_turn(len, "abc")) == 3


async def test_a_request_passes_a_held_turn(one_turn: None) -> None:
    async with _held():
        with foreground.for_a_person():
            assert await _soon(threads.in_turn(len, "abc")) == 3


async def test_playback_passes_a_held_turn(one_turn: None) -> None:
    """A stream is read on the threads kept for requests, outlasting the request that began it."""
    threads.open_serving_pool()
    async with _held():
        assert await _soon(threads.on_serving_thread(len, "abc")) == 3


async def test_a_pressed_job_passes_a_held_turn(one_turn: None) -> None:
    async with _held():
        with threads.for_a_press(True):
            assert await _soon(threads.in_turn(len, "abc")) == 3
        with threads.for_a_press(False):
            behind = asyncio.create_task(threads.in_turn(len, "abc"))
        await _waits(behind)
    assert await _soon(behind) == 3


async def test_a_wait_on_storage_passes_a_held_turn(one_turn: None, tmp_path: Path) -> None:
    async with _held():
        assert await _soon(asyncio.to_thread(tmp_path.exists))


async def test_leaving_eco_lets_a_waiting_piece_in_and_entering_it_holds_the_next(
    one_turn: None,
) -> None:
    async with _held():
        behind = asyncio.create_task(threads.in_turn(len, "abc"))
        await _waits(behind)
        assert threads.set_turns(None)
        assert await _soon(behind) == 3

        assert threads.set_turns(1)
        behind = asyncio.create_task(threads.in_turn(len, "abc"))
        await _waits(behind)
    assert await _soon(behind) == 3


async def test_a_piece_cancelled_while_it_waits_leaves_the_line(one_turn: None) -> None:
    async with _held():
        gone = asyncio.create_task(threads.in_turn(len, "a"))
        behind = asyncio.create_task(threads.in_turn(len, "abc"))
        await _waits(behind)
        gone.cancel()
        with pytest.raises(asyncio.CancelledError):
            await _soon(gone)
    assert await _soon(behind) == 3


async def test_a_piece_cancelled_while_it_computes_keeps_its_turn_until_it_ends(
    one_turn: None,
) -> None:
    piece = Held()
    computing = asyncio.create_task(threads.in_turn(piece))
    await until(piece.began.is_set, "the piece began")
    computing.cancel()
    with pytest.raises(asyncio.CancelledError):
        await _soon(computing)
    behind = asyncio.create_task(threads.in_turn(len, "abc"))
    await _waits(behind)
    piece.let_go.set()
    assert await _soon(behind) == 3


async def test_a_piece_cancelled_as_its_turn_comes_hands_the_turn_on(one_turn: None) -> None:
    async with _held():
        waiting = asyncio.create_task(threads.in_turn(str))
        await _waits(waiting)
        line = threads._LINES[asyncio.get_running_loop()]
        threads._turns = None
        line.let_in()
        waiting.cancel()
        await asyncio.wait({waiting})
        assert waiting.cancelled() and line.held == 1, "the piece that computes, and no other"


class _Late(ThreadPoolExecutor):
    """A pool whose thread has the work and has not begun it."""

    def __init__(self) -> None:
        super().__init__(1)
        self.has_it, self.let_go = threading.Event(), threading.Event()

    def submit[**P, T](self, fn: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs) -> Future[T]:
        def late() -> T:
            self.has_it.set()
            self.let_go.wait(HELD_SECONDS)
            return fn(*args, **kwargs)

        return super().submit(late)


async def test_a_piece_cancelled_before_its_thread_begins_never_computes(one_turn: None) -> None:
    pool, ran = _Late(), threading.Event()
    asyncio.get_running_loop().set_default_executor(pool)
    piece = asyncio.create_task(threads.in_turn(ran.set))
    await until(pool.has_it.is_set, "a thread has the piece")
    piece.cancel()
    await asyncio.wait({piece})
    pool.let_go.set()
    pool.shutdown(wait=True)

    assert piece.cancelled() and not ran.is_set()
    assert threads._LINES[asyncio.get_running_loop()].held == 0, "its turn went back, once"


async def test_a_turn_held_long_is_logged_by_the_name_of_its_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said: list[tuple[str, Any]] = []
    monkeypatch.setattr(threads, "LONG_TURN_SECONDS", -1.0)
    monkeypatch.setattr(
        threads, "log", SimpleNamespace(info=lambda event, **about: said.append((event, about)))
    )

    def reads() -> None:
        return None

    await threads.in_turn(reads)
    [(event, about)] = said
    assert event == "threads.long_turn" and about["work"].endswith("reads")


async def test_a_piece_that_fails_gives_its_turn_back(one_turn: None) -> None:
    with pytest.raises(ZeroDivisionError):
        await threads.in_turn(divmod, 1, 0)
    assert await _soon(threads.in_turn(len, "abc")) == 3


@pytest.mark.integration
@pytest.mark.usefixtures("clean_handlers")
async def test_while_a_long_piece_holds_the_turn_the_workers_go_on(
    one_turn: None, job_queue: JobQueue
) -> None:
    """A job somebody pressed for or is watching computes at once, other jobs are claimed, one that
    waits is cancelled, and the pool stops."""

    async def computes(context: JobContext) -> None:
        await threads.in_turn(len, "abc")

    register_handler("plain_kind", computes, name="Test job")
    register_handler("watched_kind", computes, name="Test job", watched=True)
    pool = WorkerPool(job_queue, concurrency=3, poll_interval=0.01, shutdown_grace=0.1)
    async with _held():
        await pool.start()
        try:
            behind = await job_queue.enqueue("plain_kind", {})
            await wait_for_state(job_queue, behind, JobState.RUNNING)
            pressed = await job_queue.enqueue("plain_kind", {"n": 2}, requested_by="somebody")
            await wait_for_state(job_queue, pressed, JobState.DONE)
            watched = await job_queue.enqueue("watched_kind", {})
            await wait_for_state(job_queue, watched, JobState.DONE)

            found = await job_queue.get(behind)
            assert found is not None and found.state is JobState.RUNNING
            await job_queue.cancel(behind)
            await wait_for_state(job_queue, behind, JobState.CANCELED)
            await job_queue.enqueue("plain_kind", {"n": 3})
        finally:
            await _soon(pool.stop())


def test_the_limit_set_again_as_it_was_changes_nothing(one_turn: None) -> None:
    assert threads.set_turns(1) is False
    assert threads.set_turns(2) is True
