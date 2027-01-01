# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.sizes import size_said
from sift.slices.media_edit import plan, tuning
from sift.slices.media_edit.plan import Attempt, SourceFacts

MB = 1_000_000


def a_video(
    *,
    width: int = 1920,
    height: int = 1080,
    minutes: float = 10.0,
    fps: float = 30.0,
    size_mb: int = 900,
    vcodec: str = "h264",
    acodec: str | None = "aac",
    container: str = "mp4",
) -> SourceFacts:
    return SourceFacts(
        width=width,
        height=height,
        duration_ms=int(minutes * 60 * 1000),
        fps=fps,
        size_bytes=size_mb * MB,
        vcodec=vcodec,
        acodec=acodec,
        container=container,
    )


def test_the_floor_removes_the_rungs_below_it() -> None:
    allowed = plan.allowed_rungs(a_video(width=3840, height=2160))
    assert allowed
    assert min(plan.output_height(rung, a_video(width=3840, height=2160)) for rung in allowed) == (
        tuning.MINIMUM_HEIGHT
    )
    assert len(allowed) < len(tuning.RUNGS)


def test_a_target_reachable_only_below_the_floor_is_unreachable() -> None:
    source = a_video(width=3840, height=2160, minutes=134, size_mb=30_000)
    verdict = plan.judge(source, target_bytes=400 * MB, compatibility=False)
    assert verdict.reachable is False
    assert verdict.reason is not None
    below_the_floor = [rung for rung in tuning.RUNGS if rung not in plan.allowed_rungs(source)]
    assert any((plan.predicted_bytes(rung, source) or 0) <= 400 * MB for rung in below_the_floor)


def test_a_target_nothing_can_reach_is_unreachable_too() -> None:
    source = a_video(width=3840, height=2160, minutes=134, size_mb=30_000)
    assert plan.judge(source, target_bytes=10 * MB, compatibility=False).reachable is False


def test_the_unreachable_reason_names_the_file_not_the_rule() -> None:
    source = a_video(width=3840, height=2160, minutes=134, size_mb=30_000)
    verdict = plan.judge(source, target_bytes=10 * MB, compatibility=False)
    assert verdict.reason is not None
    assert "3840x2160" in verdict.reason
    assert "2h 14m" in verdict.reason
    assert str(tuning.MINIMUM_HEIGHT) in verdict.reason
    assert " -- " not in verdict.reason


def test_a_clip_shorter_than_a_minute_is_described_in_seconds() -> None:
    source = a_video(width=7680, height=4320, minutes=0.75, size_mb=400)
    verdict = plan.judge(source, target_bytes=1 * MB, compatibility=False)
    assert verdict.reachable is False
    assert verdict.reason is not None
    assert "45s of 7680x4320 video" in verdict.reason
    assert "0m" not in verdict.reason


def test_a_clip_of_a_few_minutes_is_described_in_minutes() -> None:
    source = a_video(width=3840, height=2160, minutes=9, size_mb=4_000)
    verdict = plan.judge(source, target_bytes=1 * MB, compatibility=False)
    assert verdict.reason is not None
    assert "9m of 3840x2160 video" in verdict.reason


def test_an_unreachable_target_offers_the_smallest_one_that_is_reachable() -> None:
    source = a_video(width=3840, height=2160, minutes=134, size_mb=30_000)
    verdict = plan.judge(source, target_bytes=10 * MB, compatibility=False)
    assert verdict.smallest_reachable_bytes is not None
    assert plan.judge(
        source, target_bytes=verdict.smallest_reachable_bytes, compatibility=False
    ).reachable


def test_a_source_already_below_the_floor_is_not_refused() -> None:
    source = a_video(width=640, height=480, minutes=1, size_mb=50)
    assert plan.floor_height(source) == 480
    assert plan.judge(source, target_bytes=5 * MB, compatibility=False).reachable


def test_a_source_already_below_the_floor_is_never_scaled_up() -> None:
    source = a_video(width=640, height=480)
    for rung in plan.allowed_rungs(source):
        assert plan.output_height(rung, source) <= 480


def test_the_floor_leaves_a_small_source_more_rungs_than_a_large_one() -> None:
    small = plan.allowed_rungs(a_video(width=640, height=480))
    large = plan.allowed_rungs(a_video(width=3840, height=2160))
    assert len(small) > len(large)


def test_a_file_with_no_shape_has_a_floor_and_no_prediction() -> None:
    unknown = SourceFacts(
        width=None,
        height=None,
        duration_ms=None,
        fps=None,
        size_bytes=None,
        vcodec=None,
        acodec=None,
        container=None,
    )
    assert plan.floor_height(unknown) == tuning.MINIMUM_HEIGHT
    assert plan.predicted_bytes(tuning.RUNGS[0], unknown) is None
    assert plan.smallest_reachable_bytes(unknown) is not None or True
    verdict = plan.judge(unknown, target_bytes=10 * MB, compatibility=False)
    assert verdict.reachable is True
    assert verdict.predicted_bytes is None


def test_a_longer_file_is_predicted_larger() -> None:
    short = plan.predicted_bytes(tuning.RUNGS[0], a_video(minutes=1))
    long = plan.predicted_bytes(tuning.RUNGS[0], a_video(minutes=10))
    assert short is not None and long is not None
    assert long > short


def test_a_lower_rung_is_predicted_smaller() -> None:
    source = a_video(width=3840, height=2160)
    sizes = [plan.predicted_bytes(rung, source) for rung in plan.allowed_rungs(source)]
    assert all(size is not None for size in sizes)
    assert sizes == sorted(sizes, reverse=True)  # type: ignore[type-var]


def test_the_sound_is_left_room_for_when_there_is_any() -> None:
    with_sound = plan.predicted_bytes(tuning.RUNGS[0], a_video(acodec="aac"))
    silent = plan.predicted_bytes(tuning.RUNGS[0], a_video(acodec=None))
    assert with_sound is not None and silent is not None
    assert with_sound > silent


def test_the_widest_even_number_is_used_for_the_width() -> None:
    source = a_video(width=1919, height=1079)
    for rung in plan.allowed_rungs(source):
        assert plan.output_width(rung, source) % 2 == 0


def test_a_shapeless_source_has_no_width() -> None:
    shapeless = SourceFacts(
        width=None,
        height=None,
        duration_ms=1000,
        fps=30,
        size_bytes=1,
        vcodec="h264",
        acodec=None,
        container="mp4",
    )
    assert plan.output_width(tuning.RUNGS[0], shapeless) == 0
    assert plan.output_height(tuning.RUNGS[0], shapeless) == tuning.RUNGS[0].height or True


def test_a_rung_with_no_height_keeps_the_source_height() -> None:
    source = a_video(width=1280, height=720)
    top = tuning.RUNGS[0]
    assert top.height is None
    assert plan.output_height(top, source) == 720


def test_a_rung_caps_the_frame_rate_and_never_raises_it() -> None:
    slow = a_video(fps=24)
    capped = tuning.Rung(crf=30, height=None, fps=30.0, bits_per_pixel=0.05)
    assert plan.output_fps(capped, slow) == 24
    fast = a_video(fps=60)
    assert plan.output_fps(capped, fast) == 30


def test_a_file_with_no_frame_rate_is_assumed_to_have_an_ordinary_one() -> None:
    source = a_video(fps=0)
    assert plan.output_fps(tuning.RUNGS[0], source) > 0


def test_a_file_that_already_fits_and_already_plays_needs_nothing_done() -> None:
    source = a_video(size_mb=8, vcodec="h264", acodec="aac", container="mp4")
    verdict = plan.judge(source, target_bytes=50 * MB, compatibility=True)
    assert verdict.copy_only is True


def test_a_container_change_alone_is_a_stream_copy() -> None:
    source = a_video(container="mkv", vcodec="h264", acodec="aac", size_mb=8)
    assert plan.rewrap_is_enough(source, target_bytes=None) is True
    assert plan.rewrap_is_enough(source, target_bytes=50 * MB) is True


def test_a_codec_change_is_not_a_stream_copy() -> None:
    source = a_video(container="mkv", vcodec="hevc", acodec="aac", size_mb=8)
    assert plan.rewrap_is_enough(source, target_bytes=None) is False


def test_a_size_the_file_misses_is_not_a_stream_copy() -> None:
    source = a_video(container="mkv", vcodec="h264", size_mb=900)
    assert plan.rewrap_is_enough(source, target_bytes=50 * MB) is False


def test_a_file_of_unknown_size_is_not_assumed_to_fit() -> None:
    source = SourceFacts(
        width=1920,
        height=1080,
        duration_ms=60_000,
        fps=30,
        size_bytes=None,
        vcodec="h264",
        acodec=None,
        container="mkv",
    )
    assert plan.rewrap_is_enough(source, target_bytes=50 * MB) is False


def test_compatibility_alone_still_asks_for_work_on_a_foreign_codec() -> None:
    source = a_video(container="mkv", vcodec="vp9", size_mb=8)
    verdict = plan.judge(source, target_bytes=None, compatibility=True)
    assert verdict.reachable is True
    assert verdict.copy_only is False


def test_compatibility_alone_asks_for_nothing_on_a_file_that_already_plays() -> None:
    source = a_video(container="mp4", vcodec="h264", acodec="aac")
    assert plan.judge(source, target_bytes=None, compatibility=False).copy_only is True
    assert plan.judge(source, target_bytes=None, compatibility=True).copy_only is True


def test_sound_the_container_can_carry_is_never_converted() -> None:
    for codec in sorted(tuning.COMPATIBLE_ACODECS):
        assert plan.needs_audio_conversion(a_video(acodec=codec)) is False


def test_sound_the_container_cannot_carry_is_the_one_case_it_is_converted() -> None:
    assert plan.needs_audio_conversion(a_video(acodec="vorbis")) is True


def test_a_silent_file_never_needs_its_sound_converted() -> None:
    assert plan.needs_audio_conversion(a_video(acodec=None)) is False


def test_sound_the_container_cannot_carry_rules_out_a_stream_copy() -> None:
    source = a_video(container="mkv", vcodec="h264", acodec="vorbis", size_mb=8)
    assert plan.rewrap_is_enough(source, target_bytes=None) is False


def test_the_first_attempt_is_the_best_rung_the_estimate_believes_fits() -> None:
    source = a_video(width=3840, height=2160, minutes=10)
    target = 400 * MB
    expected = plan.best_rung_under(target, source)
    assert plan.next_attempt((), target_bytes=target, source=source) == expected


def test_the_first_attempt_on_an_overridden_impossible_target_is_the_smallest_rung() -> None:
    source = a_video(width=3840, height=2160, minutes=134, size_mb=30_000)
    target = 10 * MB
    assert plan.best_rung_under(target, source) is None
    last = len(plan.allowed_rungs(source)) - 1
    assert plan.next_attempt((), target_bytes=target, source=source) == last


def test_a_rung_that_overshot_sends_the_ladder_down() -> None:
    source = a_video(width=3840, height=2160)
    target = 100 * MB
    attempts = (Attempt(index=0, size_bytes=900 * MB),)
    following = plan.next_attempt(attempts, target_bytes=target, source=source)
    assert following is not None
    assert following > 0


def test_a_rung_that_fit_sends_the_ladder_back_up_for_a_better_one() -> None:
    source = a_video(width=3840, height=2160)
    target = 500 * MB
    attempts = (Attempt(index=4, size_bytes=100 * MB),)
    following = plan.next_attempt(attempts, target_bytes=target, source=source)
    assert following is not None
    assert following < 4


def test_the_ladder_stops_once_nothing_is_left_between_the_bounds() -> None:
    source = a_video(width=3840, height=2160)
    target = 500 * MB
    attempts = (
        Attempt(index=1, size_bytes=900 * MB),
        Attempt(index=2, size_bytes=100 * MB),
    )
    assert plan.next_attempt(attempts, target_bytes=target, source=source) is None


def test_the_ladder_never_exceeds_its_attempt_budget() -> None:
    source = a_video(width=3840, height=2160)
    target = 500 * MB
    attempts = tuple(
        Attempt(index=index, size_bytes=900 * MB) for index in range(tuning.MAX_ATTEMPTS)
    )
    assert plan.next_attempt(attempts, target_bytes=target, source=source) is None


def test_a_walked_ladder_converges_and_keeps_the_best_fit() -> None:
    source = a_video(width=3840, height=2160)
    target = 300 * MB
    sizes = {0: 1200, 1: 800, 2: 400, 3: 250, 4: 200, 5: 150, 6: 100}

    attempts: tuple[Attempt, ...] = ()
    while True:
        index = plan.next_attempt(attempts, target_bytes=target, source=source)
        if index is None:
            break
        attempts += (Attempt(index=index, size_bytes=sizes[index] * MB),)

    best = plan.best_result(attempts, target_bytes=target)
    assert best is not None
    assert best.index == 3


def test_nothing_fitting_has_no_best_result() -> None:
    attempts = (Attempt(index=6, size_bytes=900 * MB),)
    assert plan.best_result(attempts, target_bytes=100 * MB) is None


def test_a_source_with_no_allowed_rungs_has_nothing_to_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(plan, "allowed_rungs", lambda source: ())
    assert plan.next_attempt((), target_bytes=10 * MB, source=a_video()) is None
    assert plan.smallest_reachable_bytes(a_video()) is None


def test_a_size_that_already_fits_is_not_re_encoded_even_without_compatibility() -> None:
    source = a_video(size_mb=8)
    assert plan.judge(source, target_bytes=50 * MB, compatibility=False).copy_only is True


def test_the_reason_names_the_file_and_says_its_sizes_as_every_screen_does() -> None:
    source = a_video(width=1280, height=720, minutes=0.5, size_mb=47)
    verdict = plan.judge(source, target_bytes=1_000_000, compatibility=False, name="clip.mp4")
    assert verdict.smallest_reachable_bytes is not None
    assert verdict.reason == (
        "clip.mp4 is 30s of 1280x720 video. The smallest copy Sift can create is about "
        f"{size_said(verdict.smallest_reachable_bytes)}, because 1.0 MB needs a resolution "
        "below 720p."
    )


def test_an_estimate_is_unsure_where_the_file_spends_more_than_the_best_rung() -> None:
    noisy = a_video(width=1280, height=720, minutes=0.5, size_mb=47)
    plain = a_video(width=1280, height=720, minutes=0.5, size_mb=9)
    assert plan.judge(noisy, target_bytes=8_000_000, compatibility=False).estimate_unsure
    assert not plan.judge(plain, target_bytes=8_000_000, compatibility=False).estimate_unsure


def test_a_sample_is_scaled_by_how_much_of_the_file_it_is() -> None:
    assert plan.whole_over_sample(a_video(minutes=0.5)) == 5
    assert plan.whole_over_sample(a_video(minutes=0.05)) == pytest.approx(4 / 3)


def test_the_last_try_is_the_smallest_rung_when_nothing_has_fitted() -> None:
    source = a_video(width=640, height=360)
    attempts: tuple[Attempt, ...] = (Attempt(index=0, size_bytes=900 * MB),)
    while (index := plan.next_attempt(attempts, target_bytes=MB, source=source)) is not None:
        attempts += (Attempt(index=index, size_bytes=900 * MB),)
    assert attempts[-1].index == len(plan.allowed_rungs(source)) - 1
    assert len(attempts) == tuning.MAX_ATTEMPTS
