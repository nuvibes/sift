# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading tags off a page: what is found, and that no page can make the reading slow."""

from __future__ import annotations

import pytest

from sift.slices.download.art import _first_picture
from sift.slices.download.sources.creator import creator_in_page
from sift.slices.download.sources.music import _MAX_PAGE_BYTES, music_in_page
from sift.slices.download.sources.page_tags import HEAD_CHARS, attributes, tags
from sift.testing.linear import LINEAR_PASSES, passes_over

META = frozenset({"meta"})
SCRIPT = frozenset({"script"})


def test_a_meta_tag_is_read_whatever_order_and_quotes_its_attributes_take() -> None:
    page = (
        "<HEAD><Meta content='/a.png' PROPERTY=\"og:image\">"
        "<meta property=og:url content=https://example.test/u/her /></head>"
    )

    found = tags(page, META)

    assert [one.attributes for one in found] == [
        {"content": "/a.png", "property": "og:image"},
        {"property": "og:url", "content": "https://example.test/u/her"},
    ]


def test_a_value_is_unescaped_and_the_first_of_a_name_kept() -> None:
    assert attributes(' a="x&amp;y" a="z" b c = "d"') == {"a": "x&y", "b": "", "c": "d"}


def test_a_script_body_is_its_text_and_a_tag_inside_it_is_not_read() -> None:
    page = '<script id="i">var s = "<meta property=og:image content=x>";</script><meta name=n>'

    found = tags(page, META | SCRIPT)

    assert [one.name for one in found] == ["script", "meta"]
    assert found[0].body == 'var s = "<meta property=og:image content=x>";'
    assert found[1].attributes == {"name": "n"}


def test_a_commented_out_tag_is_not_read() -> None:
    assert tags("<!-- <meta name=a> --><meta name=b>", META)[0].attributes == {"name": "b"}


def test_nothing_past_the_limit_is_read() -> None:
    page = "<p>" + "x" * 100 + "<meta name=late>"
    assert tags(page, META, limit=50) == []
    assert tags(page.encode(), META)[0].attributes == {"name": "late"}


def test_an_unclosed_tag_ends_the_reading_and_keeps_what_came_before() -> None:
    assert [one.attributes for one in tags("<meta name=a><meta name=b", META)] == [{"name": "a"}]
    assert tags("<script>never closed <meta name=a>", META) == []
    assert tags("<!-- never closed <meta name=a>", META) == []


def test_a_name_with_letters_past_any_wanted_is_not_a_wanted_tag() -> None:
    assert tags("<metaphor name=a><scriptorium>", META | SCRIPT) == []


#: Pages that never close what they open, each at the size the readers are given.
_HOSTILE = (
    '<script type="application/ld+json" ',
    "<meta ",
    '<meta property="og:image" content="',
    "<meta property=og:image content=x ",
    "<script>",
    '<meta a="',
    "<!--",
    "<<<<",
    "<meta a=b>",
    '<script type="application/ld+json">{"a":',
    '<script id="__NUXT_DATA__" ',
    "__NUXT_DATA__<script ",
)


def _at(chunk: str, size: int) -> str:
    return (chunk * (size // len(chunk) + 1))[:size]


@pytest.mark.parametrize("size", [32768, HEAD_CHARS])
@pytest.mark.parametrize("chunk", _HOSTILE)
def test_a_hostile_page_up_to_the_full_size_is_read_in_under_a_second(
    chunk: str, size: int
) -> None:
    def read_head(head: str) -> None:
        creator_in_page(head, url="https://example.test/v/1")
        _first_picture(head[: 64 * 1024], "https://example.test/u/her")

    def read_page(page: str) -> None:
        music_in_page(page, url="https://e.test/video/a_1")

    assert passes_over(read_head, _at(chunk, size)) < LINEAR_PASSES
    assert passes_over(read_page, _at(chunk, size * (_MAX_PAGE_BYTES // HEAD_CHARS))) < (
        LINEAR_PASSES
    )


def test_an_unclosed_quote_runs_to_the_end_of_its_tag() -> None:
    assert attributes(' a="x y') == {"a": "x y"}


def test_a_tag_far_longer_than_any_metadata_is_not_read() -> None:
    page = "<meta name=a " + "x" * 10_000 + "><" + "q" * 40 + "><meta name=b>"
    assert [one.attributes for one in tags(page, META)] == [{"name": "b"}]


def test_the_data_island_is_found_by_its_own_tag_and_nowhere_else() -> None:
    from sift.slices.download.sources.music import _island

    real = '<SCRIPT type="application/json" id="__NUXT_DATA__">[1]</script>'
    assert _island("x __NUXT_DATA__ " + real) == "[1]"
    assert _island('<script>var a = "__NUXT_DATA__";</script>' + real) == "[1]"
    assert _island('<script id="other" a="__NUXT_DATA__">[2]</script>' + real) == "[1]"
    assert _island('<script x="' + "y" * 9000 + ' __NUXT_DATA__">[3]</script>' + real) == "[1]"
    assert _island('<script id="__NUXT_DATA__"') is None
    assert _island('<script id="__NUXT_DATA__">[1]') is None
    assert _island("<p>nothing</p>") is None


def test_only_tags_holding_a_word_asked_for_are_read_when_one_is_given() -> None:
    page = '<meta property="OG:URL" content="a"><meta name="b" content="c">'
    named = tags(page, META, naming=("og:url",))
    assert [one.attributes["content"] for one in named] == ["a"]
