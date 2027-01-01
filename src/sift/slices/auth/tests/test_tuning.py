# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.slices.auth.tuning import DEFAULT_SESSION_DAYS, session_seconds_from

_A_DAY = 24 * 60 * 60


class TestHowLongASessionLives:
    def test_a_stored_number_is_days(self) -> None:
        assert session_seconds_from(3) == 3 * _A_DAY

    def test_a_numeric_string_is_read_rather_than_refused(self) -> None:
        assert session_seconds_from("3") == 3 * _A_DAY

    @pytest.mark.parametrize("stored", [None, "", "a while", object(), [7], {"days": 7}])
    def test_anything_unreadable_falls_back_to_the_shipped_answer(self, stored: object) -> None:
        assert session_seconds_from(stored) == DEFAULT_SESSION_DAYS * _A_DAY

    @pytest.mark.parametrize("stored", [0, -1, -365])
    def test_zero_and_below_still_leave_one_whole_day(self, stored: int) -> None:
        assert session_seconds_from(stored) == _A_DAY

    def test_the_default_is_a_week(self) -> None:
        assert DEFAULT_SESSION_DAYS == 7
