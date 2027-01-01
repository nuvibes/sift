# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.slices.player import policy
from sift.slices.player.qualities import Quality, _qualities
from sift.slices.player.tests.conftest import asset

pytestmark = pytest.mark.unit

BASE = "/api/assets/01HX0000000000000000000001"


def _plan(route: policy.Route, *, streamable: bool = True) -> policy.Plan:
    return policy.Plan(route=route, reason="because", streamable=streamable)


def _menu(
    *,
    route: policy.Route = policy.Route.DIRECT,
    width: int | None = 1920,
    height: int | None = 1080,
    media_type: str = "video",
    cpu_count: int = 8,
    encoder_rate: float | None = None,
    streamable: bool = True,
) -> list[Quality]:
    return _qualities(
        asset(width=width, height=height, media_type=media_type),
        _plan(route, streamable=streamable),
        base=BASE,
        default_url=f"{BASE}/stream",
        cpu_count=cpu_count,
        encoder_rate=encoder_rate,
    )


def test_a_photograph_has_no_quality_menu() -> None:
    assert _menu(media_type="image") == []


def test_a_file_with_nothing_below_it_has_no_quality_menu() -> None:
    assert _menu(width=640, height=360) == []


def test_a_file_of_unknown_size_has_no_quality_menu() -> None:
    assert _menu(width=None, height=None) == []


def test_the_menu_leads_with_the_file_itself_and_then_descends() -> None:
    labels = [entry.label for entry in _menu()]
    assert labels == ["Original", "720p", "480p", "360p"]


def test_the_file_itself_is_named_the_file_rather_than_a_number() -> None:
    original = _menu(width=1080, height=1920)[0]
    assert original.label == "Original"
    assert original.height is None
    assert original.detail is not None
    assert "1080" in original.detail


def test_original_is_the_full_size_conversion_when_the_plan_reduced_the_picture() -> None:
    reduced = policy.Plan(
        route=policy.Route.TRANSCODE, reason="because", scale_height=1080, streamable=True
    )
    menu = _qualities(
        asset(width=3840, height=2160),
        reduced,
        base=BASE,
        default_url=f"{BASE}/hls/index.m3u8?route=transcode&height=1080",
        cpu_count=2,
        encoder_rate=None,
    )
    by_label = {one.label: one for one in menu}

    assert by_label["Original"].url == f"{BASE}/hls/index.m3u8?route=transcode"
    assert by_label["Original"].smooth is False, "two cores cannot convert 4K at full size"
    assert by_label["1080p"].url == f"{BASE}/hls/index.m3u8?route=transcode&height=1080", (
        "the reduced picture is the rung of that size, which the player opens on"
    )
    assert [one.label for one in menu] == [
        "Auto",
        "Original",
        "1440p",
        "1080p",
        "720p",
        "480p",
        "360p",
    ]


def test_a_reduced_portrait_picture_that_matches_no_rung_is_named_for_its_size() -> None:
    reduced = policy.Plan(
        route=policy.Route.TRANSCODE, reason="because", scale_height=1080, streamable=True
    )
    menu = _qualities(
        asset(width=2160, height=3840),
        reduced,
        base=BASE,
        default_url=f"{BASE}/hls/index.m3u8?route=transcode&height=1080",
        cpu_count=8,
        encoder_rate=None,
    )
    labels = [one.label for one in menu]

    assert labels[:3] == ["Auto", "Original", "608p"]
    assert menu[2].url == f"{BASE}/hls/index.m3u8?route=transcode&height=1080"
    assert menu[2].height == 1080


def test_a_rung_is_named_by_its_short_side_and_asked_for_by_its_height() -> None:
    tallest = _menu(width=2160, height=3840)[1]
    assert tallest.label == "1440p"
    assert "height=2560" in tallest.url


def test_auto_is_offered_only_once_the_file_is_already_being_converted() -> None:
    assert _menu()[0].label == "Original"

    converted = _menu(route=policy.Route.TRANSCODE)
    assert converted[0].label == "Auto"
    assert converted[0].auto is True
    assert converted[0].url.endswith("/hls/master.m3u8")


def test_a_repackaged_file_is_offered_auto_as_well() -> None:
    assert _menu(route=policy.Route.REMUX)[0].label == "Auto"


def test_the_file_itself_carries_whether_it_will_play_smoothly() -> None:
    assert _menu(streamable=False)[0].smooth is False
    assert _menu(streamable=True)[0].smooth is True


def test_a_rung_this_machine_cannot_keep_up_with_is_marked_rough() -> None:
    rungs = _menu(width=3840, height=2160, cpu_count=2)[1:]
    assert not rungs[0].smooth
    assert rungs[-1].smooth


def test_a_machine_with_an_encoder_keeps_up_where_one_without_does_not() -> None:
    fast = _menu(width=3840, height=2160, cpu_count=2, encoder_rate=1_000_000_000.0)
    assert all(entry.smooth for entry in fast[1:])


def test_every_entry_says_how_its_address_is_attached() -> None:
    menu = _menu(route=policy.Route.DIRECT)
    assert [(entry.label, entry.route) for entry in menu][:2] == [
        ("Original", "direct"),
        (menu[1].label, "transcode"),
    ]
    assert {entry.route for entry in menu[1:]} == {"transcode"}
    converted = _menu(route=policy.Route.TRANSCODE)
    assert {entry.route for entry in converted} == {"transcode"}
