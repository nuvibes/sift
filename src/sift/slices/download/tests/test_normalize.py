# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.slices.download.sources.normalize import (
    normalize_url,
    url_hash,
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


@pytest.mark.parametrize(("raw", "canonical"), _SAME, ids=[case[0] for case in _SAME])
def test_two_spellings_of_one_link_hash_the_same(raw: str, canonical: str) -> None:
    assert url_hash(raw) == url_hash(canonical)


def test_a_non_default_port_is_kept() -> None:
    assert normalize_url("https://example.com:8443/x") == "https://example.com:8443/x"


def test_the_root_path_keeps_its_slash() -> None:
    assert normalize_url("https://example.com/") == "https://example.com"


def test_a_query_of_only_tracking_loses_its_query() -> None:
    assert normalize_url("https://example.com/x?utm_campaign=a") == "https://example.com/x"


def test_different_media_do_not_collide() -> None:
    assert url_hash("https://example.com/watch/1") != url_hash("https://example.com/watch/2")


def test_the_hash_is_hex_and_stable() -> None:
    digest = url_hash("https://example.com/watch/123")
    assert len(digest) == 32
    assert all(character in "0123456789abcdef" for character in digest)
    assert digest == url_hash("https://EXAMPLE.com/watch/123/")


_SIGNED = (
    "https://cdn.discordapp.com/attachments/1400000000000000001/1400000000000000002/clip.mp4"
    "?ex=6a800000&is=6a7e8000&hm=3fd0c8a1e75b0c3a9e17d24f6081b2c3d4e5f60718293a4b5c6d7e8f9012ab34&"
)
_REISSUED = (
    "https://cdn.discordapp.com/attachments/1400000000000000001/1400000000000000002/clip.mp4"
    "?ex=7b0011ff&is=7b00ff11&hm=00000000005b0c3a9e17d24f6081b2c3d4e5f60718293a4b5c6d7e8f9012ab34&"
)


def test_a_reissued_signature_is_the_same_download() -> None:
    assert url_hash(_SIGNED) == url_hash(_REISSUED)


def test_a_signed_link_normalises_to_the_file_it_names() -> None:
    assert normalize_url(_SIGNED) == (
        "https://cdn.discordapp.com/attachments/1400000000000000001/1400000000000000002/clip.mp4"
    )


def test_two_attachments_on_one_host_stay_apart() -> None:
    other = _SIGNED.replace("/clip.mp4", "/other.mp4")
    assert url_hash(_SIGNED) != url_hash(other)


def test_the_same_names_elsewhere_are_kept() -> None:
    assert normalize_url("https://example.com/x?ex=1&is=2") == "https://example.com/x?ex=1&is=2"


def test_the_address_shown_loses_the_signature_and_nothing_else() -> None:
    assert without_signature(_SIGNED) == (
        "https://cdn.discordapp.com/attachments/1400000000000000001/1400000000000000002/clip.mp4"
    )


def test_an_ordinary_address_is_shown_exactly_as_it_is() -> None:
    assert without_signature("https://example.com/x?a=1&b=2") == "https://example.com/x?a=1&b=2"
