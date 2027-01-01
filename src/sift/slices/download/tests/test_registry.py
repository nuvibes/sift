# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.slices.download.sources.registry import (
    Attribution,
    Backend,
    backend_for,
    classify,
    match_site,
)

_MATCHES = [
    ("https://www.tiktok.com/@someone/video/123", "TikTok", Backend.YTDLP),
    ("https://youtu.be/abc", "YouTube", Backend.YTDLP),
    ("https://www.instagram.com/someone/reel/1", "Instagram", Backend.YTDLP),
    ("https://x.com/someone/status/1", "X", Backend.GALLERYDL),
    ("https://old.reddit.com/r/x/comments/1", "Reddit", Backend.YTDLP),
    ("https://bunkr.site/a/xyz", "Bunkr", Backend.GALLERYDL),
    ("https://coomer.st/x/user/y", "Coomer", Backend.GALLERYDL),
    ("https://gofile.io/d/abc", "GoFile", Backend.GALLERYDL),
    ("https://kemono.su/patreon/user/1", "Kemono", Backend.GALLERYDL),
    ("https://bunkr.cr/a/xyz", "Bunkr", Backend.GALLERYDL),
    ("https://bunkrr.su/a/xyz", "Bunkr", Backend.GALLERYDL),
    ("https://cyberfile.me/abc", "Cyberfile", Backend.GALLERYDL),
    ("https://fapello.su/someone/", "Fapello", Backend.GALLERYDL),
    ("https://jpg5.su/img/abc", "JPG5", Backend.GALLERYDL),
    ("https://turbo.cr/e/abc", "TurboVid", Backend.YTDLP),
    ("https://xbunkr.com/a/abc", "XBunkr", Backend.GALLERYDL),
    ("https://pmvhaven.com/video/some-title_01234567", "PMVHaven", Backend.YTDLP),
    ("https://goonbox.cr/img/abc", "GoonBox", Backend.YTDLP),
]


@pytest.mark.parametrize(("url", "site", "backend"), _MATCHES, ids=[case[0] for case in _MATCHES])
def test_a_known_host_dispatches_to_its_tool_and_site(
    url: str, site: str, backend: Backend
) -> None:
    spec = match_site(url)
    assert spec is not None
    assert spec.site == site
    assert backend_for(url) is backend


def test_an_unknown_host_falls_through_to_the_ytdlp_catch_all() -> None:
    assert match_site("https://vimeo.com/12345") is None
    assert backend_for("https://vimeo.com/12345") is Backend.YTDLP


def test_a_subdomain_matches_but_a_lookalike_does_not() -> None:
    assert match_site("https://m.tiktok.com/@a/video/1") is not None
    assert match_site("https://eviltiktok.com/@a/video/1") is None
    assert match_site("https://tiktok.com.attacker.test/x") is None


def test_the_at_username_is_read_from_the_path() -> None:
    assert classify("https://www.tiktok.com/@creator/video/1") == Attribution(
        site="TikTok", username="creator", username_is_a_person=True, names_creators=True
    )


def test_the_first_segment_is_the_username_where_the_site_puts_it_there() -> None:
    assert classify("https://x.com/someone/status/1") == Attribution(
        site="X", username="someone", username_is_a_person=True, names_creators=True
    )


def test_a_username_that_is_not_a_person_says_so() -> None:
    assert (
        classify("https://www.reddit.com/r/somewhere/comments/1/x/").username_is_a_person is False
    )


def test_an_unknown_host_never_claims_its_path_is_a_name() -> None:
    assert classify("https://example.com/whoever/1").username_is_a_person is False


def test_a_site_whose_usernames_are_people_still_claims_nobody_when_there_is_no_username() -> None:
    found = classify("https://www.tiktok.com/video/1")
    assert found.username is None and found.username_is_a_person is False


def test_a_site_with_no_username_rule_yields_a_site_and_no_username() -> None:
    assert classify("https://gofile.io/d/abc") == Attribution(site="GoFile", username=None)


def test_an_unknown_host_gets_a_best_effort_site_from_its_domain() -> None:
    assert classify("https://www.vimeo.com/1") == Attribution(
        site="Vimeo", username=None, names_creators=True
    )


def test_a_hostless_or_single_label_url_has_no_site() -> None:
    assert classify("https://localhost/x") == Attribution(
        site=None, username=None, names_creators=True
    )


def test_a_tiktok_url_with_no_at_username_has_no_username() -> None:
    assert classify("https://www.tiktok.com/video/1") == Attribution(
        site="TikTok", username=None, names_creators=True
    )


@pytest.mark.parametrize(
    ("url", "username"),
    [
        ("https://www.instagram.com/somebody/", "somebody"),
        ("https://www.instagram.com/somebody/reel/abc/", "somebody"),
        ("https://www.instagram.com/p/DAbCdEf/", None),
        ("https://www.instagram.com/reel/DAbCdEf/", None),
        ("https://www.instagram.com/tv/DAbCdEf/", None),
        ("https://www.instagram.com/explore/tags/whatever/", None),
        ("https://www.instagram.com/stories/somebody/123456/", "somebody"),
        ("https://www.instagram.com/stories/", None),
        ("https://www.instagram.com/", None),
    ],
)
def test_an_instagram_route_word_is_not_somebody(url: str, username: str | None) -> None:
    found = classify(url)
    assert found.site == "Instagram"
    assert found.username == username
    assert found.username_is_a_person is (username is not None)


@pytest.mark.parametrize(
    ("url", "username"),
    [
        ("https://x.com/somebody/status/1", "somebody"),
        ("https://x.com/i/status/1", None),
        ("https://x.com/i/web/status/1", None),
        ("https://x.com/home", None),
        ("https://x.com/hashtag/whatever", None),
        ("https://twitter.com/somebody", "somebody"),
    ],
)
def test_an_x_route_word_is_not_somebody(url: str, username: str | None) -> None:
    found = classify(url)
    assert found.site == "X"
    assert found.username == username


@pytest.mark.parametrize(
    ("url", "worth_asking"),
    [
        ("https://example-host.test/video/1", True),
        ("https://pmvhaven.com/video/some-title_01234567", True),
        ("https://www.instagram.com/p/DAbCdEf/", True),
        ("https://www.tiktok.com/video/1", True),
        ("https://www.reddit.com/r/somewhere/comments/1/x/", False),
        ("https://gofile.io/d/abc", False),
    ],
)
def test_whether_a_site_is_worth_asking_for_a_creator(url: str, worth_asking: bool) -> None:
    assert classify(url).names_creators is worth_asking


def test_a_redgifs_profile_names_its_uploader() -> None:
    found = classify("https://www.redgifs.com/users/somecreator")
    assert found.site == "RedGIFs"
    assert found.username == "somecreator"
    assert found.username_is_a_person is True


def test_a_redgifs_clip_names_nobody_from_its_address() -> None:
    found = classify("https://www.redgifs.com/watch/somecodename")
    assert found.site == "RedGIFs"
    assert found.username is None
    assert found.username_is_a_person is False


def test_a_content_network_is_named_after_the_service_it_serves() -> None:
    for address in (
        "https://cdn.discordapp.com/attachments/1/2/clip.mp4?ex=1&is=2&hm=3",
        "https://media.discordapp.net/attachments/1/2/still.png",
    ):
        assert classify(address).site == "Discord"
        assert match_site(address) is not None


def test_a_conversation_is_not_an_attachment() -> None:
    channel = "https://discord.com/channels/1/2"
    assert match_site(channel) is None
    assert classify(channel).site == "Discord"


def test_a_lookalike_host_is_not_the_service() -> None:
    assert classify("https://notdiscordapp.com/x").site == "Notdiscordapp"


def test_a_country_registry_is_not_the_site_name() -> None:
    assert classify("https://videos.example.co.uk/x").site == "Example"
    assert classify("https://example.com.au/x").site == "Example"


def test_an_instagram_share_link_names_nobody() -> None:
    assert classify("https://www.instagram.com/s/AGVzdGlueQ==/").username is None


def test_an_instagram_highlight_names_nobody() -> None:
    assert (
        classify("https://www.instagram.com/stories/highlights/17900000000000000/").username is None
    )


def test_an_instagram_story_still_names_its_username() -> None:
    assert classify("https://www.instagram.com/stories/quillmoss/123/").username == ("quillmoss")
