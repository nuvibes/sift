# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access import PersonSuggestion, SiteSuggestion
from sift.slices.people.router import _person_from_suggestion, _site_from_suggestion


def test_a_locked_person_is_a_locked_row_on_the_wire() -> None:
    row = _person_from_suggestion(
        PersonSuggestion(id="p", name="", vault=False, asset_count=1, locked=True)
    )
    assert (row.locked, row.name, row.asset_count) == (True, "", 1)


def test_a_locked_site_carries_no_logo_to_name_it_by() -> None:
    row = _site_from_suggestion(
        SiteSuggestion(id="s", name="", asset_count=1, locked=True), {"people": 2}, art="a"
    )
    assert (row.locked, row.name, row.icon, row.site_url) == (True, "", None, None)
    assert row.counts == {"people": 2}, "the card's counts are why the tile is on the wall"


def test_a_named_row_is_not_locked() -> None:
    row = _person_from_suggestion(
        PersonSuggestion(id="p", name="Wren Kastellan", vault=False, asset_count=1)
    )
    assert row.locked is False
