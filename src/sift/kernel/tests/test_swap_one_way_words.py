# SPDX-License-Identifier: AGPL-3.0-or-later
"""A swap one way says which way its files went from this side's own record, whatever its role."""

from __future__ import annotations

import pytest

from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.access.sentences_swaps import swap_ended


@pytest.mark.parametrize(
    ("role", "only", "said", "not_said"),
    [
        ("host", "receive", "2 files received", "sent"),
        ("guest", "send", "2 files sent", "received"),
        ("host", "send", "2 files sent", "received"),
        ("guest", "receive", "2 files received", "sent"),
    ],
)
def test_a_one_way_swap_says_the_way_its_own_side_recorded(
    role: str, only: str, said: str, not_said: str
) -> None:
    text = text_of(swap_ended({"role": role, "reason": "done", "files": 2, "only": only}))
    assert said in text and not_said not in text


@pytest.mark.parametrize(("role", "said"), [("host", "sent"), ("guest", "received")])
def test_a_way_this_build_has_no_word_for_falls_back_to_the_role(role: str, said: str) -> None:
    text = text_of(swap_ended({"role": role, "reason": "done", "files": 2, "only": "both"}))
    assert f"2 files {said}" in text
