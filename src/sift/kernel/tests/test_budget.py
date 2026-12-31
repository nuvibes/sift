# SPDX-License-Identifier: AGPL-3.0-or-later
"""Dividing the machine between the long passes, as pure arithmetic: a switched-on feature with
nothing to do must not hold a share of the machine idle overnight."""

from __future__ import annotations

from collections.abc import Mapping
from itertools import product
from typing import Any

import pytest

from sift.kernel import budget
from sift.kernel.budget import (
    CEILING,
    OFF,
    PRIORITY,
    ROWS,
    SHARE,
    STEP_BACK_SHARE,
    WHOLE_DEVICE,
    Placed,
    processor_rate,
    stepped_workers,
    tool_threads,
)

FACES = "face_scan"
DESCRIBE = "semantic_describe"
SCAN = "scan"

#: Eight workers: recognition and describing entitled to half each, scanning to a quarter.
EIGHT = {FACES: 4, DESCRIBE: 4, SCAN: 2}


def divide(*, waited_on: frozenset[str] | set[str] = frozenset(), **asked: Any) -> dict[str, int]:
    """The division's caps as the pool takes them: none for a kind that is waited on."""
    placed = budget.divide(waited_on=waited_on, **asked)
    return {kind: one.places for kind, one in placed.items() if kind not in waited_on}


def test_one_pass_with_work_gets_the_whole_machine() -> None:
    """The one pass with work gets the whole machine, not its quarter."""
    allowed = divide(workers=8, entitlements=EIGHT, busy={FACES: 12})

    assert allowed[FACES] == 8


def test_two_passes_with_work_get_their_shares() -> None:
    allowed = divide(workers=8, entitlements=EIGHT, busy={FACES: 12, DESCRIBE: 30})

    assert allowed[FACES] == 4
    assert allowed[DESCRIBE] == 4


def test_three_passes_with_work_never_ask_for_more_than_there_is() -> None:
    allowed = divide(workers=8, entitlements=EIGHT, busy={FACES: 5, DESCRIBE: 5, SCAN: 5})

    assert allowed[FACES] + allowed[DESCRIBE] + allowed[SCAN] <= 8


def test_a_share_comes_back_when_its_owner_has_work_again() -> None:
    """A share comes back when its owner has work again."""
    had_it_all = divide(workers=8, entitlements=EIGHT, busy={DESCRIBE: 30})
    faces_arrive = divide(workers=8, entitlements=EIGHT, busy={DESCRIBE: 30, FACES: 1})

    assert had_it_all[DESCRIBE] == 8
    assert faces_arrive[DESCRIBE] < had_it_all[DESCRIBE]


def test_a_pass_with_nothing_to_do_is_not_left_unable_to_start() -> None:
    """An idle claimant keeps a real cap: a cap is not a reservation, and zero would leave the first
    arriving job waiting for the next reconfigure."""
    allowed = divide(workers=8, entitlements=EIGHT, busy={FACES: 12})

    assert allowed[DESCRIBE] >= 1
    assert allowed[SCAN] >= 1


def test_nothing_anywhere_has_work() -> None:
    """Nothing anywhere has work: the empty case, where a slip divides by zero."""
    allowed = divide(workers=8, entitlements=EIGHT, busy={})

    assert allowed == {FACES: 8, DESCRIBE: 8, SCAN: 8}


def test_an_entitlement_of_zero_stays_zero() -> None:
    """An entitlement of zero (recognition outside its hours) stays zero."""
    allowed = divide(workers=8, entitlements={**EIGHT, FACES: 0}, busy={FACES: 99, DESCRIBE: 4})

    assert allowed[FACES] == 0


def test_a_paused_pass_does_not_take_a_share_from_the_others() -> None:
    """A paused pass does not squeeze the others."""
    paused = divide(workers=8, entitlements={**EIGHT, FACES: 0}, busy={FACES: 99, DESCRIBE: 30})

    assert paused[DESCRIBE] == 8


def test_a_share_that_would_round_to_nothing_is_still_one() -> None:
    """A share never rounds to nothing, or a library sits unfinished."""
    allowed = divide(workers=2, entitlements={FACES: 8, DESCRIBE: 1}, busy={FACES: 1, DESCRIBE: 1})

    assert allowed[DESCRIBE] == 1


def test_no_workers_means_nothing_runs() -> None:
    assert divide(workers=0, entitlements=EIGHT, busy={FACES: 1}) == {
        FACES: 0,
        DESCRIBE: 0,
        SCAN: 0,
    }


@pytest.mark.parametrize("workers", [1, 2, 3, 4, 8, 16, 64])
def test_no_allowance_ever_exceeds_the_workers(workers: int) -> None:
    """No allowance exceeds the workers."""
    entitlements = {FACES: workers, DESCRIBE: workers, SCAN: max(1, workers // 4)}

    allowed = divide(workers=workers, entitlements=entitlements, busy={FACES: 1, DESCRIBE: 1})

    assert all(value <= workers for value in allowed.values())


# --- a number an admin typed is a limit, not an entitlement: only a SHARE is redistributed


def test_a_fixed_kind_alone_on_the_machine_gets_its_number_and_no_more() -> None:
    """A fixed kind alone on the machine gets its number and no more."""
    allowed = divide(workers=12, entitlements={**EIGHT, SCAN: 1}, busy={SCAN: 7}, fixed={SCAN})

    assert allowed[SCAN] == 1


def test_the_same_kind_as_a_share_still_takes_the_idle_machine() -> None:
    """The same kind as a share takes the idle machine, which keeps an import alone fast."""
    allowed = divide(workers=12, entitlements={**EIGHT, SCAN: 1}, busy={SCAN: 7})

    assert allowed[SCAN] == 12


def test_a_fixed_kind_is_not_cut_when_everything_competes() -> None:
    """An exact number holds while the machine is busy too."""
    allowed = divide(
        workers=8,
        entitlements={**EIGHT, FACES: 2},
        busy={FACES: 80, DESCRIBE: 30, SCAN: 5},
        fixed={FACES},
    )

    assert allowed[FACES] == 2


def test_the_shares_divide_what_the_fixed_kinds_with_work_leave() -> None:
    """The shares divide what the fixed kinds with work leave, so the screen's numbers add up."""
    allowed = divide(workers=8, entitlements=EIGHT, busy={SCAN: 3, FACES: 9}, fixed={SCAN})

    assert allowed == {FACES: 6, DESCRIBE: 3, SCAN: 2}


def test_an_idle_fixed_kind_reserves_nothing() -> None:
    """An idle fixed kind reserves nothing."""
    allowed = divide(workers=8, entitlements=EIGHT, busy={FACES: 9}, fixed={SCAN})

    assert allowed[FACES] == 8
    assert allowed[SCAN] == 2


def test_a_fixed_number_above_the_pool_is_the_pool() -> None:
    allowed = divide(workers=4, entitlements={FACES: 64}, busy={FACES: 1}, fixed={FACES})

    assert allowed[FACES] == 4


def test_a_fixed_zero_still_means_stop() -> None:
    allowed = divide(workers=8, entitlements={**EIGHT, FACES: 0}, busy={FACES: 9}, fixed={FACES})

    assert allowed[FACES] == 0


# --- work a person is waiting on: a first import's thumbnails must not wait behind every probe

PROBE = "probe"
THUMBNAIL = "thumbnail"


def test_work_a_person_waits_on_makes_room_and_is_never_capped() -> None:
    entitled = {PROBE: 4, THUMBNAIL: 4}

    alone = divide(workers=8, entitlements=entitled, busy={PROBE: 200}, waited_on={THUMBNAIL})
    waiting = divide(
        workers=8, entitlements=entitled, busy={PROBE: 200, THUMBNAIL: 3}, waited_on={THUMBNAIL}
    )

    assert alone == {PROBE: 8}
    assert waiting == {PROBE: 4}


# --- the background's rows divide what the others leave

IDENTIFY = "identify_file"
BESIDE = "semantic_describe_beside"
FINGERPRINT = "fingerprint_file"
COMPRESS = "compress"

#: Eighteen workers, recognition at half of them and everything else at its default.
EIGHTEEN = {
    FACES: 9,
    IDENTIFY: 9,
    DESCRIBE: 9,
    BESIDE: 9,
    PROBE: 9,
    THUMBNAIL: 9,
    FINGERPRINT: 9,
    SCAN: 4,
    COMPRESS: 9,
}
MANY = 1000
ARRIVING = {IDENTIFY: MANY, SCAN: MANY, PROBE: MANY, THUMBNAIL: MANY, FINGERPRINT: MANY}


def _of_eighteen(
    busy: Mapping[str, int],
    background: Mapping[str, int],
    entitled: Mapping[str, int] = EIGHTEEN,
) -> dict[str, int]:
    return divide(
        workers=18,
        entitlements=entitled,
        busy=busy,
        background=background,
        waited_on={THUMBNAIL},
    )


@pytest.mark.parametrize(
    ("busy", "identify", "others"),
    [
        ({IDENTIFY: MANY}, 18, {}),
        # The thumbnails, never capped, have the four places the caps leave.
        (ARRIVING, 4, {PROBE: 4, FINGERPRINT: 4, SCAN: 2}),
        ({**ARRIVING, FACES: MANY}, 4, {FACES: 4, PROBE: 3, FINGERPRINT: 3, SCAN: 1}),
        (
            {**ARRIVING, FACES: MANY, COMPRESS: MANY},
            3,
            {FACES: 3, PROBE: 3, FINGERPRINT: 3, SCAN: 1, COMPRESS: 2},
        ),
    ],
    ids=["alone", "an import", "with faces", "with compressing"],
)
def test_background_work_takes_no_room_from_better_work(
    busy: dict[str, int], identify: int, others: dict[str, int]
) -> None:
    allowed = _of_eighteen(busy, {BESIDE: MANY})

    assert allowed == {**_of_eighteen(busy, {}), BESIDE: 1}
    assert allowed[IDENTIFY] == identify
    assert {kind: allowed[kind] for kind in others} == others


@pytest.mark.parametrize("workers", [16, 17, 18, 23, 64])
def test_no_place_is_lost_to_rounding(workers: int) -> None:
    shares = {PROBE: 9, FINGERPRINT: 9, IDENTIFY: 5, SCAN: 4, COMPRESS: 2}
    allowed = divide(workers=workers, entitlements=shares, busy=dict.fromkeys(shares, MANY))

    assert sum(allowed.values()) == workers


def test_a_place_two_shares_tie_for_goes_to_the_longer_queue() -> None:
    allowed = divide(workers=5, entitlements=EIGHT, busy={FACES: 12, DESCRIBE: 30})

    assert allowed[FACES] == 2 and allowed[DESCRIBE] == 3


def test_room_a_kind_has_no_rows_for_goes_to_one_that_has() -> None:
    allowed = divide(workers=18, entitlements=EIGHTEEN, busy={IDENTIFY: MANY, SCAN: 1, PROBE: 3})

    assert allowed[IDENTIFY] == 14
    # A cap is not a reservation: rows that arrive before the next division find their share.
    assert allowed[SCAN] == 4 and allowed[PROBE] == 8


def test_background_work_has_what_better_work_leaves() -> None:
    assert _of_eighteen({IDENTIFY: 2, SCAN: 1}, {BESIDE: MANY})[BESIDE] == 15
    # Two background kinds divide it by their shares.
    shared = _of_eighteen({IDENTIFY: 2, SCAN: 1}, {BESIDE: MANY, FINGERPRINT: MANY})
    assert shared[BESIDE] + shared[FINGERPRINT] == 15
    assert _of_eighteen({}, {BESIDE: MANY})[BESIDE] == 18


def test_room_made_for_a_waiting_thumbnail_is_not_given_to_the_background() -> None:
    assert _of_eighteen({THUMBNAIL: 1}, {BESIDE: MANY})[BESIDE] == 9


def test_a_kind_with_better_and_background_rows_keeps_its_better_cap() -> None:
    better = _of_eighteen(ARRIVING, {})
    both = _of_eighteen(ARRIVING, {IDENTIFY: MANY, BESIDE: MANY})

    assert both[IDENTIFY] == better[IDENTIFY]
    # Its background rows ask in the background alone.
    few = _of_eighteen({**ARRIVING, IDENTIFY: 1}, {IDENTIFY: MANY})
    assert few[PROBE] == _of_eighteen({**ARRIVING, IDENTIFY: 1}, {})[PROBE]


def test_a_stopped_kind_stays_stopped_and_takes_nothing_in_the_background() -> None:
    stopped = _of_eighteen({}, {BESIDE: MANY, FINGERPRINT: MANY}, {**EIGHTEEN, BESIDE: 0})

    assert stopped[BESIDE] == 0
    assert stopped[FINGERPRINT] == 18


def test_a_typed_limit_holds_in_the_background_and_takes_what_it_runs() -> None:
    allowed = divide(
        workers=18,
        entitlements={**EIGHTEEN, FACES: 5},
        busy={},
        background={FACES: MANY, BESIDE: MANY},
        fixed={FACES},
    )

    assert allowed[FACES] == 5 and allowed[BESIDE] == 13
    one_row = divide(
        workers=18,
        entitlements={**EIGHTEEN, FACES: 5},
        busy={FACES: 1, IDENTIFY: MANY},
        fixed={FACES},
    )
    assert one_row[FACES] == 5 and one_row[IDENTIFY] == 17


def test_better_work_never_has_less_than_a_plain_share_of_every_kind_waiting() -> None:
    """The floor: a kind's part of its share against every kind with a row, rounded down, whatever
    the rows and their urgency."""
    kinds = (IDENTIFY, PROBE, THUMBNAIL, SCAN, FACES)
    for workers, share, rows in product((1, 5, 18), (1, 4, 9), product((0, 1, 7, MANY), repeat=5)):
        entitled = {kind: EIGHTEEN[kind] for kind in kinds} | {IDENTIFY: share, FACES: 3}
        busy = dict(zip(kinds, rows, strict=True))
        allowed = divide(
            workers=workers,
            entitlements=entitled,
            busy=busy,
            background={BESIDE: MANY},
            fixed={FACES},
            waited_on={THUMBNAIL},
        )
        left = max(1, workers - (min(3, workers) if busy[FACES] else 0))
        for kind in (IDENTIFY, PROBE, SCAN):
            against = sum(
                entitled[one] for one in kinds if one != FACES and (busy[one] or one == kind)
            )
            assert allowed[kind] >= max(1, left * entitled[kind] // against), (workers, busy)
        assert allowed[FACES] == min(3, workers)


# --- the step back: a share of the device


def test_twelve_workers_at_a_quarter_are_three() -> None:
    assert STEP_BACK_SHARE == 25
    assert stepped_workers(12, STEP_BACK_SHARE) == 3


@pytest.mark.parametrize(
    ("full", "percent", "stepped"),
    [(1, 25, 1), (2, 25, 1), (4, 25, 1), (5, 25, 2), (8, 25, 2), (12, 50, 6), (12, 100, 12)],
)
def test_the_share_of_the_workers_is_rounded_up_and_never_below_one(
    full: int, percent: int, stepped: int
) -> None:
    assert stepped_workers(full, percent) == stepped


def test_a_pool_of_one_never_steps_back() -> None:
    assert stepped_workers(1, STEP_BACK_SHARE) == 1
    assert stepped_workers(1, 10) == 1


def test_a_share_out_of_range_is_held_to_the_device() -> None:
    assert stepped_workers(12, 0) == 1
    assert stepped_workers(12, 400) == 12


def test_each_tool_gets_its_part_of_the_share_of_the_cores() -> None:
    # A quarter of twenty-four is six, shared by three.
    assert tool_threads(24, running=3, percent=STEP_BACK_SHARE) == 2
    # The whole device is the cores over the workers.
    assert tool_threads(24, running=12, percent=WHOLE_DEVICE) == 2
    assert tool_threads(24, running=4, percent=WHOLE_DEVICE) == 6
    # Never below one, however small the share or many the workers.
    assert tool_threads(4, running=8, percent=10) == 1


@pytest.mark.parametrize("cores", [1, 2, 4, 8, 12, 16, 24, 32, 64])
@pytest.mark.parametrize("full", [1, 2, 3, 6, 8, 12, 23, 48])
def test_the_workers_threads_together_stay_inside_the_share(cores: int, full: int) -> None:
    workers = stepped_workers(full, STEP_BACK_SHARE)
    usable = max(1, cores * STEP_BACK_SHARE // WHOLE_DEVICE)
    threads = tool_threads(cores, running=workers, percent=STEP_BACK_SHARE)
    # One thread each is the floor; the processor rate holds each tool to its part.
    assert workers * threads <= max(usable, workers)


def test_the_processor_rate_is_the_threads_part_of_the_machine() -> None:
    assert processor_rate(2, 24) == 833
    assert processor_rate(24, 24) == 10_000
    assert processor_rate(48, 24) == 10_000
    assert processor_rate(1, 100_000) == 1


def test_background_work_computes_one_piece_at_a_time_on_a_share_of_the_device() -> None:
    assert budget.turns(STEP_BACK_SHARE) == 1
    assert budget.turns(WHOLE_DEVICE) is None


def test_the_children_together_have_the_share_less_what_sift_uses_itself() -> None:
    # A quarter of twenty-four cores is six, and Sift's own process has two of them.
    assert budget.together_rate(24, percent=25, own=2.0) == round(4 * 10_000 / 24)
    assert budget.together_rate(24, percent=25, own=50.0) == round(10_000 / 24), "one core, always"
    assert budget.together_rate(1, percent=25, own=0.0) == 10_000
    assert budget.together_rate(24, percent=WHOLE_DEVICE, own=2.0) is None


# --- the division by what the last minutes measured

SPRITE = "sprite"
NO_WAIT = budget.Pace(1.0, 0.0, budget.WRITER)


def _measured(paces: Mapping[str, budget.Pace], **asked: Any) -> dict[str, Placed]:
    return budget.divide(
        **{
            "workers": 18,
            "entitlements": EIGHTEEN,
            "busy": {IDENTIFY: MANY, PROBE: MANY},
            "paces": paces,
            **asked,
        }
    )


def test_a_place_goes_where_the_next_worker_adds_the_most() -> None:
    """By hand, two equal shares and four places: the worths are 9/n for identify and
    9/n/(1 + n/2) for the read, so 9, 6, 4.5, 3 beat the read's second at 2.25."""
    placed = _measured({PROBE: budget.Pace(1.0, 0.5, budget.STORAGE)}, workers=4)

    assert (placed[IDENTIFY].places, placed[PROBE].places) == (3, 1)
    assert placed[PROBE].reason == budget.STORAGE and placed[IDENTIFY].reason == budget.PACE


def test_a_kind_of_long_jobs_has_the_workers_to_keep_up_with_one_of_short_jobs() -> None:
    placed = _measured({IDENTIFY: budget.Pace(2.0, 0.0, budget.WRITER), PROBE: NO_WAIT})

    assert (placed[IDENTIFY].places, placed[PROBE].places) == (12, 6)


def test_a_kind_somebody_waits_on_is_not_held_back_to_the_others_pace() -> None:
    cheap = {THUMBNAIL: budget.Pace(0.25, 0.0, budget.WRITER), IDENTIFY: NO_WAIT}
    placed = _measured(cheap, busy={THUMBNAIL: MANY, IDENTIFY: MANY}, waited_on={THUMBNAIL})

    assert placed[THUMBNAIL].taken == placed[IDENTIFY].taken == 9


def test_every_measured_kind_has_a_first_place_before_another_has_its_second() -> None:
    slow = {kind: budget.Pace(4.0, 0.0, budget.WRITER) for kind in (IDENTIFY, PROBE)}
    placed = _measured({**slow, SCAN: budget.Pace(0.25, 9.0, budget.STORAGE)}, busy=ARRIVING)

    assert placed[SCAN].taken == 1


@pytest.mark.parametrize("on", [budget.STORAGE, budget.MODEL, budget.WRITER])
def test_the_more_a_kind_waits_the_fewer_places_it_has_and_it_says_on_what(on: str) -> None:
    had = [
        _measured({PROBE: budget.Pace(1.0, each, on), IDENTIFY: NO_WAIT})[PROBE]
        for each in (0.0, 0.05, 0.4, 5.0)
    ]

    assert [one.places for one in had] == sorted({one.places for one in had}, reverse=True)
    assert had[0].places == 9 and had[0].reason == budget.PACE
    assert {one.reason for one in had[1:]} == {on}


def test_a_kind_alone_has_every_worker_however_it_waits_and_shares_them_with_the_next() -> None:
    paces = {IDENTIFY: budget.Pace(1.0, 5.0, budget.MODEL), PROBE: NO_WAIT}

    alone = _measured(paces, busy={IDENTIFY: MANY})[IDENTIFY]
    assert (alone.places, alone.reason) == (18, budget.WORKERS)
    both = _measured(paces)
    assert both[IDENTIFY].places + both[PROBE].places == 18 and both[PROBE].places > 9


def test_measured_background_work_has_a_worker_of_its_own() -> None:
    """The claim takes better rows first, so the place has to be left empty of them."""
    placed = _measured(
        {IDENTIFY: NO_WAIT}, busy=ARRIVING, background={BESIDE: MANY}, waited_on={THUMBNAIL}
    )

    assert (placed[BESIDE].places, placed[BESIDE].taken) == (1, 1)
    assert placed[BESIDE].reason == PRIORITY
    assert sum(placed[kind].taken for kind in ARRIVING) == 17
    # One worker is not split.
    single = _measured({IDENTIFY: NO_WAIT}, workers=1, background={BESIDE: MANY})
    assert single[IDENTIFY].taken + single[PROBE].taken == 1 and single[BESIDE].taken == 0


def test_a_ceiling_holds_whatever_the_others_leave_and_its_room_is_theirs() -> None:
    held = _measured({IDENTIFY: NO_WAIT}, ceilings={IDENTIFY: 2})
    assert held[IDENTIFY] == Placed(places=2, taken=2, ceiling=2, reason=CEILING)
    assert held[PROBE].places == 16
    alone = _measured({}, ceilings={IDENTIFY: 2}, busy={IDENTIFY: MANY})
    assert alone[IDENTIFY].places == 2
    # Above the pool it is the pool.
    assert _measured({}, ceilings={IDENTIFY: 40})[IDENTIFY].ceiling == 18


def test_a_kind_says_when_it_is_off_out_of_rows_or_on_its_share_alone() -> None:
    placed = _measured({}, entitlements={**EIGHTEEN, SCAN: 0}, busy={IDENTIFY: MANY, PROBE: MANY})

    assert placed[SCAN] == Placed(0, 0, None, OFF)
    assert (placed[COMPRESS].reason, placed[COMPRESS].taken) == (ROWS, 0)
    assert placed[IDENTIFY].reason == SHARE


def test_what_the_rows_take_never_adds_up_past_the_pool() -> None:
    kinds = (IDENTIFY, PROBE, THUMBNAIL, FACES)
    eaches = (0.0, 0.3, 9.0)
    for workers, each, rows in product((1, 5, 18), eaches, product((0, 1, 7, MANY), repeat=4)):
        placed = budget.divide(
            workers=workers,
            entitlements=EIGHTEEN,
            busy=dict(zip(kinds, rows, strict=True)),
            background={BESIDE: MANY, SCAN: 3, FACES: 2},
            fixed={FACES},
            waited_on={THUMBNAIL},
            ceilings={PROBE: 3},
            paces={IDENTIFY: budget.Pace(1.0, each, budget.MODEL), SCAN: NO_WAIT},
        )
        assert sum(one.taken for one in placed.values()) <= workers, (workers, each, rows)
        assert all(one.places <= workers for one in placed.values())
        assert placed[PROBE].places <= 3
