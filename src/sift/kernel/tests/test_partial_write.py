# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.partial_write import UNCHANGED, Unchanged

pytestmark = pytest.mark.unit


def test_the_sentinel_is_not_none() -> None:
    assert UNCHANGED is not None


def test_a_writer_can_tell_them_apart() -> None:
    assert isinstance(UNCHANGED, Unchanged)
    assert not isinstance(None, Unchanged)
    assert not isinstance("", Unchanged)


def test_there_is_one_of_them() -> None:
    assert Unchanged() is not UNCHANGED
    assert isinstance(Unchanged(), Unchanged)


def test_it_carries_nothing() -> None:
    with pytest.raises(AttributeError):
        UNCHANGED.anything = 1  # type: ignore[attr-defined]
