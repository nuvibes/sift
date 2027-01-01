# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.sorting import sort_key


class TestTheCaseThatSentEveryAccentedNamePastZ:
    def test_a_ring_over_an_a_files_with_the_as(self) -> None:
        names = ["Zebra", "\u00c5lesund", "apple", "Apple", "iPhone", "Alesund"]

        ordered = sorted(names, key=sort_key)

        assert ordered[:2] == sorted(["Alesund", "\u00c5lesund"], key=ordered.index)
        assert ordered[2:] == ["apple", "Apple", "iPhone", "Zebra"]
        assert ordered.index("\u00c5lesund") < ordered.index("Zebra"), "still past Z"

    def test_the_plain_ascii_order_is_unchanged(self) -> None:
        names = ["Zebra", "apple", "Apple", "iPhone"]

        assert sorted(names, key=sort_key) == ["apple", "Apple", "iPhone", "Zebra"]


class TestWhatItFolds:
    def test_case(self) -> None:
        assert sort_key("Apple") == sort_key("apple") == "apple"

    def test_every_kind_of_accent(self) -> None:
        assert sort_key("\u00e9clair") == "eclair"
        assert sort_key("Ren\u00e9e") == "renee"
        assert sort_key("\u00fcber") == "uber"

    def test_a_letter_written_as_two_codepoints_and_as_one(self) -> None:
        assert sort_key("e\u0301clair") == sort_key("\u00e9clair")

    def test_the_wide_latin_letters(self) -> None:
        assert sort_key("\uff21pple") == "apple"

    def test_a_non_breaking_space_is_a_space(self) -> None:
        assert sort_key("Jane\u00a0Doe") == "jane doe"

    def test_runs_of_whitespace_collapse(self) -> None:
        assert sort_key("  Jane   Doe  ") == "jane doe"

    def test_an_empty_name_gives_an_empty_key(self) -> None:
        assert sort_key("") == ""


class TestWhatItIsNot:
    def test_it_is_not_a_fold_for_MATCHING(self) -> None:
        assert sort_key("Ren\u00e9e") == sort_key("Renee")

    def test_a_script_that_does_not_decompose_to_latin_keeps_its_own_order(self) -> None:
        names = ["\u4eac", "apple", "\u3042"]

        assert sorted(names, key=sort_key)[0] == "apple"
