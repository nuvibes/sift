# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.settings_registry import SettingError
from sift.slices.tasks.settings import _clock_time

pytestmark = [pytest.mark.unit]


@pytest.mark.parametrize("value", ["23:00", "00:00", "7:30", "23:59"])
def test_a_time_is_accepted_and_written_back_in_one_shape(value: str) -> None:
    stored = _clock_time(value)

    assert len(stored) == 5
    assert stored[2] == ":"


@pytest.mark.parametrize(
    "value",
    [
        "",
        "half past six",
        "24:00",
        "12:60",
        "12",
        "12:5",
        700,
        None,
        "-1:00",
        "\u00b2:00",
        "12:\u00b2\u00b2",
        "+1:00",
        " 1:00",
        "12: 5",
    ],
)
def test_something_that_is_not_a_time_is_refused(value: object) -> None:
    with pytest.raises(SettingError, match="expected a time"):
        _clock_time(value)
