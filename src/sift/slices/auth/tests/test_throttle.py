# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.slices.auth.throttle import Tarpit, Throttle

pytestmark = pytest.mark.unit


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_a_key_locks_after_the_limit_and_releases_after_the_window() -> None:
    clock = Clock()
    throttle = Throttle(max_failures=3, lockout_seconds=60, clock=clock)

    assert not throttle.locked("kate")
    throttle.record_failure("kate")
    throttle.record_failure("kate")
    assert not throttle.locked("kate")
    throttle.record_failure("kate")
    assert throttle.locked("kate")

    clock.now += 59
    assert throttle.locked("kate")
    clock.now += 2
    assert not throttle.locked("kate")


def test_a_lapsed_lockout_starts_the_count_over() -> None:
    clock = Clock()
    throttle = Throttle(max_failures=3, lockout_seconds=60, clock=clock)

    for _ in range(3):
        throttle.record_failure("kate")
    assert throttle.locked("kate")

    clock.now += 61
    assert not throttle.locked("kate")

    throttle.record_failure("kate")
    assert not throttle.locked("kate")
    throttle.record_failure("kate")
    assert not throttle.locked("kate")
    throttle.record_failure("kate")
    assert throttle.locked("kate")


def test_a_success_clears_the_count() -> None:
    clock = Clock()
    throttle = Throttle(max_failures=3, lockout_seconds=60, clock=clock)
    throttle.record_failure("kate")
    throttle.record_failure("kate")
    throttle.record_success("kate")
    throttle.record_failure("kate")
    throttle.record_failure("kate")
    assert not throttle.locked("kate")


def test_keys_are_independent() -> None:
    throttle = Throttle(max_failures=1, lockout_seconds=60)
    throttle.record_failure("kate")
    assert throttle.locked("kate")
    assert not throttle.locked("sam")


def _tarpit(
    clock: Clock, *, grace: int = 2, cap: float = 8.0, forget: float = 900, max_keys: int = 4096
) -> Tarpit:
    return Tarpit(
        grace=grace,
        base_delay_seconds=1.0,
        max_delay_seconds=cap,
        forget_after_seconds=forget,
        max_keys=max_keys,
        clock=clock,
    )


def test_the_tarpit_is_silent_within_the_grace() -> None:
    tarpit = _tarpit(Clock(), grace=3)
    for _ in range(3):
        assert tarpit.delay("kate") == 0.0
        tarpit.record_failure("kate")
    assert tarpit.delay("kate") == 0.0


def test_the_tarpit_doubles_past_the_grace_and_caps() -> None:
    tarpit = _tarpit(Clock(), grace=2, cap=8.0)
    for _ in range(2):
        tarpit.record_failure("kate")
    expected = [1.0, 2.0, 4.0, 8.0, 8.0]
    seen = []
    for _ in expected:
        tarpit.record_failure("kate")
        seen.append(tarpit.delay("kate"))
    assert seen == expected


def test_reserve_counts_and_escalates_on_every_call() -> None:
    tarpit = _tarpit(Clock(), grace=2, cap=8.0)
    seen = [tarpit.reserve("kate") for _ in range(7)]
    assert seen == [0.0, 0.0, 1.0, 2.0, 4.0, 8.0, 8.0]
    assert tarpit.delay("kate") == 8.0
    tarpit.record_success("kate")
    assert tarpit.delay("kate") == 0.0


def test_a_success_clears_the_tarpit() -> None:
    tarpit = _tarpit(Clock())
    for _ in range(5):
        tarpit.record_failure("kate")
    assert tarpit.delay("kate") > 0
    tarpit.record_success("kate")
    assert tarpit.delay("kate") == 0.0


def test_a_quiet_period_forgets_the_tarpit() -> None:
    clock = Clock()
    tarpit = _tarpit(clock, grace=1, forget=60)
    for _ in range(4):
        tarpit.record_failure("kate")
    assert tarpit.delay("kate") > 0

    clock.now += 61
    assert tarpit.delay("kate") == 0.0
    tarpit.record_failure("kate")
    assert tarpit.delay("kate") == 0.0


def test_tarpit_keys_are_independent() -> None:
    tarpit = _tarpit(Clock(), grace=0)
    tarpit.record_failure("kate")
    assert tarpit.delay("kate") > 0
    assert tarpit.delay("sam") == 0.0


def test_the_map_is_capped_against_a_flood_of_distinct_names() -> None:
    tarpit = _tarpit(Clock(), grace=0, max_keys=8)
    for i in range(200):
        tarpit.record_failure(f"user{i}")
    assert len(tarpit._by_key) <= 8


def test_forgotten_runs_are_evicted_first_when_the_cap_is_reached() -> None:
    clock = Clock()
    tarpit = _tarpit(clock, grace=0, forget=60, max_keys=4)
    for i in range(4):
        tarpit.record_failure(f"old{i}")
    clock.now += 61
    tarpit.record_failure("fresh")
    assert "fresh" in tarpit._by_key
    assert len(tarpit._by_key) <= 4


def test_a_run_the_tarpit_has_forgotten_starts_again_from_nothing() -> None:
    clock = Clock()
    tarpit = _tarpit(clock, grace=1, forget=60)
    for _ in range(4):
        tarpit.reserve("kate")
    assert tarpit.reserve("kate") > 0

    clock.now += 61

    assert tarpit.reserve("kate") == 0
