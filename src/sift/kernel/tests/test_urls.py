# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.urls import (
    about_somebody,
    cleaned_for_record,
    is_a_creator_store,
    is_a_reference_page,
    normalize_url,
    scene_page,
    username_in,
    without_signature,
)

_SAME = [
    ("https://example.com/watch/123", "https://example.com/watch/123"),
    ("HTTPS://Example.COM/watch/123", "https://example.com/watch/123"),
    ("https://example.com/watch/123/", "https://example.com/watch/123"),
    ("https://example.com:443/watch/123", "https://example.com/watch/123"),
    ("http://example.com:80/watch/123", "http://example.com/watch/123"),
    ("https://example.com/watch/123#t=42", "https://example.com/watch/123"),
    ("https://example.com/watch?v=123&utm_source=feed", "https://example.com/watch?v=123"),
    ("https://example.com/p/abc?igshid=xyz&s=20", "https://example.com/p/abc"),
    ("https://example.com/w?b=2&a=1", "https://example.com/w?a=1&b=2"),
]


@pytest.mark.parametrize(("raw", "canonical"), _SAME, ids=[case[0] for case in _SAME])
def test_normalises_to_the_canonical_form(raw: str, canonical: str) -> None:
    assert normalize_url(raw) == canonical


def test_a_non_default_port_is_kept() -> None:
    assert normalize_url("https://example.com:8443/x") == "https://example.com:8443/x"


def test_the_root_path_keeps_its_slash() -> None:
    assert normalize_url("https://example.com/") == "https://example.com"


def test_a_query_of_only_tracking_loses_its_query() -> None:
    assert normalize_url("https://example.com/x?utm_campaign=a") == "https://example.com/x"


_SIGNED = (
    "https://cdn.discordapp.com/attachments/1100000000000000001/1200000000000000002/clip.mp4"
    "?ex=6a000001&is=6a000000&hm=abcdefabcd1234567890abcdef1234567890abcdef1234567890abcdef123456&"
)
_REISSUED = (
    "https://cdn.discordapp.com/attachments/1100000000000000001/1200000000000000002/clip.mp4"
    "?ex=7b0011ff&is=7b00ff11&hm=00000000001234567890abcdef1234567890abcdef1234567890abcdef123456&"
)


def test_a_signed_link_normalises_to_the_file_it_names() -> None:
    assert normalize_url(_SIGNED) == (
        "https://cdn.discordapp.com/attachments/1100000000000000001/1200000000000000002/clip.mp4"
    )


def test_the_same_names_elsewhere_are_kept() -> None:
    assert normalize_url("https://example.com/x?ex=1&is=2") == "https://example.com/x?ex=1&is=2"


def test_the_address_shown_loses_the_signature_and_nothing_else() -> None:
    assert without_signature(_SIGNED) == (
        "https://cdn.discordapp.com/attachments/1100000000000000001/1200000000000000002/clip.mp4"
    )


def test_an_ordinary_address_is_shown_exactly_as_it_is() -> None:
    assert without_signature("https://example.com/x?a=1&b=2") == "https://example.com/x?a=1&b=2"


def test_the_record_loses_from_and_the_ledger_key_does_not() -> None:
    address = "https://example.com/watch/1?from=downloads&page=2"

    assert cleaned_for_record(address) == "https://example.com/watch/1?page=2"
    assert normalize_url(address) == "https://example.com/watch/1?from=downloads&page=2"


def test_the_record_does_everything_the_canonical_form_does() -> None:
    messy = "HTTPS://Example.COM/watch/123/?utm_source=feed&b=2&a=1#t=42"

    assert cleaned_for_record(messy) == "https://example.com/watch/123?a=1&b=2"


def test_a_signed_address_keeps_its_signature_on_a_record() -> None:
    signed = "https://cdn.discordapp.com/attachments/1/2/clip.mp4?ex=6a000001&is=6a000000&hm=abc"

    assert "hm=abc" in cleaned_for_record(signed)


def test_nothing_in_is_nothing_out() -> None:
    assert cleaned_for_record("") == ""
    assert cleaned_for_record("   ") == ""


_NAMES = [
    ("https://example.com/models/esmewren", "esmewren"),
    ("https://example.com/esmewren?lang=en#top", "esmewren"),
    ("https://example.com/esmewren/", "esmewren"),
    ("https://fansly.com/esmewren/posts", "esmewren"),
    ("https://www.reddit.com/user/esmewren/submitted/?sort=top", "esmewren"),
    ("https://www.pornhub.com/pornstar/esmewren/About", "esmewren"),
    ("https://example.com/esmewren/store/items", "esmewren"),
    ("https://example.com/videos", ""),
    ("https://www.youtube.com/@esmewren", "@esmewren"),
    ("https://www.youtube.com/@esmewren/featured", "@esmewren"),
    ("https://www.youtube.com/c/esmewren/videos", "esmewren"),
    ("https://m.youtube.com/user/esmewren", "esmewren"),
    ("https://www.youtube.com/esmewren", "esmewren"),
    ("https://www.youtube.com/channel/UCesmewrenfield00000000A", ""),
    ("https://www.youtube.com/channel/UCesmewrenfield00000000A/about", ""),
    ("https://www.youtube.com/watch?v=abc", ""),
    ("https://www.youtube.com/c", ""),
    ("https://www.youtube.com/c/esmewren/x/y", "esmewren"),
    ("https://www.manyvids.com/Profile/1001/esmewren/Store/Videos/", "esmewren"),
    ("https://www.manyvids.com/Profile/1001/esmewren/Clips/2002/a-title", "esmewren"),
    ("https://www.manyvids.com/Activity/esmewren/1001/club", "esmewren"),
    ("https://www.manyvids.com/Profile/1001", ""),
    ("https://www.manyvids.com/Activity", ""),
    ("https://www.manyvids.com/esmewren", "esmewren"),
    ("https://www.mydirtyhobby.com/profil/4206129-esmewren", "esmewren"),
    ("https://example.com/4-ever-esme", "4-ever-esme"),
    ("https://example.com/", ""),
    ("https://example.com/1234", ""),
    ("https://example.com/index.html", ""),
    ("https://example.com/details.php/id/s00321", ""),
    ("https://example.com/performers/3a9e7c1d-5b2f-4d8e-8c6a-0f1e2d3c4b5a", ""),
]


@pytest.mark.parametrize(("address", "name"), _NAMES)
def test_the_name_in_an_address(address: str, name: str) -> None:
    assert username_in(address) == name


def test_a_reference_database_is_matched_on_its_host_and_the_hosts_below_it() -> None:
    assert is_a_reference_page("https://www.themoviedb.org/person/1000017-esme-wrenfield")
    assert is_a_reference_page("https://themoviedb.org/person/1")
    assert not is_a_reference_page("https://notthemoviedb.org/person/1")
    assert not is_a_reference_page("https://fansly.com/esmewren")
    assert not is_a_reference_page("not an address")


def test_a_creator_store_is_matched_on_its_host_and_the_hosts_below_it() -> None:
    assert is_a_creator_store("https://www.manyvids.com/Profile/1/esmewren/Store/Videos")
    assert is_a_creator_store("https://onlyfans.com/esmewrenfield")
    assert not is_a_creator_store("https://notmanyvids.com/x")
    assert not is_a_creator_store("https://www.themoviedb.org/person/1")
    assert not is_a_creator_store("not an address")


@pytest.mark.parametrize(
    ("category", "expected"),
    [
        ({"name": "Third-party databases"}, True),
        ({"name": "Databases"}, True),
        ({"name": "Other stash-boxes"}, True),
        ({"name": "Social media"}, False),
        ({"name": None}, False),
        ("Databases", False),
        (None, False),
    ],
)
def test_a_boxs_own_category_says_a_page_is_about_somebody(
    category: object, expected: bool
) -> None:
    assert about_somebody("https://refs.example.test/people/esmewren", category) is expected


def test_a_known_reference_host_is_about_somebody_whatever_its_category() -> None:
    assert about_somebody("https://www.iafd.com/person/x", {"name": "Social media"})
    assert about_somebody("https://www.babepedia.com/babe/x")
    assert about_somebody("https://javstash.org/performers/x")


def test_a_stash_box_scene_page_is_on_the_box_it_came_from() -> None:
    assert scene_page("https://stashdb.org/graphql", "a1") == "https://stashdb.org/scenes/a1"
    assert scene_page("https://www.fansdb.cc/graphql", "b2") == "https://fansdb.cc/scenes/b2"
    assert scene_page("https://pmvstash.org/graphql", "c3") == "https://pmvstash.org/scenes/c3"


def test_a_box_whose_pages_are_not_known_gets_no_address() -> None:
    assert scene_page("https://stash.example.test/graphql", "a1") is None
    assert scene_page("https://notstashdb.org/graphql", "a1") is None
    assert scene_page("https://stashdb.org.example.test/graphql", "a1") is None


def test_a_match_with_no_scene_id_has_no_page() -> None:
    assert scene_page("https://stashdb.org/graphql", None) is None
    assert scene_page("https://stashdb.org/graphql", "") is None


def test_a_scene_id_is_quoted_before_it_goes_into_an_address() -> None:
    assert (
        scene_page("https://stashdb.org/graphql", "a/b?c") == "https://stashdb.org/scenes/a%2Fb%3Fc"
    )


@pytest.mark.parametrize(
    "address",
    [
        "javascript:alert(1)",
        "search-ms:query=x",
        "file:///c:/a.exe",
        " JavaScript:x",
        "data:text/html,x",
    ],
)
def test_only_a_web_address_is_kept_on_a_record(address: str) -> None:
    assert cleaned_for_record(address) == ""


def test_an_address_typed_without_its_scheme_is_still_kept() -> None:
    assert cleaned_for_record("example.com/a") == "example.com/a"
    assert cleaned_for_record("example.com:8080/a") != ""
