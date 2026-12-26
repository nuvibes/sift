# SPDX-License-Identifier: AGPL-3.0-or-later
"""A size reads the same from the server as from the client's `facts.ts` `size`."""

from __future__ import annotations

import pytest

from sift.kernel.sizes import megabytes, size_said

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("size", "said"),
    [
        (-1, "0 B"),
        (0, "0 B"),
        (999, "999 B"),
        (1_000, "1.0 kB"),
        (4_500, "4.5 kB"),
        (5_900_000, "5.9 MB"),
        (12_345_678, "12 MB"),
        (23_400_000_000, "23 GB"),
        (1_230_000_000_000, "1.2 TB"),
        (10**16, "10000 TB"),
    ],
)
def test_a_size_is_said_in_the_unit_that_keeps_it_short(size: int, said: str) -> None:
    assert size_said(size) == said


@pytest.mark.parametrize(("size", "said"), [(10_500_000, "11 MB"), (1_250_000_000, "1.3 GB")])
def test_a_half_rounds_up_as_the_client_rounds_it(size: int, said: str) -> None:
    assert size_said(size) == said


@pytest.mark.parametrize(
    ("size", "whole"), [(None, None), (0, 0), (10_500_000, 11), (209_715_200, 210)]
)
def test_a_number_alone_is_the_megabytes_the_screen_says(
    size: int | None, whole: int | None
) -> None:
    assert megabytes(size) == whole
    if size:
        assert size_said(size) == f"{whole} MB"
