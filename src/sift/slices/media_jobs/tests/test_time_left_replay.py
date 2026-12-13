# SPDX-License-Identifier: AGPL-3.0-or-later
"""Recorded imports replayed through the ledger and Activity's rows, each row's time left scored
against when its work really ended: in its words, within a minute, by third of its life."""

from __future__ import annotations

from typing import Any

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import time_left
from sift.slices.media_jobs.tests import replay

pytestmark = pytest.mark.integration

#: Each recording, the one played before it, the pool's workers, and its read bound by the pool.
#: Per row: words holding the end in all and by third, minutes with a time, minutes stopped, word
#: changes an hour, the numbers holding the end, and the slow end's move a minute, in percent.
WHOLE = {
    "import-without-hold.csv.gz": (
        "import-with-hold.csv.gz",
        {
            "scan": (100, [100, 100, 100], 91, 0, 34, 55, 8),
            "generate": (100, [100, 100, 100], 89, 0, 28, 83, 7),
            "fingerprint": (96, [85, 100, 100], 89, 0, 40, 24, 0),
        },
    ),
    # Recorded under the family hold, which no longer exists: the passes' first third waited for
    # the walk's end, which nothing now makes them do.
    "import-with-hold.csv.gz": (
        "import-stall-and-eco.csv.gz",
        {
            "scan": (100, [None, 100, 100], 62, 0, 28, 0, 29),
            "generate": (91, [100, 81, 100], 73, 0, 42, 38, 5),
            "fingerprint": (82, [0, 82, 100], 73, 4, 27, 30, 14),
        },
    ),
    "import-stall-and-eco.csv.gz": (
        "import-without-hold.csv.gz",
        {
            "scan": (97, [88, 100, 100], 90, 0, 39, 52, 4),
            "generate": (41, [100, 37, 25], 75, 3, 47, 25, 0),
            "fingerprint": (38, [100, 33, 18], 78, 3, 48, 21, 0),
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
    assert replay.countdowns(said) == {family: (0, 0) for family in _rows(said)}


def _rows(said: list[replay.Said]) -> set[str]:
    return {one.family for one in said}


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


#: Each recording against the bar (`replay.marked`): minutes scored; held, tight, both and
#: measuring in percent; wild figures and rises, counted.
MARKED = {
    "import-share-medium.csv.gz": {
        "scan": _mark(19, 100, 100, 100, 0, 0, 0),
        "generate": _mark(23, 100, 96, 96, 0, 0, 0),
        "fingerprint": _mark(23, 100, 100, 100, 0, 0, 1),
    },
    "import-without-hold.csv.gz": {
        "scan": _mark(15, 100, 87, 87, 0, 0, 0),
        "generate": _mark(17, 100, 88, 88, 0, 0, 0),
        "fingerprint": _mark(17, 100, 88, 88, 0, 0, 1),
    },
    "import-with-hold.csv.gz": {
        "scan": _mark(2, 100, 100, 100, 0, 0, 0),
        "generate": _mark(19, 79, 84, 79, 16, 0, 2),
        "fingerprint": _mark(19, 68, 84, 68, 16, 3, 1),
    },
    "import-stall-and-eco.csv.gz": {
        "scan": _mark(19, 95, 84, 79, 0, 0, 1),
        "generate": _mark(19, 37, 89, 37, 11, 3, 0),
        "fingerprint": _mark(21, 33, 86, 33, 10, 1, 1),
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
    assert replay.countdowns(said) == {family: (0, 0) for family in _rows(said)}
    # Every minute held and tight on this recording: the read priced by its files and its bytes,
    # the passes' work after it at what it costs with no read beside it.
    assert all((one["held_and_tight"] or 0) >= replay.MARK_SHARE for one in MARKED[name].values())
    # Before a pass has measured a pace of its own it says "Measuring.", not the hours the read's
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
    assert off == {"generate": 0.7, "fingerprint": 0.9}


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
    steady = {family: replay.steadiness(said, family) for family in ("scan", "generate")}
    assert {family: round(one["changes_an_hour"] or 0) for family, one in steady.items()} == {
        "scan": 10,
        "generate": 9,
    }
    # The first two minutes say "Measuring." until the read has a pace of its own, and a pass
    # until it has its own: a few seconds more for Generate.
    assert {family: round(one["said"] or 0) for family, one in steady.items()} == {
        "scan": 97,
        "generate": 97,
    }
    assert all(one["move"] == 0 for one in steady.values())


def _held_strictly(record: replay.Recording, said: list[replay.Said]) -> tuple[int, int, float]:
    """Of the row's pages with a window, how many held the real finish with no tolerance, how
    many there were, and its first window's middle over the real time left."""
    end = replay.ends(record)["identify"]
    windows = [
        (one.at, time_left.window_of(one.quick, one.slow))
        for one in said
        if one.family == "identify" and one.quick is not None and one.slow is not None
    ]
    held = sum(low <= end - at <= high for at, (low, high) in windows)
    at, (low, high) = windows[0]
    return held, len(windows), round((max(low, 60) * high) ** 0.5 / (end - at), 2)


#: An Identify press played with its files left counted by media kind and without: of the row's
#: windows, how many held the real finish, of how many, and its first one's middle over it.
PRESSED = {False: (49, 60, 1.42), True: (60, 60, 0.71)}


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
        assert replay.marked(record, said)["identify"] == _mark(10, 100, 100, 100, 0, 0, 0)


#: The same press's files played as a Fingerprint pass, which runs one job a file of its own.
FINGERPRINTED = {False: (46, 60, 0.87), True: (60, 60, 0.71)}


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
