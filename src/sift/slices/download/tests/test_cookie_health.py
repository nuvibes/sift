# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.slices.download.sources import cookie_health
from sift.slices.download.sources.cookie_health import _Health


@pytest.fixture(autouse=True)
def _clean_switches() -> None:
    cookie_health.reset()


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("www.reddit.com", "reddit"),
        ("old.reddit.com", "reddit"),
        ("v.redd.it", "reddit"),
        ("redd.it", "reddit"),
        (".reddit.com", "reddit"),
        ("REDDIT.COM", "reddit"),
        ("example.com", None),
        ("notreddit.com", None),
        (None, None),
        ("", None),
    ],
)
def test_the_site_a_hostname_belongs_to(host: str | None, expected: str | None) -> None:
    assert cookie_health.site_key(host) == expected


def test_a_fresh_health_starts_clean() -> None:
    health = _Health()
    assert health.fails == 0
    assert health.tripped is False


def test_an_unwatched_host_may_always_send_cookies() -> None:
    assert cookie_health.should_use_cookies("example.com") is True
    for _ in range(10):
        cookie_health.record_auth_failure("example.com")
    assert cookie_health.should_use_cookies("example.com") is True


def test_three_consecutive_failures_trip_the_switch() -> None:
    assert cookie_health.should_use_cookies("www.reddit.com") is True
    cookie_health.record_auth_failure("www.reddit.com")
    cookie_health.record_auth_failure("old.reddit.com")
    assert cookie_health.should_use_cookies("www.reddit.com") is True
    cookie_health.record_auth_failure("v.redd.it")
    assert cookie_health.should_use_cookies("www.reddit.com") is False


def test_a_success_before_the_third_failure_clears_the_streak() -> None:
    cookie_health.record_auth_failure("reddit.com")
    cookie_health.record_auth_failure("reddit.com")
    cookie_health.record_ok("reddit.com")
    cookie_health.record_auth_failure("reddit.com")
    cookie_health.record_auth_failure("reddit.com")
    assert cookie_health.should_use_cookies("reddit.com") is True


def test_a_tripped_switch_stays_tripped_and_a_late_success_does_not_lift_it() -> None:
    for _ in range(3):
        cookie_health.record_auth_failure("reddit.com")
    assert cookie_health.should_use_cookies("reddit.com") is False
    cookie_health.record_ok("reddit.com")
    assert cookie_health.should_use_cookies("reddit.com") is False


def test_record_ok_and_failure_ignore_an_unwatched_host() -> None:
    cookie_health.record_ok("example.com")
    cookie_health.record_auth_failure("example.com")
    assert cookie_health.should_use_cookies("example.com") is True


def test_reset_clears_a_tripped_switch() -> None:
    for _ in range(3):
        cookie_health.record_auth_failure("reddit.com")
    assert cookie_health.should_use_cookies("reddit.com") is False
    cookie_health.reset()
    assert cookie_health.should_use_cookies("reddit.com") is True


def test_a_site_sift_does_not_recognize_has_no_health_to_report() -> None:
    assert cookie_health.status_for("example.com") is None
    assert cookie_health.status_for(None) is None


def test_a_recognized_site_reports_its_health_both_ways() -> None:
    assert cookie_health.status_for("www.reddit.com") == cookie_health.SAVED
    for _ in range(3):
        cookie_health.record_auth_failure("www.reddit.com")
    assert cookie_health.status_for("v.redd.it") == cookie_health.NEEDS_COOKIES


def test_a_site_sift_does_not_recognize_clears_nothing_and_does_not_raise() -> None:
    cookie_health.clear_for_site("Something Made Up")


def test_a_jar_whose_last_date_is_near_is_shown_as_ending_soon() -> None:
    now = 1_700_000_000
    assert cookie_health.state_of(None, now + 60, now) == cookie_health.STATE_ENDING_SOON
    assert cookie_health.state_of(None, now, now) == cookie_health.STATE_EXPIRED
    far = now + cookie_health.ENDING_SOON_SECONDS + 1
    assert cookie_health.state_of(None, far, now) == cookie_health.STATE_SAVED
