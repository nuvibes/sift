# SPDX-License-Identifier: AGPL-3.0-or-later
"""A count joins the viewer's own row only where its filter or seek reads it: the row adds no
file to a count, and joining it costs one lookup for every file counted."""

from __future__ import annotations

from sift.kernel.access.repository.assets import (
    DRIVE_VERDICT,
    assets_count_query,
    assets_reach_query,
)

_MINE = "asset_user_state mine"


def test_a_count_of_the_words_joins_no_row_of_the_viewers_own() -> None:
    for counted in (
        assets_count_query("\n1"),
        assets_count_query("\n1", DRIVE_VERDICT),
        assets_count_query("\n1", theirs=True),
        assets_reach_query("\n1"),
    ):
        assert _MINE not in counted


def test_a_count_seeking_in_the_viewers_own_order_keeps_their_row() -> None:
    seek = "\n(mine.rating < :after_key)"
    assert _MINE in assets_count_query(seek) and _MINE in assets_count_query(seek, theirs=True)
