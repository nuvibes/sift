# SPDX-License-Identifier: AGPL-3.0-or-later
"""The SQLite this interpreter runs carries the write-ahead log reset fix.

Every SQLite from 3.7.0 to 3.51.2 can lose part of a committed transaction (see `db_engine`). The
suite runs on the interpreter a build ships, so an engine without the fix fails here, by name,
rather than reaching a library.
"""

from __future__ import annotations

import pytest

from sift.kernel.db_engine import carries_the_fix, running_version, why_not

pytestmark = pytest.mark.unit


def test_the_running_sqlite_carries_the_fix() -> None:
    version = running_version()
    assert carries_the_fix(version), why_not(version)


@pytest.mark.parametrize(
    ("version", "fixed"),
    [
        ((3, 6, 23), True),
        ((3, 7, 0), False),
        ((3, 44, 5), False),
        ((3, 44, 6), True),
        ((3, 45, 0), False),
        ((3, 50, 4), False),
        ((3, 50, 6), False),
        ((3, 50, 7), True),
        ((3, 51, 2), False),
        ((3, 51, 3), True),
        ((3, 52, 0), True),
        ((4, 0, 0), True),
    ],
)
def test_the_affected_range_is_read_as_published(
    version: tuple[int, int, int], fixed: bool
) -> None:
    assert carries_the_fix(version) is fixed
