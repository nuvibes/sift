# SPDX-License-Identifier: AGPL-3.0-or-later
"""Recorded imports replayed through the ledger and Activity's rows, each row's time left scored
against when its work really ended: in its words, within a minute, by third of its life."""

from __future__ import annotations

import math
from itertools import pairwise
from typing import Any

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import time_left
from sift.slices.media_jobs import pooled
from sift.slices.media_jobs.tests import replay

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("calls_made_directly")]

#: Each recording, the one played before it, the pool's workers, and its read bound by the pool.
#: Per row: words holding the end in all and by third, minutes with a time, minutes stopped, word
#: changes an hour, the numbers holding the end, and the slow end's move a minute, in percent.
WHOLE = {
    "import-without-hold.csv.gz": (
        "import-with-hold.csv.gz",
        {
            "scan": (100, [100, 100, 100], 91, 0, 34, 57, 8),
            "generate": (100, [100, 100, 100], 78, 0, 38, 90, 11),
            "fingerprint": (98, [86, 100, 100], 79, 0, 31, 52, 11),
        },
    ),
    # Recorded under the family hold, which no longer exists: the passes' first third waited for
    # the walk's end, which nothing now makes them do.
    "import-with-hold.csv.gz": (
        "import-stall-and-eco.csv.gz",
        {
            "scan": (100, [None, 100, 100], 62, 0, 28, 0, 29),
            "generate": (88, [None, 77, 100], 67, 0, 39, 62, 12),
            "fingerprint": (89, [0, 84, 100], 69, 0, 25, 71, 17),
        },
    ),
    "import-stall-and-eco.csv.gz": (
        "import-without-hold.csv.gz",
        {
            "scan": (97, [88, 100, 100], 90, 0, 39, 49, 5),
            "generate": (87, [100, 74, 100], 66, 1, 39, 2, 8),
            "fingerprint": (94, [100, 88, 100], 69, 0, 35, 56, 15),
        },
    ),
}


def _whole(said: dict[str, Any]) -> tuple[Any, ...]:
    keys = ("words", "thirds", "said", "stalled", "changes_an_hour", "numbers", "move")
    return tuple(
        [None if one is None else round(one) for one in said[key]]
        if key == "thirds"
        else round(said[key])
        for key in keys
    )


@pytest.mark.parametrize("name", sorted(WHOLE))
async def test_a_recorded_import_is_said_as_it_really_went(temp_db: Database, name: str) -> None:
    before, expected = WHOLE[name]
    record = replay.load(name)
    said = await replay.replay(record, temp_db, workers=12, after=replay.load(before))
    scored = replay.scored(record, said)
    assert {family: _whole(one) for family, one in scored.items()} == expected
    assert replay.marked(record, said) == MARKED[name]
    assert replay.flips(said) == {family: 0 for family in _rows(said)}
    _no_worse(replay.ranged(record, said), RANGED[name])


def _rows(said: list[replay.Said]) -> set[str]:
    return {one.family for one in said}


#: Each recording's rows: the share of minutes whose words held the real finish, and the median
#: width of those words (high end over low). A ratchet: either getting worse fails.
RANGED = {
    "import-without-hold.csv.gz": {
        "scan": (100, 3.0),
        "generate": (100, 4.0),
        "fingerprint": (100, 3.0),
    },
    "import-with-hold.csv.gz": {
        "scan": (100, 5.0),
        # Said a minute sooner, at a quarter of an hour left, and that minute's words missed.
        "generate": (87, 5.0),
        # Its kinds fitted from its own minutes: one step of the words wider at the median.
        "fingerprint": (87, 5.0),
    },
    "import-stall-and-eco.csv.gz": {
        "scan": (95, 4.0),
        "generate": (87, 5.0),
        "fingerprint": (88, 5.0),
    },
    "import-share-medium.csv.gz": {
        "scan": (100, 3.0),
        "generate": (100, 3.0),
        "fingerprint": (100, 3.0),
    },
    "share-hour.csv.gz": {
        "scan": (82, 3.0),
        "generate": (77, 3.0),
        "fingerprint": (63, 3.0),
        "identify": (70, 3.0),
        # Of 56 minutes with a time, where 49 had one before its queue's empty moments kept it.
        "semantic": (85, 3.0),
    },
    "identify-press-local.csv.gz": {"identify": (100, 5.0)},
}


async def test_a_pass_left_alone_on_a_full_pool_ends_at_the_whole_pool_s_rate(
    temp_db: Database,
) -> None:
    """Generate ends first; Fingerprint then has every worker. Its own pace, measured while it
    shared them, priced its last two minutes at over ten; at the pool's rate its words hold its
    finish and say under five minutes."""
    record = replay.load("import-stall-and-eco.csv.gz")
    said = await replay.replay(
        record, temp_db, workers=12, after=replay.load("import-without-hold.csv.gz")
    )
    ends = replay.ends(record)
    alone = [
        (one.at, time_left.window_of(one.quick, one.slow))
        for one in said
        if one.family == "fingerprint"
        and ends["generate"] <= one.at < ends["fingerprint"]
        and one.quick is not None
        and one.slow is not None
    ]
    assert len(alone) >= 6
    for at, (low, high) in alone:
        truth = ends["fingerprint"] - at
        assert low - time_left.TOLERANCE <= truth <= high + time_left.TOLERANCE, (at, truth)
        assert high <= 300, (at, high)


def _no_worse(found: dict[str, tuple[int, float]], floor: dict[str, tuple[int, float]]) -> None:
    assert set(found) == set(floor)
    for family, (right, width) in floor.items():
        assert found[family][0] >= right, (family, found[family], "right less often")
        assert found[family][1] <= width, (family, found[family], "wider")


def _mark(
    minutes: int, held: int, tight: int, both: int, measuring: int, wild: int, rises: int
) -> dict[str, int | None]:
    return {
        "minutes": minutes,
        "held": held,
        "tight": tight,
        "held_and_tight": both,
        "measuring": measuring,
        "wild": wild,
        "rises": rises,
    }


#: The share recording's tightness per family today, a floor: it may rise, a fall fails.
TIGHT_FLOOR = {"scan": 100, "generate": 87, "fingerprint": 91}

#: Each recording against the bar (`replay.marked`): minutes scored; held, tight, both and
#: measuring in percent; wild figures and rises, counted.
MARKED = {
    "import-share-medium.csv.gz": {
        "scan": _mark(19, 100, 100, 100, 0, 0, 0),
        "generate": _mark(23, 91, 87, 87, 9, 0, 0),
        "fingerprint": _mark(23, 91, 91, 91, 9, 0, 0),
    },
    "import-without-hold.csv.gz": {
        "scan": _mark(15, 100, 87, 87, 0, 0, 0),
        "generate": _mark(17, 88, 71, 71, 12, 0, 0),
        "fingerprint": _mark(17, 88, 88, 88, 12, 0, 0),
    },
    "import-with-hold.csv.gz": {
        "scan": _mark(2, 100, 100, 100, 0, 0, 0),
        "generate": _mark(19, 68, 79, 68, 21, 1, 2),
        "fingerprint": _mark(19, 68, 79, 68, 21, 1, 1),
    },
    "import-stall-and-eco.csv.gz": {
        "scan": _mark(19, 95, 84, 79, 0, 0, 1),
        # One of its last minutes less tight: its last files cost more a task than those done.
        "generate": _mark(19, 68, 37, 26, 21, 0, 0),
        "fingerprint": _mark(21, 71, 43, 33, 19, 0, 0),
    },
}


async def test_an_import_read_from_a_share_is_held_to_the_bar(temp_db: Database) -> None:
    """5,076 files read from a network share at 5 to 15 MB/s, the share setting the read's pace
    from its first minute, after the 265 files the library took in before them; the passes after
    the read get their files as it takes them in, and cost a fifth as much once it ends."""
    name = "import-share-medium.csv.gz"
    record = replay.load(name)
    said = await replay.replay(
        record,
        temp_db,
        workers=8,
        pool_bound=lambda at: at < 60,
        after=replay.load("import-share-small.csv.gz"),
    )
    assert replay.marked(record, said) == MARKED[name]
    assert replay.flips(said) == {family: 0 for family in _rows(said)}
    _no_worse(replay.ranged(record, said), RANGED[name])
    # Held is the bar: words that hold the end are true. Tightness is a floor at what each family
    # reaches today, which may rise but not fall: a pass beside others says true bounds, wide
    # while its share of the workers is not known.
    assert all((one["held"] or 0) >= replay.MARK_SHARE for one in MARKED[name].values())
    tight = {family: one["tight"] for family, one in replay.marked(record, said).items()}
    assert all((tight[family] or 0) >= floor for family, floor in TIGHT_FLOOR.items())
    # Before a pass has measured a pace of its own it says "Estimating.", not the hours the read's
    # pace on the share would price its files at.
    ends = replay.ends(record)
    first = {
        one.family: one
        for one in reversed(said)
        if one.family != "scan" and one.quick is not None and one.slow is not None
    }
    off = {}
    for family, one in first.items():
        low, high = time_left.window_of(one.quick or 0, one.slow or 0)
        off[family] = round((max(low, 60) * high) ** 0.5 / (ends[family] - one.at), 1)
    assert off == {"generate": 1.1, "fingerprint": 1.1}


async def test_an_hour_of_a_share_paced_import_holds_its_words_and_its_files(
    temp_db: Database,
) -> None:
    record = replay.load("share-hour.csv.gz")
    said = await replay.replay(
        record,
        temp_db,
        workers=23,
        pool_bound=lambda _at: False,
        after=replay.load("import-without-hold.csv.gz"),
    )
    held = {n: round(replay.horizon(record, said, "scan", n) or 0) for n in (100, 300, 500)}
    assert held == {100: 64, 300: 59, 500: 59}
    _no_worse(replay.ranged(record, said), RANGED["share-hour.csv.gz"])
    steady = {family: replay.steadiness(said, family) for family in ("scan", "generate")}
    assert {family: round(one["changes_an_hour"] or 0) for family, one in steady.items()} == {
        "scan": 10,
        "generate": 7,
    }
    # The first two minutes say "Estimating." until the read has a pace of its own, and a pass
    # until its cost a task has settled: two minutes more for Generate.
    assert {family: round(one["said"] or 0) for family, one in steady.items()} == {
        "scan": 97,
        "generate": 93,
    }
    assert all(one["move"] == 0 for one in steady.values())


def _held_strictly(
    record: replay.Recording, said: list[replay.Said], family: str = "identify"
) -> tuple[int, int, float]:
    """Of the row's pages with a window, how many held the real finish with no tolerance, how
    many there were, and its first window's middle over the real time left."""
    end = replay.ends(record)[family]
    windows = [
        (one.at, time_left.window_of(one.quick, one.slow))
        for one in said
        if one.family == family and one.quick is not None and one.slow is not None
    ]
    held = sum(low <= end - at <= high for at, (low, high) in windows)
    at, (low, high) = windows[0]
    return held, len(windows), round((max(low, 60) * high) ** 0.5 / (end - at), 2)


#: An Identify press played with its files left counted by media kind and without: of the row's
#: windows, how many held the real finish, of how many, and its first one's middle over it.
PRESSED = {False: (45, 49, 1.73), True: (54, 54, 0.96)}


@pytest.mark.parametrize("counted", sorted(PRESSED))
async def test_an_identify_press_whose_videos_come_first_is_priced_by_kind(
    temp_db: Database, counted: bool
) -> None:
    """3,985 files pressed on a library's Identify, one task a file making every product: its first
    folders held most of its 449 videos, and its photographs went three times as fast. Priced with
    no media kind, its first range's middle was 42% over the real finish and a fifth of its ranges
    missed it; priced by kind, every range holds it."""
    record = replay.load("identify-press-local.csv.gz")
    said = await replay.replay(record, temp_db, workers=23, kinds_counted=counted)
    assert _held_strictly(record, said) == PRESSED[counted]
    if counted:
        assert replay.marked(record, said)["identify"] == _mark(10, 90, 90, 90, 10, 0, 0)
        _no_worse(replay.ranged(record, said), RANGED["identify-press-local.csv.gz"])


#: A switch of the Smart Search models played with its videos' lengths known and without: of the
#: row's windows, how many held the real finish, of how many, and its first one's middle over it.
SWITCHED = {False: (128, 240, 0.71), True: (236, 240, 0.89)}


@pytest.mark.parametrize("known", sorted(SWITCHED))
async def test_long_videos_after_short_ones_are_priced_by_the_frames_read_of_them(
    temp_db: Database, known: bool
) -> None:
    """3,135 made-up files described by the real models, eight at once: its first videos were three
    and four seconds long and its last eleven, and a video takes as long as the frames read of it.
    At one price a video it said up to 15 minutes with 28 left."""
    record = replay.load("describe-short-clips-first.csv.gz")
    if not known:
        for job in record.jobs:
            job.seconds = None
    said = await replay.replay(record, temp_db, workers=8)
    assert _held_strictly(record, said, "semantic") == SWITCHED[known]
    end = replay.ends(record)["semantic"]
    short = max(end - one.at - one.slow for one in said if one.slow is not None)
    assert (short > 780) if not known else (short < 60), f"{short:.0f} s too short at worst"


#: The same press's files played as a Fingerprint pass, which runs one job a file of its own.
FINGERPRINTED = {False: (41, 50, 1.04), True: (54, 54, 0.96)}


@pytest.mark.parametrize("counted", sorted(FINGERPRINTED))
async def test_a_fingerprint_pass_whose_videos_come_first_is_priced_by_kind(
    temp_db: Database, counted: bool
) -> None:
    record = replay.load("identify-press-local.csv.gz")
    for job in record.jobs:
        job.type = "fingerprint_file"
    said = await replay.replay(record, temp_db, workers=23, kinds_counted=counted)
    end = replay.ends(record)["fingerprint"]
    windows = [
        (one.at, time_left.window_of(one.quick, one.slow))
        for one in said
        if one.family == "fingerprint" and one.quick is not None and one.slow is not None
    ]
    held = sum(low <= end - at <= high for at, (low, high) in windows)
    at, (low, high) = windows[0]
    first = round((max(low, 60) * high) ** 0.5 / (end - at), 2)
    assert (held, len(windows), first) == FINGERPRINTED[counted]


#: The shape of a rescan of a share whose work was archives found as they were: this many of them,
#: settled at about this many a second, no file arriving and so no task finishing.
UNCHANGED_ARCHIVES, ARCHIVES_A_SECOND = 1_649, 4.1


def _archives_settled() -> replay.Recording:
    """The walk counted, then its archives settled at a steady pace, its count falling each page."""
    took = UNCHANGED_ARCHIVES / ARCHIVES_A_SECOND
    jobs = [
        replay.Job("scan_count", "", 0.0, 0.0, 30.0, True),
        replay.Job("scan", "", 0.0, 30.0, 30.0 + took, True),
    ]
    marks = [
        ("unread", 30.0 + at, max(0, round(UNCHANGED_ARCHIVES - at * ARCHIVES_A_SECOND)))
        for at in range(0, int(took) + 1, 10)
    ]
    return replay.Recording(jobs, marks)


async def test_a_walk_settling_unchanged_archives_says_its_time_by_its_falling_count(
    temp_db: Database,
) -> None:
    """No file of it is read, so no task finishes and nothing prices it: once its files left
    have fallen a minute it says a range from that fall, which holds when it really ends, and
    never that it has stopped."""
    record = _archives_settled()
    said = await replay.replay(record, temp_db, workers=23, pool_bound=lambda _at: False)
    end = 30.0 + UNCHANGED_ARCHIVES / ARCHIVES_A_SECOND
    scan = [one for one in said if one.family == "scan" and one.at < end - 30]
    assert scan, "the walk's row was never said"
    assert not any(one.unknown == pooled.STALLED for one in scan)
    windows = [(one.at, one.quick, one.slow) for one in scan if one.quick is not None]
    # Said once it would otherwise have stopped, two minutes into the run with no task finished.
    assert windows[0][0] <= 30.0 + time_left.STALLED_AFTER
    held = sum(
        quick is not None and slow is not None and quick - 60 <= end - at <= slow + 60
        for at, quick, slow in windows
    )
    assert held == len(windows)


async def test_smart_search_ends_with_the_identify_tasks_that_describe_its_files(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An imported file is described by its one Identify task, so no describing ends by itself to
    price the rest from: Smart Search had no time in any minute of such a run."""
    monkeypatch.setitem(
        replay.CARRIED, "identify_file", ("face_scan", "watermark_read", "semantic_describe")
    )
    record = replay.load("identify-press-local.csv.gz")
    said = await replay.replay(record, temp_db, workers=23, named=True)
    times = {
        family: [(one.at, one.quick, one.slow) for one in said if one.family == family]
        for family in ("identify", "semantic")
    }
    assert times["semantic"] == times["identify"]
    assert sum(quick is not None for _at, quick, _slow in times["semantic"]) == 54
    assert replay.marked(record, said)["identify"] == _mark(10, 90, 90, 90, 10, 0, 0)


#: Pictures first, a video among every so many of them, then videos alone, on two workers.
PICTURES, AMONG, VIDEOS_LAST = 2_000, 25, 240
#: The worker seconds of each, as a library described with the real models took.
PICTURE_TOOK, VIDEO_TOOK = 0.7, 8.1


def _videos_last(job_type: str) -> replay.Recording:
    kinds = ["video" if n % AMONG == 0 else "image" for n in range(PICTURES)]
    free, jobs = [0.0, 0.0], []
    for kind in [*kinds, *["video"] * VIDEOS_LAST]:
        worker = free.index(min(free))
        began = free[worker]
        free[worker] = began + (VIDEO_TOOK if kind == "video" else PICTURE_TOOK)
        jobs.append(replay.Job(job_type, kind, 0.0, began, free[worker], True))
    return replay.Recording(jobs, [])


@pytest.mark.parametrize(
    ("job_type", "family"),
    [("semantic_describe_beside", "semantic"), ("identify_file", "identify")],
)
async def test_the_videos_after_a_run_s_pictures_are_never_priced_as_pictures(
    temp_db: Database, job_type: str, family: str
) -> None:
    """A switch of the Smart Search models pressed with the real ones said 171 to 290 seconds with
    680 left: its last videos were priced at what its tasks, nearly all pictures, had cost."""
    record = _videos_last(job_type)
    said = await replay.replay(record, temp_db, workers=2)
    end = replay.ends(record)[family]
    ranged = [one for one in said if one.family == family and one.slow is not None]
    assert ranged
    for one in ranged:
        assert one.quick is not None and one.slow is not None
        low, high = time_left.window_of(one.quick, one.slow)
        assert low - time_left.TOLERANCE <= end - one.at <= high + time_left.TOLERANCE, one


#: A file is found, read and its picture made every so many seconds, none known of before.
APART, FILES = 40.0, 45


def _a_file_at_a_time() -> replay.Recording:
    jobs = []
    for n in range(FILES):
        at = APART * n
        jobs.append(replay.Job("probe", "image", at, at, at + 6, True, 1_000_000, at))
        jobs.append(replay.Job("thumbnail", "image", at + 6, at + 6, at + 20, True, None, at))
    return replay.Recording(jobs, [])


async def test_a_pass_fed_a_file_at_a_time_keeps_its_time_between_them(temp_db: Database) -> None:
    """Its queue is empty between two files of an import: each time, the range was let go and two
    minutes of Estimating began again, so it never said one."""
    said = await replay.replay(_a_file_at_a_time(), temp_db, workers=12)
    shown = [one.quick is not None for one in said if one.family == "generate"]
    assert sum(a != b for a, b in pairwise(shown)) == 1, "a time once shown stays"
    assert sum(shown) / len(shown) > SHOWN


#: The share of the minutes with a file left that say a time.
SHOWN = 0.7


def _catching_up(*, queued: bool) -> replay.Recording:
    """7,000 pictures wanting fingerprints: a catch-up doing fifty a task, one task at a time,
    63 seconds each, and from its 40th task the pictures' own, 18 at once, where they are `queued`."""
    pages = [
        replay.Job("fingerprint_stash_box", "unknown", 63.0 * n, 63.0 * n, 63.0 * (n + 1), True)
        for n in range(50)
    ]
    for page in pages:
        page.files = 50
    began, each = (63.0 * 40, 12.6) if queued else (None, 0.0)
    own = [
        replay.Job(
            "fingerprint_file",
            "image",
            0.0 if queued else math.inf,
            None if began is None else began + (n // 18) * each,
            None if began is None else began + (n // 18 + 1) * each,
            True,
        )
        for n in range(4_500)
    ]
    return replay.Recording([*pages, *own], [])


async def test_a_catch_up_of_fifty_files_a_task_never_says_days_for_an_hours_work(
    temp_db: Database,
) -> None:
    """Counted as a file each, its tasks said days until the files' own began."""
    record = _catching_up(queued=True)
    said = [
        one
        for one in await replay.replay(record, temp_db, workers=18)
        if one.family == "fingerprint"
    ]
    # One task at a time is no pace of tasks that run eighteen at once.
    before = [one for one in said if one.at < 63 * 40]
    assert before and {one.quick for one in before} == {None}
    end = replay.ends(record)["fingerprint"]
    timed = [(end - one.at, one.quick, one.slow) for one in said if one.quick and one.slow]
    assert timed and end - timed[0][0] < 63 * 40 + 300
    out = [one for one in timed if one[0] > 600 and not one[1] - 60 <= one[0] <= one[2] + 60]
    assert not out


async def test_a_catch_up_that_does_every_file_itself_is_timed_by_the_files_it_does(
    temp_db: Database,
) -> None:
    said = await replay.replay(_catching_up(queued=False), temp_db, workers=18)
    timed = [one for one in said if one.family == "fingerprint" and one.quick is not None]
    assert timed
    took = 4_500 * 63 / 50
    assert all(one.quick < 1.05 * took < 1.05 * one.slow for one in timed)  # type: ignore[operator]
