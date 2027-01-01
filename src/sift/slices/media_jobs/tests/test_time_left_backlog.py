# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Any

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import time_left
from sift.kernel.jobs.families import Family
from sift.slices.importing.jobs import GENERATE, GENERATE_FILE, IDENTIFY, IDENTIFY_FILE
from sift.slices.media_jobs.activity_records import ESTIMATING_THE_COUNT
from sift.slices.media_jobs.tests.backlog import Backlog, play
from sift.slices.media_jobs.tests.replay import TICK

pytestmark = pytest.mark.usefixtures("calls_made_directly")

BAR = 89

ODD = (("face_scan", 0.01, 30), ("thumbnail", 0.01, 30))


def _identify(left: int, workers: float = 4.0, cost: float = 0.4, **more: Any) -> Backlog:
    return Backlog(
        Family.IDENTIFY, IDENTIFY, IDENTIFY_FILE, "face_scan", "faces", left, cost, workers, **more
    )


def _generate(left: int, workers: float = 4.0, cost: float = 0.2, **more: Any) -> Backlog:
    return Backlog(
        Family.GENERATE,
        GENERATE,
        GENERATE_FILE,
        "thumbnail",
        "thumbnails",
        left,
        cost,
        workers,
        **more,
    )


def _right(run: Backlog) -> int:
    timed = right = 0
    for _at, left, quick, slow, _unknown in run.said:
        if quick is None or slow is None:
            continue
        low, high = time_left.window_of(quick, slow)
        truth = left * run.pace
        timed += 1
        right += low - time_left.TOLERANCE <= truth <= high + time_left.TOLERANCE
    assert timed, "it said a time at least once"
    return round(100 * right / timed)


def _never_a_tenth(run: Backlog) -> None:
    for at, left, _quick, slow, _unknown in run.said:
        if slow is not None and left > 1000:
            assert slow * 10 >= left * run.pace, f"{slow} s said at {at} s for {left} files left"


@pytest.mark.parametrize(
    "run",
    [
        pytest.param(lambda: _identify(20_000), id="identify-20000"),
        pytest.param(lambda: _generate(20_000), id="generate-20000"),
        pytest.param(lambda: _identify(200_000, cost=0.2), id="identify-200000"),
    ],
)
async def test_a_run_over_a_backlog_says_the_time_its_whole_backlog_takes(
    temp_db: Database, run: object
) -> None:
    made = run()  # type: ignore[operator]
    every = 1 if made.left <= 20_000 else 10
    (done,) = await play([made], temp_db, minutes=24 * 60, every=every, before=ODD)
    assert done.left == 0, "played to its last file"
    assert _right(done) >= BAR
    _never_a_tenth(done)


@pytest.mark.parametrize(("videos", "pictures"), [(100, 100), (300, 100), (100, 1_000)])
async def test_the_pictures_after_a_runs_videos_are_never_priced_as_videos(
    temp_db: Database, videos: int, pictures: int
) -> None:
    run = _identify(videos + pictures, workers=2.0, cost=10.1, pictures=pictures, picture_cost=0.85)
    (done,) = await play([run], temp_db, minutes=60, every=0.25)
    whole = (videos * 10.1 + pictures * 0.85) / 2
    ranged = [(at, quick, slow) for at, _left, quick, slow, _why in done.said if slow is not None]
    for at, quick, slow in ranged:
        assert quick is not None
        low, high = time_left.window_of(quick, slow)
        assert low - 15 <= whole - at <= high + 15, (at, quick, slow, whole - at)
    if pictures < videos:
        assert ranged and ranged[0][0] <= 180
        assert all(slow <= 2.5 * (whole - at) for at, _quick, slow in ranged if whole - at > 600)
    if pictures > videos:
        assert all(at >= videos * 10.1 / 2 for at, _quick, _slow in ranged)


async def test_a_task_making_two_products_is_one_task_a_file_however_many_it_lacks(
    temp_db: Database,
) -> None:
    (run,) = await play(
        [_identify(20_000, also=("watermark_read", "watermarks", 0.25))],
        temp_db,
        minutes=24 * 60,
        before=ODD,
    )
    assert _right(run) >= BAR


async def test_three_runs_sharing_the_pool_each_say_their_own_time(temp_db: Database) -> None:
    runs = await play(
        [_identify(20_000, workers=2), _generate(20_000, workers=1), _meaning()],
        temp_db,
        minutes=24 * 60,
        before=ODD,
    )
    for run in runs[:2]:
        assert _right(run) >= BAR, run.family
        _never_a_tenth(run)


def _meaning() -> Backlog:
    return Backlog(
        Family.SEMANTIC,
        "semantic_page",
        "semantic_file",
        "semantic_describe",
        "meaning",
        5_000,
        2.0,
        1.0,
    )


async def test_a_folder_run_still_weighing_itself_says_it_is_calculating(
    temp_db: Database,
) -> None:
    (run,) = await play(
        [_identify(20_000, folders=True, weighing=True, kept_after=10**9)],
        temp_db,
        minutes=20,
        every=2,
    )
    assert run.said and all(
        quick is None and unknown == ESTIMATING_THE_COUNT
        for _at, _left, quick, _slow, unknown in run.said
    )


async def test_a_folder_run_states_a_range_once_its_kept_count_lands(temp_db: Database) -> None:
    (run,) = await play(
        [_identify(20_000, folders=True, weighing=True, kept_after=600)],
        temp_db,
        minutes=24 * 60,
        before=ODD,
    )
    early = [one for one in run.said if one[0] < 600]
    assert early and all(one[2] is None and one[4] == ESTIMATING_THE_COUNT for one in early)
    assert any(one[2] is not None for one in run.said), "not calculating for its whole life"
    assert _right(run) >= BAR


async def test_a_folder_run_with_its_count_kept_says_the_time_its_folders_take(
    temp_db: Database,
) -> None:
    (run,) = await play([_identify(20_000, folders=True)], temp_db, minutes=24 * 60)
    assert _right(run) >= BAR


async def test_a_run_beside_files_the_read_cannot_take_in_states_a_range(
    temp_db: Database,
) -> None:
    run = _identify(7_400, workers=6.0, cost=1.25, verdicts=1 / 3, unread=5_000)
    (done,) = await play([run], temp_db, minutes=30, every=0.5, before=ODD)
    assert done.left == 0, "played to its last file"
    going = [one for one in done.said if one[1] > 0]
    assert all(one[2] is not None or one[4] for one in going)
    late = [one for one in going if one[0] >= 2 * 60 + TICK]
    assert late and all(one[2] is not None for one in late), [one for one in late if not one[2]]
    assert _right(done) >= BAR
    for _at, _left, quick, slow, _unknown in late:
        assert (slow or 0) <= 300 or (slow or 0) <= 3 * (quick or 0), (quick, slow)


async def test_a_quick_whole_library_run_states_ranges_that_hold_its_figure_every_read(
    temp_db: Database,
) -> None:
    run = _identify(
        1_800, workers=6.0, cost=5.35, verdicts=0.8, also=("watermark_read", "watermarks", 1.0)
    )
    costly = (("face_scan", 3.0, 200), ("watermark_read", 3.0, 200))
    (done,) = await play([run], temp_db, minutes=30, every=1 / 6, before=costly)
    assert done.left == 0, "played to its last file"
    assert 5.0 < 1 / done.pace < 6.0, "about 5.4 tasks a second"
    assert _right(done) == 100


async def test_a_whole_run_says_calculating_until_the_library_is_counted(
    temp_db: Database,
) -> None:
    (run,) = await play([_identify(20_000, kept_after=600)], temp_db, minutes=20, before=ODD)
    early = [one for one in run.said if one[0] < 600]
    assert early and all(one[2] is None and one[4] == ESTIMATING_THE_COUNT for one in early)
    assert _right(run) >= BAR
