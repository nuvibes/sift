# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.sentences import text_of
from sift.kernel.records import Subject, value_said
from sift.slices.stash_boxes.match_words import _settled_line
from sift.slices.stash_boxes.reconcile import Disagreement
from sift.slices.stash_boxes.router import _disagreement_view


def test_a_receipt_says_a_constant_as_the_record_draws_it() -> None:
    from sift.slices.stash_boxes.reconcile import _said

    assert _said(Subject.PERSON, "breast_type", "NATURAL") == "Natural"
    assert _said(Subject.PERSON, "height_cm", 172) == "172 cm"
    assert _said(Subject.PERSON, "aliases", None) == "nothing"
    assert _said(Subject.PERSON, "aliases", ["Neve", "Arbor"]) == "Neve, Arbor"


def _row(key: str, mine: object, theirs: object) -> Disagreement:
    return Disagreement(
        subject=Subject.PERSON,
        local_id="p-1",
        name="Neve Arbor",
        box_id="box-1",
        box_name="FansDB",
        key=key,
        mine=mine,
        theirs=theirs,
    )


def test_a_boxs_constant_is_said_as_the_history_line_says_it() -> None:
    view = _disagreement_view(_row("breast_type", "FAKE", "NATURAL"))

    assert (view.mine_said, view.theirs_said) == ("Fake", "Natural")
    assert view.theirs_said == value_said(Subject.PERSON, "breast_type", '"NATURAL"')
    assert (view.mine, view.theirs) == ("FAKE", "NATURAL")


def test_a_length_says_its_unit_and_ordinary_text_is_left_as_written() -> None:
    height = _disagreement_view(_row("height_cm", 170, 172))
    named = _disagreement_view(_row("name", "null", "123"))

    assert (height.mine_said, height.theirs_said) == ("170 cm", "172 cm")
    assert (named.mine_said, named.theirs_said) == ("null", "123")


def test_a_list_is_said_item_by_item_and_nothing_is_not_said() -> None:
    view = _disagreement_view(_row("aliases", ["NATURAL", "Neve A"], None))

    assert view.mine_said == "NATURAL, Neve A"
    assert view.theirs_said is None


def test_a_name_in_capitals_is_a_name_and_a_nationality_is_its_country() -> None:
    named = _disagreement_view(_row("name", "WRENFIELD", "wrenfieldx"))
    country = _disagreement_view(_row("country", "US", "CR"))
    unknown = _disagreement_view(_row("country", "XX", "ca"))
    word = _disagreement_view(_row("ethnicity", "MIXED", "CAUCASIAN"))

    assert (named.mine_said, named.theirs_said) == ("WRENFIELD", "wrenfieldx")
    assert (country.mine_said, country.theirs_said) == ("United States", "Costa Rica")
    assert (unknown.mine_said, unknown.theirs_said) == ("XX", "Canada")
    assert (word.mine_said, word.theirs_said) == ("Mixed", "Caucasian")
    assert value_said(Subject.PERSON, "country", '"US"') == "United States"
    assert value_said(Subject.ASSET, "site_code", '"S03E03"') == "S03E03"
    assert value_said(Subject.PERSON, "hair_color", '"BLONDE"') == "Blonde"


def test_a_receipt_says_a_list_value_item_by_item() -> None:
    title, detail = _settled_line(
        _row("measurements", ["34", "24", "34"], "36-24-36"), take_theirs=False
    )

    assert "34, 24, 34" in text_of(title)
    assert "stays 34, 24, 34." in detail
