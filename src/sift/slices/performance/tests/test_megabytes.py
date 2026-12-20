# SPDX-License-Identifier: AGPL-3.0-or-later
"""A download's note says the total the offer said, and never reads whole before it is."""

from __future__ import annotations

from sift.slices.performance.megabytes import megabytes_of


def test_the_total_is_the_nearest_megabyte_as_the_offer_says_it() -> None:
    assert megabytes_of(0, 1_200_600_000) == "0 MB of 1201 MB"
    assert megabytes_of(0, 1_200_400_000) == "0 MB of 1200 MB"
    assert megabytes_of(0, 1_200_500_000) == "0 MB of 1201 MB"


def test_what_is_here_is_cut_down_so_it_is_not_whole_early() -> None:
    assert megabytes_of(1_200_599_999, 1_200_600_000) == "1200 MB of 1201 MB"
