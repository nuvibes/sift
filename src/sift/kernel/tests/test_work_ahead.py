# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is still to come, per kind of job, and the two rules that make it safe to draw a bar from.

A progress bar needs a denominator. The work already in the queue is not one: it GROWS while a
pass runs (a scan hands out a read per file as it walks, a catch-up queues a page at a time), so a
total read from it would climb under the reader and no estimate of time left would be worth
anything for exactly as long as somebody was watching it.
"""

from __future__ import annotations

import asyncio

import pytest

from sift.kernel.content import Owed
from sift.kernel.jobs import work_ahead
from sift.kernel.jobs.queue_rows import FilesToRead
from sift.kernel.jobs.work_ahead import Counter, Standing, WorkAhead
from sift.testing.eventually import EVENTUALLY_SECONDS


async def test_it_reports_what_each_kind_registered() -> None:
    ahead = WorkAhead()
    ahead.register("thumbnail", _answering(12))
    ahead.register("probe", _answering(300))

    assert await ahead.waiting() == {"thumbnail": 12, "probe": 300}


async def test_a_counter_that_fails_is_left_out_rather_than_called_nought() -> None:
    """Zero is a real answer meaning "nothing left to do", and this must never be able to say it.

    A feature that is switched off, mid-migration or simply broken would otherwise report that the
    library is finished, which is the one wrong answer that looks like good news. Absent means
    "not known", and a screen draws what it does know.
    """
    ahead = WorkAhead()
    ahead.register("thumbnail", _answering(12))
    ahead.register("face_scan", _raising())

    answer = await ahead.waiting()

    assert answer == {"thumbnail": 12}
    assert "face_scan" not in answer, "a broken counter reported the work as finished"


async def test_a_negative_answer_is_floored_rather_than_trusted() -> None:
    """A count below nought is a bug in a counter, and a bar built on it would run backwards."""
    ahead = WorkAhead()
    ahead.register("preview", _answering(-5))

    assert await ahead.waiting() == {"preview": 0}


async def test_it_is_asked_again_only_after_the_answer_goes_stale() -> None:
    """The dashboard re-reads whenever the queue moves, which during an import is several times a
    second. Counting on every one of those is a whole count of the library spent watching a number
    that moves slowly."""
    asked = _counting()
    # Generous, so the two reads below are certainly inside it however slow the machine is.
    ahead = WorkAhead(fresh_for=3600.0)
    ahead.register("probe", asked.count)

    first = await ahead.waiting()
    again = await ahead.waiting()

    assert first == again == {"probe": 7}
    assert asked.times == 1, "it counted the library twice for two reads in the same instant"


async def test_a_run_that_ends_sends_the_next_read_to_count_again() -> None:
    """The one moment the cached answer is wrong however young it is.

    A run ends and the queue empties immediately, while the answer still holds the files that run
    has just finished, so Activity would draw a finished Generate as "Not started, under a minute".
    A kind whose finished tally moved since the count and which has nothing outstanding now is
    counted again; a kind still busy is not, or the cache would be gone during exactly the import it
    exists for.
    """
    asked = _counting()
    ahead = WorkAhead(fresh_for=3600.0)
    ahead.register("preview", asked.count)

    ahead.observe({"preview"}, {"preview": 3})
    await ahead.waiting()
    ahead.observe({"preview"}, {"preview": 5})
    await ahead.waiting()
    assert asked.times == 1, "a run still going was counted again on every read"

    ahead.observe(set(), {"preview": 8})
    await ahead.waiting()
    await _turns()
    assert asked.times == 2, "a run that had ended was read from the count taken before it did"

    ahead.observe(set(), {"preview": 8})
    await ahead.waiting()
    await _turns()
    assert asked.times == 2, "nothing had ended, and the library was counted again anyway"


async def test_a_press_that_changes_what_is_waiting_sends_the_next_read_to_count_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Try again puts files back among what is lacking with no job of its own: the count kept from
    before it, and one that was already running, are both wrong, and the page is told to read
    again once the count after it lands."""
    told = _told(monkeypatch)
    lacking, times = 680, 0
    gate = asyncio.Event()
    gate.set()

    async def counted() -> int:
        nonlocal times
        times += 1
        found = lacking
        await gate.wait()
        return found

    ahead = WorkAhead(fresh_for=3600.0)
    ahead.register("preview", counted)
    assert await ahead.waiting() == {"preview": 680}

    lacking = 686
    ahead.moved_by_hand()
    handed = await ahead.counted()
    assert not handed.settled, "the old count was handed out as the answer"
    await _turns()
    assert await ahead.waiting() == {"preview": 686}
    assert (times, told) == (2, ["jobs", "ended"])

    gate.clear()
    ahead.moved_by_hand()
    await ahead.waiting()
    await _turns()
    lacking = 690
    ahead.moved_by_hand()
    gate.set()
    await _turns()
    await _turns()
    assert await ahead.waiting() == {"preview": 690}, "a count from before the press was kept"


async def test_a_run_shorter_than_the_gap_between_two_reads_still_counts_again() -> None:
    """Nothing was ever seen busy: the run began and ended between one read and the next. The
    finished tally moved all the same, and that is the signal."""
    asked = _counting()
    ahead = WorkAhead(fresh_for=3600.0)
    ahead.register("preview", asked.count)

    ahead.observe(set(), {"preview": 3})
    await ahead.waiting()
    ahead.observe(set(), {"preview": 6})
    await ahead.waiting()
    await _turns()

    assert asked.times == 2


async def test_a_carrier_that_ends_counts_as_a_run_ending() -> None:
    """A per-file Generate job makes a preview, a strip and a fingerprint without being any of the
    three kinds, and its ending changes all three counts together."""
    asked = _counting()
    ahead = WorkAhead(fresh_for=3600.0)
    ahead.register("preview", asked.count)

    ahead.observe({"generate_file"}, {"generate_file": 1})
    await ahead.waiting()
    ahead.observe(set(), {"generate_file": 2})
    await ahead.waiting()
    await _turns()

    assert asked.times == 2


# --- a read never waits behind a count it does not need -----------------------------------------


async def test_an_old_answer_is_handed_out_immediately_while_one_count_runs_behind_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A whole count on a large library is over a second, so an answer that has only grown old is
    handed out as it stands rather than waited for, and the reads that follow while the count runs
    start no count of their own."""
    told = _told(monkeypatch)
    # A clock that stands still: a count then costs nothing, and a window of nought is always over.
    monkeypatch.setattr(work_ahead, "monotonic", _Clock().now)
    counter = _gated(answer=7)
    counter.gate.set()
    ahead = WorkAhead(fresh_for=0.0)
    ahead.register("thumbnail", counter.count)
    assert await ahead.waiting() == {"thumbnail": 7}

    counter.gate.clear()
    counter.answer = 5
    for _ in range(3):
        assert await asyncio.wait_for(ahead.waiting(), EVENTUALLY_SECONDS) == {"thumbnail": 7}
        await _turns()
    assert counter.times == 2, "every read of an old answer started a count of its own"

    counter.gate.set()
    await _turns()
    assert await ahead.waiting() == {"thumbnail": 5}, "the count behind the read never landed"
    assert told == ["jobs"], "the page was not told once that what it read had moved"


async def test_reads_that_arrive_while_a_count_runs_wait_for_that_one_count() -> None:
    """Each read that finds no answer starting a count of its own would run a dozen together over
    the same readers, each slowing the others, and the screen would wait most of a minute."""
    counter = _gated(answer=9)
    ahead = WorkAhead()
    ahead.register("probe", counter.count)

    reads = [asyncio.create_task(ahead.waiting()) for _ in range(5)]
    await _turns()
    counter.gate.set()

    assert await asyncio.gather(*reads) == [{"probe": 9}] * 5
    assert counter.times == 1, "every read that arrived during the count started one of its own"


async def test_a_read_after_a_run_ended_is_handed_the_last_answer_unsettled_and_never_waits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A whole count under an import is seconds. The read after a run ends is handed the answer it
    has, said unsettled, while one count runs behind it; a read with nothing new ended starts no
    other, or a screen asking once a second would make every count wrong before it landed."""
    told = _told(monkeypatch)
    counter = _gated(answer=4)
    counter.gate.set()
    ahead = WorkAhead(fresh_for=3600.0)
    ahead.register("preview", counter.count)
    ahead.observe(set(), {"preview": 1})
    await ahead.waiting()

    counter.gate.clear()
    counter.answer = 0
    ahead.observe(set(), {"preview": 2})
    first = await asyncio.wait_for(ahead.counted(), EVENTUALLY_SECONDS)
    ahead.observe(set(), {"preview": 2})
    second = await asyncio.wait_for(ahead.counted(), EVENTUALLY_SECONDS)
    assert (first.waiting, first.settled) == ({"preview": 4}, False)
    assert (second.waiting, second.settled) == ({"preview": 4}, False)
    assert told == [], "the page was told to read again before the count landed"
    # The count after the run's end is due in what the last one took, at least a second.
    assert first.recount_in is not None and first.recount_in >= 1.0

    counter.gate.set()
    await _turns()
    landed = await ahead.counted()
    assert (landed.waiting, landed.settled, landed.recount_in) == ({"preview": 0}, True, None)
    assert counter.times == 2, "a read with nothing new ended started a count of its own"
    assert told == ["jobs"], "nothing told the page the unsettled answer had been replaced"


async def test_a_run_that_ends_during_the_count_is_counted_again_before_anyone_is_told(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The count began before the run ended, so it holds the files the run has since finished. It
    lands unsettled and the count after it begins immediately; only that one settles the answer."""
    told = _told(monkeypatch)
    counter = _gated(answer=4)
    counter.gate.set()
    ahead = WorkAhead(fresh_for=3600.0)
    ahead.register("preview", counter.count)
    ahead.observe(set(), {"preview": 1})
    await ahead.waiting()

    counter.gate.clear()
    ahead.observe(set(), {"preview": 2})
    await ahead.counted()
    await _turns()
    counter.answer = 0
    ahead.observe(set(), {"preview": 3})
    assert not (await ahead.counted()).settled
    counter.gate.set()
    await _turns()

    landed = await ahead.counted()
    assert (landed.waiting, landed.settled) == ({"preview": 0}, True), "handed a count too old"
    assert counter.times == 3
    assert told == ["jobs"]


async def test_the_first_read_when_a_run_ends_during_the_count_gets_the_count_after_it() -> None:
    """The first read of a process has nothing to be handed, so it waits; for a count begun after
    the last run it saw end, never for one begun before."""
    counter = _gated(answer=4)
    ahead = WorkAhead(fresh_for=3600.0)
    ahead.register("preview", counter.count)
    first = asyncio.create_task(ahead.counted())
    await _turns()
    ahead.observe(set(), {"preview": 1})
    second = asyncio.create_task(ahead.counted())
    await _turns()
    counter.answer = 0
    # Lets the first count through and holds the one after it.
    counter.gate.set()
    counter.gate.clear()
    assert (await first).waiting == {"preview": 4}
    await _turns()
    assert not second.done(), "the read was handed the count begun before the run ended"

    counter.gate.set()
    landed = await second
    assert (landed.waiting, landed.settled) == ({"preview": 0}, True)
    assert counter.times == 2


async def test_a_first_read_woken_after_the_count_it_needs_has_landed_starts_no_other() -> None:
    counter = _gated(answer=4)
    ahead = WorkAhead(fresh_for=3600.0)
    ahead.register("preview", counter.count)
    first = asyncio.create_task(ahead.counted())
    await _turns()
    ahead.observe(set(), {"preview": 1})
    second = asyncio.create_task(ahead.counted())
    await _turns()
    counter.answer = 0
    counter.gate.set()

    landed = await second
    await first
    assert (landed.waiting, landed.settled) == ({"preview": 0}, True)
    assert counter.times == 2, "a read started a count after the one it needed had landed"


async def test_a_first_read_that_does_not_wait_is_answered_at_once_and_told_when_the_count_lands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Tasks page's first read after a start: nothing counted yet, said not known, one count
    behind it however many reads arrive, and the page told to read again once it lands."""
    told = _told(monkeypatch)
    counter = _gated(answer=4)
    ahead = WorkAhead(fresh_for=3600.0)
    ahead.register("preview", counter.count)

    for _ in range(3):
        first = await asyncio.wait_for(ahead.counted(wait=False), EVENTUALLY_SECONDS)
        assert (first.known, first.settled, first.waiting, first.recount_in) == (
            False,
            False,
            {},
            None,
        )
        await _turns()
    assert counter.times == 1, "a read that found the count running started another"
    assert told == []

    counter.gate.set()
    await _turns()
    landed = await ahead.counted(wait=False)
    assert (landed.known, landed.settled, landed.waiting) == (True, True, {"preview": 4})
    assert told == ["jobs", "ended"], "nothing told the page the count had landed"


async def test_a_run_s_end_is_told_again_once_the_count_after_it_lands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The page reads as a run ends and is handed the count from before it. The count after it is
    told as an end is, or a row keeps files left that are done until the page's own pace comes
    round; a pass idle for a moment between two files is told at that pace."""
    told = _told(monkeypatch)
    counter = _gated(answer=4)
    counter.gate.set()
    ahead = WorkAhead(fresh_for=3600.0)
    ahead.register("preview", counter.count)
    await ahead.counted()

    async def read_after(finished: int) -> list[str]:
        told.clear()
        ahead.observe(set(), {"preview": finished})
        assert not (await ahead.counted()).settled
        await _turns()
        return list(told)

    assert await read_after(1) == ["jobs"], "no run had ended"
    ahead.run_ended()
    assert await read_after(2) == ["jobs", "ended"]
    assert await read_after(3) == ["jobs"], "one end was told twice"


async def test_an_end_during_the_count_is_told_by_the_count_after_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    told = _told(monkeypatch)
    counter = _gated(answer=4)
    counter.gate.set()
    ahead = WorkAhead(fresh_for=3600.0)
    ahead.register("preview", counter.count)
    await ahead.counted()
    counter.gate.clear()
    ahead.observe(set(), {"preview": 1})
    await ahead.counted()
    await _turns()

    ahead.run_ended()
    counter.gate.set()
    await _turns()
    assert told == ["jobs"], "told by a count begun before the end"
    ahead.observe(set(), {"preview": 2})
    await ahead.counted()
    await _turns()
    assert told == ["jobs", "jobs", "ended"]


async def test_an_answer_that_only_grew_old_is_counted_again_without_telling_the_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The page asks on its own beat while work is outstanding; only an answer handed out known
    wrong rings the bell."""
    told = _told(monkeypatch)
    monkeypatch.setattr(work_ahead, "monotonic", _Clock().now)
    asked = _counting()
    ahead = WorkAhead(fresh_for=0.0)
    ahead.register("probe", asked.count)
    await ahead.waiting()
    await ahead.waiting()
    await _turns()
    assert asked.times == 2
    assert told == []


async def test_a_count_that_moved_behind_a_read_is_told_and_one_that_did_not_is_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Paused in an import, the page kept the totals of the moment before the pause: nothing ran
    any more, so nothing sent it to read the count its own last read had begun."""
    told = _told(monkeypatch)
    monkeypatch.setattr(work_ahead, "monotonic", _Clock().now)
    counter = _gated(answer=4)
    counter.gate.set()
    ahead = WorkAhead(fresh_for=0.0)
    ahead.register("preview", counter.count)
    await ahead.waiting()
    await ahead.waiting()
    await _turns()
    assert told == []
    counter.answer = 3
    await ahead.waiting()
    await _turns()
    assert told == ["jobs"]
    await ahead.waiting()
    await _turns()
    assert told == ["jobs"], "the read it was told to make rang again"


async def test_the_answer_after_each_change_settles_on_what_a_fresh_count_says(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Files added, a product finished, a file removed, a file failed, a task canceled and a
    restart: after each, the answer handed out is the last count, said unsettled where a run
    ended, and once its count lands it is what a count taken fresh says."""
    _told(monkeypatch)
    library = _Library(lacking={"a", "b", "c"}, live={"a"})
    ahead = library.ahead()
    finished = 0

    async def settled_against_fresh(*, ended: bool) -> None:
        nonlocal finished
        before = await ahead.counted()
        if ended:
            finished += 1
            ahead.observe(set(), {"preview": finished})
            handed = await asyncio.wait_for(ahead.counted(), EVENTUALLY_SECONDS)
            assert (handed.waiting, handed.settled) == (before.waiting, False)
        await _turns()
        now, fresh = await ahead.counted(), await library.ahead().counted()
        assert now.settled
        assert (now.waiting, now.standing, now.arriving) == (
            fresh.waiting,
            fresh.standing,
            fresh.arriving,
        )

    await settled_against_fresh(ended=False)
    library.lacking |= {"d", "e"}  # files added
    await settled_against_fresh(ended=True)
    library.lacking.discard("a")  # a product finished
    library.live.discard("a")
    await settled_against_fresh(ended=True)
    library.lacking.discard("b")  # a file removed
    await settled_against_fresh(ended=True)
    library.failed.add("c")  # a file failed: given up on, no longer waiting
    await settled_against_fresh(ended=True)
    library.live.add("d")
    await settled_against_fresh(ended=True)
    library.live.discard("d")  # a task canceled
    await settled_against_fresh(ended=True)
    ahead = library.ahead()  # a restart
    finished = 0
    await settled_against_fresh(ended=False)
    assert (await ahead.waiting()) == {"preview": 2}


class _Library:
    """Files lacking a preview, the files live jobs are about, and those given up on."""

    def __init__(self, *, lacking: set[str], live: set[str]) -> None:
        self.lacking = lacking
        self.live = live
        self.failed: set[str] = set()

    def ahead(self) -> WorkAhead:
        async def owed() -> dict[str, Standing]:
            waiting = self.lacking - self.failed
            under_way = len(waiting & self.live)
            return {"preview": Standing(Owed({"video": len(waiting)}, {"video": under_way}))}

        ahead = WorkAhead(fresh_for=3600.0)
        ahead.register_together(owed)
        return ahead


def _told(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the Tasks page was told to read again about."""
    told: list[str] = []
    monkeypatch.setattr(work_ahead, "announce_now", lambda _audience, about: told.append(about))
    return told


async def test_a_count_that_costs_more_is_reused_for_longer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The counting takes at most a tenth of the time while a screen watches it, so the passes the
    screen reports on keep their readers: a count of two seconds is reused for twenty, not five."""
    clock = _Clock()
    monkeypatch.setattr(work_ahead, "monotonic", clock.now)
    times = 0

    async def costly() -> int:
        nonlocal times
        times += 1
        clock.at += 2.0
        return 1

    ahead = WorkAhead(fresh_for=5.0)
    ahead.register("face_scan", costly)
    await ahead.waiting()

    clock.at += 12.0
    await ahead.waiting()
    await _turns()
    assert times == 1, "a count costing two seconds was taken again twelve seconds later"

    clock.at += 7.0
    await ahead.waiting()
    await _turns()
    assert times == 2


class _gated:
    """A counter that answers only once let go, so a test can hold a count open."""

    def __init__(self, *, answer: int) -> None:
        self.answer = answer
        self.times = 0
        self.gate = asyncio.Event()

    async def count(self) -> int:
        # What the library held when the count began, which is what a count reports.
        answer = self.answer
        self.times += 1
        await self.gate.wait()
        return answer


class _Clock:
    def __init__(self) -> None:
        self.at = 1000.0

    def now(self) -> float:
        return self.at


async def _turns() -> None:
    """Let every task that can move, move: a count started behind a read runs on later turns."""
    for _ in range(20):
        await asyncio.sleep(0)


def _answering(total: int) -> Counter:
    async def counter() -> int:
        return total

    return counter


def _raising() -> Counter:
    async def counter() -> int:
        raise RuntimeError("the model is not loaded")

    return counter


class _counting:
    def __init__(self) -> None:
        self.times = 0

    async def count(self) -> int:
        self.times += 1
        return 7


# --- the run, which must only ever go forwards ---------------------------------------------------


def test_the_finished_count_climbs_as_the_work_lands() -> None:
    """The number never goes BACKWARDS while the machine is working.

    Counting finished jobs in a window that begins at the oldest unfinished one would let finished
    work fall out of the far end, since that window moves forward as the oldest finish: the x of
    the total would keep resetting.

    Nothing here reads a timestamp. `left` is counted from the library and only falls, and `done` is
    the run's size minus it, so it cannot go backwards.
    """
    ahead = WorkAhead()

    first = ahead.run_of("probe", left=1000, done_already=19, busy=True)
    assert (first.total, first.done) == (1019, 19)

    later = ahead.run_of("probe", left=400, done_already=3, busy=True)

    assert later.total == 1019, "the size of the run moved under the reader"
    assert later.done == 619, "finished work was forgotten as the queue drained"


def test_the_run_grows_rather_than_reporting_more_done_than_there_was() -> None:
    """Files arriving mid-run raise what is left. A fixed total below it would report a number of
    finished files that never existed; a longer run is what actually happened."""
    ahead = WorkAhead()
    ahead.run_of("probe", left=100, done_already=0, busy=True)

    more = ahead.run_of("probe", left=250, done_already=0, busy=True)

    assert more.total == 250
    assert more.done == 0, "arriving work was reported as finished work"


def test_a_kind_that_is_not_busy_has_no_run_and_is_measured_fresh_next_time() -> None:
    """Otherwise the next run is measured against a batch that finished hours ago."""
    ahead = WorkAhead()
    ahead.run_of("probe", left=1000, done_already=0, busy=True)

    idle = ahead.run_of("probe", left=40, done_already=0, busy=False)
    assert (idle.total, idle.done, idle.left) == (40, 0, 40)

    started = ahead.run_of("probe", left=40, done_already=0, busy=True)
    assert started.total == 40, "a new run was measured against the last one"


# --- what is done, counted --------------------------------------------------------------------


async def test_what_is_done_and_what_is_left_are_asked_on_one_cycle() -> None:
    """Two answers read a second apart describe two moments. They share the counters' cache; a
    kind whose left cannot be counted says nothing of what it has done."""
    asked: list[str] = []

    async def left() -> int:
        asked.append("left")
        return 7

    async def done() -> int:
        asked.append("done")
        return 63

    ahead = WorkAhead()
    ahead.register("probe", left)
    ahead.register("thumbnail", _raising())
    ahead.register_done("probe", done)
    ahead.register_done("thumbnail", done)

    first, again = await ahead.counted(), await ahead.counted()

    assert first.waiting == {"probe": 7} and first.done == again.done == {"probe": 63}
    assert asked == ["left", "done", "done"], "asked again instead of sharing"


async def test_what_the_walks_have_left_to_read_is_taken_on_the_same_count() -> None:
    """Read apart from the library's count, a file the walk took in since that count would be
    neither read nor unread, and the Scan row's total would sag below the folder's count."""
    read, added = [0], [0]

    async def taken_in() -> int:
        return read[0]

    async def walks() -> FilesToRead:
        left = {"video": 769.0 - read[0]}
        return FilesToRead(by_kind=left, uncounted=added[0], read_before=added[0])

    ahead = WorkAhead(fresh_for=3600.0, to_read=walks)
    ahead.register("probe", _answering(0))
    ahead.register_done("probe", taken_in)
    first = await ahead.counted()
    read[0], added[0] = 600, 1

    held = await ahead.counted()
    now = await ahead.unread_now(held)

    assert held.done["probe"] + held.unread.by_kind["video"] == 769  # type: ignore[union-attr]
    assert now == FilesToRead(by_kind={"video": 769.0}, uncounted=1, read_before=1), (
        "a folder added is told now"
    )
    assert first.unread == held.unread
    assert await WorkAhead().unread_now(held) is None


async def test_walks_that_cannot_be_read_leave_the_unread_unknown() -> None:
    async def broken() -> FilesToRead:
        raise RuntimeError("the queue is not there")

    ahead = WorkAhead(to_read=broken)

    assert await ahead.unread_now(await ahead.counted()) is None


async def test_what_is_waiting_is_split_by_media_kind_where_a_counter_can_say() -> None:
    """What the estimate prices apart. A kind with nothing waiting is dropped, and a counter that
    fails is left out rather than read as a library of nothing but the other kinds."""

    async def split() -> dict[str, int]:
        return {"video": 40, "image": 0, "gif": 3}

    async def broken() -> dict[str, int]:
        raise RuntimeError("the table is not there")

    ahead = WorkAhead()
    ahead.register_kinds("preview", split)
    ahead.register_kinds("sprite", broken)

    assert await ahead.waiting_by_kind() == {"preview": {"video": 40, "gif": 3}}


async def test_kinds_counted_together_say_what_is_on_its_way_and_what_waits_for_a_run() -> None:
    """Of 2,727 files read and lacking faces, 36 have a job; the others wait for a run of the
    task, or are handed out by themselves where a pass of its own walks for them."""
    owed = Owed(left={"video": 2000, "image": 727, "gif": 0}, under_way={"video": 36}, coming=5)

    async def together() -> dict[str, Standing]:
        return {
            "face_scan": Standing(owed),
            "describe_beside": Standing(owed, on_request=False),
        }

    async def broken() -> dict[str, Standing]:
        raise RuntimeError("the table is not there")

    ahead = WorkAhead()
    ahead.register_together(broken)
    ahead.register_together(together)
    counted = await ahead.counted()

    assert counted.waiting == {"face_scan": 2732, "describe_beside": 2732}
    assert counted.standing == {"face_scan": 2691, "describe_beside": 0}
    assert counted.coming == {"face_scan": 5, "describe_beside": 2696}
    assert counted.arriving["face_scan"] == {"video": 36}
    assert counted.by_kind["face_scan"] == {"video": 2000, "image": 727}
