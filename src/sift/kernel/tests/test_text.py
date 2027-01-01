# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import unicodedata

import pytest

from sift.kernel.access.constraints import fts_match
from sift.kernel.text import (
    clean_name,
    clean_stored_text,
    clean_token_text,
    non_empty_str,
    printable,
    stripped_or_none,
)


class TestPrintable:
    def test_a_nul_is_removed(self) -> None:
        assert printable("be\x00ach") == "beach"

    def test_the_whole_c0_range_and_del_go(self) -> None:
        noisy = "a" + "".join(chr(code) for code in range(0x20)) + "\x7fb"
        assert printable(noisy) == "ab"

    def test_a_lone_surrogate_goes(self) -> None:
        assert printable("a\ud800b") == "ab"

    def test_ordinary_text_is_untouched(self) -> None:
        for name in ["O'Brien", "Bjork", "Zoe", "\u5317\u4eac", "beach \U0001f3d6", "a-b_c.d"]:
            assert printable(name) == name

    def test_a_tab_and_a_newline_are_control_characters_too(self) -> None:
        assert printable("a\tb\nc\rd") == "abcd"


class TestCleanName:
    def test_it_strips_and_removes_together(self) -> None:
        assert clean_name("  be\x00ach  ", what="a tag's name") == "beach"

    def test_a_double_quote_is_refused_rather_than_removed(self) -> None:
        with pytest.raises(ValueError, match="double quote"):
            clean_name('say "hi"', what="a tag's name")

    def test_an_apostrophe_is_allowed(self) -> None:
        assert clean_name("O'Brien", what="a Person's name") == "O'Brien"

    def test_blank_is_refused(self) -> None:
        with pytest.raises(ValueError, match="cannot be blank"):
            clean_name("   ", what="a tag's name")

    def test_a_name_that_was_only_control_characters_is_blank_not_a_character_complaint(
        self,
    ) -> None:
        with pytest.raises(ValueError, match="cannot be blank"):
            clean_name("\x00\x01\x02", what="a tag's name")

    def test_the_subject_is_named_in_the_message(self) -> None:
        with pytest.raises(ValueError, match="a Person's name cannot be blank"):
            clean_name("", what="a Person's name")


class TestCleanStoredText:
    def test_it_removes_without_raising(self) -> None:
        assert clean_stored_text("cl\x00ip.mp4") == "clip.mp4"

    def test_it_tolerates_emptiness(self) -> None:
        assert clean_stored_text("\x00\x00") == ""

    def test_a_quote_survives(self) -> None:
        assert clean_stored_text('say "hi".mp4') == 'say "hi".mp4'


class TestTheTwoSidesAgree:
    @pytest.mark.parametrize(
        "typed",
        ["be\x00ach", "be\x01ach", "be\x7fach", "\tbeach", "be\ud800ach"],
        ids=["nul", "c0", "del", "tab", "surrogate"],
    )
    def test_a_stored_name_is_askable_for(self, typed: str) -> None:
        stored = clean_name(typed, what="a tag's name")
        asked = fts_match(stored)
        assert asked is not None
        assert stored in asked

    def test_a_name_of_only_control_characters_can_never_be_stored(self) -> None:
        assert fts_match("\x00\x01") is None
        with pytest.raises(ValueError):
            clean_name("\x00\x01", what="a tag's name")


class TestInvisibleCharacters:
    @pytest.mark.parametrize(
        "invisible",
        ["\u200b", "\u2060", "\ufeff", "\u00ad"],
        ids=["zero-width-space", "word-joiner", "byte-order-mark", "soft-hyphen"],
    )
    def test_an_invisible_character_is_removed(self, invisible: str) -> None:
        assert clean_name(f"be{invisible}ach", what="a tag's name") == "beach"

    def test_a_joiner_that_carries_meaning_is_kept(self) -> None:
        assert "\u200c" in printable("be\u200cach")
        assert "\u200d" in printable("be\u200dach")

    def test_an_emoji_sequence_survives_intact(self) -> None:
        family = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
        assert printable(family) == family


class TestOneCanonicalSpelling:
    def test_a_decomposed_name_is_stored_composed(self) -> None:
        decomposed = unicodedata.normalize("NFD", "caf\u00e9 latte")
        assert clean_name(decomposed, what="a tag's name") == unicodedata.normalize(
            "NFC", "caf\u00e9 latte"
        )

    def test_either_spelling_asks_for_the_same_thing(self) -> None:
        stored = clean_name(unicodedata.normalize("NFD", "caf\u00e9"), what="a tag's name")
        asked_nfc = fts_match(unicodedata.normalize("NFC", "caf\u00e9"))
        asked_nfd = fts_match(unicodedata.normalize("NFD", "caf\u00e9"))

        assert asked_nfc == asked_nfd
        assert asked_nfc is not None and stored in asked_nfc


class TestTokenNamedText:
    def test_a_quote_is_removed_from_a_handle_or_a_site(self) -> None:
        assert clean_token_text('Ho"st') == "Host"

    def test_a_filename_keeps_its_quote(self) -> None:
        assert clean_stored_text('say "hi".mp4') == 'say "hi".mp4'


class TestAValueAsText:
    def test_any_value_is_text_without_its_outer_spaces(self) -> None:
        assert stripped_or_none("  Jane Roe ") == "Jane Roe"
        assert stripped_or_none(1984) == "1984"
        assert stripped_or_none("   ") is None
        assert stripped_or_none("") is None
        assert stripped_or_none(None) is None

    def test_only_a_non_empty_string_is_text_as_it_stands(self) -> None:
        assert non_empty_str(" Jane Roe ") == " Jane Roe "
        assert non_empty_str("") is None
        assert non_empty_str(1984) is None
        assert non_empty_str(["Jane Roe"]) is None
        assert non_empty_str(None) is None


def test_a_character_that_turns_the_direction_of_what_follows_is_not_text() -> None:
    for code in (*range(0x202A, 0x202F), *range(0x2066, 0x206A)):
        assert clean_stored_text(f"Jane {chr(code)}Roe") == "Jane Roe"
