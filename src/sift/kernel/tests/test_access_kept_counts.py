# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a read may ask of the counts kept for a reader."""

from __future__ import annotations

import pytest

from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.db_two_texts import with_it_empty


def test_each_count_is_read_from_its_own_table() -> None:
    needs = {CountsOf.WALL: {"kind": "'tag'"}, CountsOf.PAIR: {"kind_a": "'tag'"}}
    read = {
        of: kept_counts(of, "permitted", reader=":viewer", **needs.get(of, {})) for of in CountsOf
    }
    assert {of: with_it_empty(text) for of, text in read.items()} == {
        CountsOf.LIBRARY: "viewer_stats",
        CountsOf.THING: "viewer_entity_counts",
        CountsOf.WALL: "viewer_wall_totals",
        CountsOf.PAIR: "viewer_pair_counts",
        CountsOf.PARTNERS: "viewer_partner_counts",
    }


def test_a_read_says_only_what_is_kept() -> None:
    with pytest.raises(RuntimeError, match="WALL keeps no concealed"):
        kept_counts(CountsOf.WALL, "concealed", reader=":viewer")
    with pytest.raises(RuntimeError, match="LIBRARY keeps no kind"):
        kept_counts(CountsOf.LIBRARY, *FILES, reader=":viewer", kind="'tag'")
    with pytest.raises(RuntimeError, match="once"):
        kept_counts(CountsOf.THING, *FILES, reader="?")
    with pytest.raises(RuntimeError, match="the kind the statement names"):
        kept_counts(CountsOf.WALL, "permitted", reader=":viewer", kind=":kind")
    with pytest.raises(RuntimeError, match="a kind the statement names"):
        kept_counts(CountsOf.PAIR, *FILES, reader=":viewer", kind_a=":kind")
