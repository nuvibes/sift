# SPDX-License-Identifier: AGPL-3.0-or-later
"""The benchmark's time left, from how long each stage took in this device's last full run: it
falls as the run goes, a stage that overruns moves the end later by what it now owes. A device never
fully run counts down to the run's own limit."""

from __future__ import annotations

from sift.slices.performance import selftest_time
from sift.slices.performance.budget import DECODER, ENCODING, STORAGE, WHOLE_SECONDS, Budget

LAST_RUN = {"whole.encoding": 100.0, "whole.decoder": 20.0, "whole.storage": 50.0}


def _budget() -> tuple[Budget, list[float]]:
    now = [0.0]
    return Budget(WHOLE_SECONDS, started=0.0, clock=lambda: now[0]), now


def test_it_falls_with_the_clock_through_the_stages() -> None:
    budget, now = _budget()
    assert selftest_time.estimated_left(budget, LAST_RUN, kind="whole") is None, "before a stage"
    budget.stage(ENCODING)
    said = []
    for at in (0.0, 30.0, 60.0, 90.0):
        now[0] = at
        said.append(selftest_time.estimated_left(budget, LAST_RUN, kind="whole"))
    assert said == [170.0, 140.0, 110.0, 80.0]
    now[0] = 100.0
    budget.stage(DECODER)
    now[0] = 110.0
    assert selftest_time.estimated_left(budget, LAST_RUN, kind="whole") == 60.0


def test_a_stage_that_overruns_owes_nothing_more_of_itself() -> None:
    budget, now = _budget()
    budget.stage(ENCODING)
    now[0] = 400.0
    assert selftest_time.estimated_left(budget, LAST_RUN, kind="whole") == 70.0
    now[0] = 401.0
    budget.stage(DECODER)
    now[0] = 405.0
    assert selftest_time.estimated_left(budget, LAST_RUN, kind="whole") == 66.0


def test_nothing_is_said_where_this_device_has_no_length_for_the_stage() -> None:
    budget, _ = _budget()
    budget.stage(ENCODING)
    assert selftest_time.estimated_left(budget, {}, kind="whole") is None
    budget.stage(STORAGE)
    assert selftest_time.estimated_left(budget, {"whole.encoding": 9.0}, kind="whole") is None
    assert selftest_time.estimated_left(budget, LAST_RUN, kind="other") is None


def test_a_first_run_counts_down_to_its_limit_from_its_first_moment() -> None:
    budget, now = _budget()
    said = [selftest_time.left_or_limit(budget, {}, kind="whole")]
    now[0] = 30.0
    budget.stage(ENCODING)
    said.append(selftest_time.left_or_limit(budget, {}, kind="whole"))
    now[0] = 90.0
    budget.stage(DECODER)
    said.append(selftest_time.left_or_limit(budget, {"whole.encoding": 60.0}, kind="whole"))
    assert said == [WHOLE_SECONDS, 570.0, 510.0], "no full run is kept, whatever stages are"


def test_a_device_fully_run_before_keeps_its_own_estimate() -> None:
    budget, _ = _budget()
    lengths = {**LAST_RUN, "whole": 170.0}
    assert selftest_time.left_or_limit(budget, lengths, kind="whole") is None, "before a stage"
    budget.stage(ENCODING)
    assert selftest_time.left_or_limit(budget, lengths, kind="whole") == 170.0
