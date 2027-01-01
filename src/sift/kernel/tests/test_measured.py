# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterator

import pytest

from sift.kernel import measured


@pytest.fixture(autouse=True)
def _none_left() -> Iterator[None]:
    measured.install({})
    yield
    measured.install({})


def test_a_new_set_replaces_the_one_before_whole() -> None:
    assert measured.install({"a": 4, "b": 2})
    assert not measured.install({"b": 2, "a": 4}), "nothing moved"
    assert measured.install({"a": 5})
    assert (measured.number("a"), measured.number("b")) == (5, None)


def test_a_zero_is_no_number() -> None:
    assert not measured.install({"a": 0, "b": -1})
    assert measured.number("a") is None
