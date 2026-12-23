# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a read may ask of the counts kept for a reader."""

from __future__ import annotations

import pytest

from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts


def test_each_count_is_read_from_its_own_table() -> None:
    assert {of: kept_counts(of, "permitted", reader=":viewer") for of in CountsOf} == {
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
