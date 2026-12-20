# SPDX-License-Identifier: AGPL-3.0-or-later
"""The names a stash-box gives a network or a creator's studio, read in time linear in their length."""

from __future__ import annotations

import pytest

from sift.slices.stash_boxes.reading import creator_studio, network_name, without_network_word
from sift.testing.linear import LINEAR_PASSES, passes_over

pytestmark = [pytest.mark.unit]


@pytest.mark.parametrize(
    ("name", "bracketed", "bare"),
    [
        ("Harbour Network", False, "Harbour "),
        ("Harbour (network) ", False, "Harbour "),
        ("Harbour (Network", False, "Harbour "),
        ("Harbour Network)", False, "Harbour"),
        ("Harbournetwork", False, "Harbour"),
        ("Harbour Network", True, "Harbour Network"),
        ("Harbour network)", True, "Harbour network)"),
        ("Harbour (NETWORK)", True, "Harbour "),
        ("Harbour", False, "Harbour"),
        ("Net", False, "Net"),
    ],
)
def test_the_network_word_comes_off_the_end_only(name: str, bracketed: bool, bare: str) -> None:
    assert without_network_word(name, bracketed=bracketed).strip() == bare.strip()


@pytest.mark.parametrize(
    ("name", "shaped"),
    [
        ("Sunsetter (Harbour)", ("Sunsetter", "Harbour")),
        ("Sun setter \t (Harbour)", ("Sun setter", "Harbour")),
        ("Sunsetter(Harbour)", None),
        ("Sunsetter (Harbour) x", None),
        ("Sunsetter (Har(bour))", None),
        (" (Harbour)", None),
        ("Sunsetter ()", None),
        ("Sunsetter", None),
    ],
)
def test_a_creator_studio_is_split_at_its_one_pair_of_brackets(
    name: str, shaped: tuple[str, str] | None
) -> None:
    assert creator_studio(name) == shaped


@pytest.mark.parametrize(
    "name",
    [
        "a" + " " * 131072 + "(" + "x" * 1024,
        "a" + " " * 131072,
        "(" + " " * 131072 + "network",
        " " * 131072 + "network)",
    ],
)
def test_a_name_built_to_be_slow_is_read_in_well_under_a_second(name: str) -> None:
    def read(text: str) -> None:
        creator_studio(text)
        network_name(text)
        without_network_word(text, bracketed=False)

    assert passes_over(read, name) < LINEAR_PASSES
