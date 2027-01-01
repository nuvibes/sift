# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re

import pytest

from sift.kernel.access.repository.assets import (
    _CONDITIONS,
    _ORDER_TAILS,
    _ORDERING,
    _PAGE_TAIL,
    _TOTAL_COLUMN,
    _VISIBLE_ASSETS_HEAD,
    DRIVE_LIBRARY,
    DRIVE_VERDICT,
    assets_count_query,
    assets_query,
    drive_for,
)

pytestmark = pytest.mark.unit

_NOTHING_FILTERED = "\n1"


def test_the_page_carries_neither_thing_that_makes_it_walk_the_library() -> None:
    for sort in _ORDER_TAILS:
        page = assets_query(sort, _NOTHING_FILTERED, arranged=False, counted=False)
        assert "COUNT(*) OVER ()" not in page, f"the {sort} page still computes a running total"
        order_by = page[page.rindex("ORDER BY") :]
        assert "CASE" not in order_by, (
            f"a CASE in the {sort} sort keys keeps the page off its index"
        )
    newest = assets_query("newest", _NOTHING_FILTERED, arranged=False, counted=False)
    assert re.search(r"a\.added_at DESC,\s*a\.id DESC", newest[newest.rindex("ORDER BY") :])


def _without_comments(statement: str) -> str:
    return "\n".join(line for line in statement.splitlines() if not line.strip().startswith("--"))


def test_the_two_walks_are_one_statement() -> None:
    spellings = {
        DRIVE_LIBRARY: (
            "FROM assets a\n  CROSS JOIN viewer_assets v ON v.asset_id = a.id AND v.user_id = :viewer"
        ),
        DRIVE_VERDICT: (
            "FROM viewer_assets v\n  CROSS JOIN assets a ON a.id = v.asset_id AND v.user_id = :viewer"
        ),
    }
    for sort in _ORDER_TAILS:
        forms = {}
        for drive, spelling in spellings.items():
            text = _without_comments(
                assets_query(sort, _NOTHING_FILTERED, arranged=False, counted=False, drive=drive)
            )
            assert text.count(spelling) == 1, f"the {drive} form of {sort} lost its join"
            forms[drive] = text.replace(spelling, "<join>")
        assert forms[DRIVE_LIBRARY] == forms[DRIVE_VERDICT], f"the two walks differ for {sort}"


def test_the_walk_is_chosen_from_how_much_the_user_may_see() -> None:
    assert drive_for(65_000, 65_000) == DRIVE_LIBRARY
    assert drive_for(2_000_000, 2_000_000) == DRIVE_LIBRARY
    assert drive_for(165, 65_000) == DRIVE_VERDICT
    assert drive_for(3, 2_000_000) == DRIVE_VERDICT
    assert drive_for(1_274, 65_000) == DRIVE_VERDICT
    assert drive_for(1_275, 65_000) == DRIVE_LIBRARY
    assert drive_for(0, 0) == DRIVE_VERDICT


def test_the_count_asks_the_same_question_as_the_page() -> None:
    count = assets_count_query(_NOTHING_FILTERED)

    assert count.count(_CONDITIONS) == 1, "the count no longer carries the concealment rules"
    assert _NOTHING_FILTERED in count, "the count no longer carries the filter the page was given"
    assert _ORDERING not in count, "the count is sorting a set it only has to size"
    assert _PAGE_TAIL not in count, "the count is being asked for one page of itself"
    assert "COUNT(*) AS total_count" in count, "the count stopped being a count"
    assert "JOIN viewer_assets v" in count, "the count stopped reading the stored verdict"


def test_the_window_count_is_still_where_the_page_form_cuts_it_out() -> None:
    assert _VISIBLE_ASSETS_HEAD.count(_TOTAL_COLUMN) == 1
    assert _TOTAL_COLUMN not in assets_query(
        "newest", _NOTHING_FILTERED, arranged=False, counted=False
    )
    assert _TOTAL_COLUMN in assets_query("newest", _NOTHING_FILTERED, arranged=False, counted=True)
