# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import itertools

import numpy as np
import pytest

from sift.slices.faces import quality
from sift.slices.faces.models import Box, Finding, Quality
from sift.slices.faces.tests.conftest import noisy_frame

pytestmark = pytest.mark.unit

FRONT_ON = ((30.0, 40.0), (70.0, 40.0), (50.0, 60.0), (35.0, 80.0), (65.0, 80.0))
IN_PROFILE = ((30.0, 40.0), (70.0, 40.0), (70.0, 60.0), (35.0, 80.0), (65.0, 80.0))


def sharp_chip() -> np.ndarray:
    return noisy_frame(112, 112, seed=1)


def flat_chip() -> np.ndarray:
    return np.full((112, 112, 3), 128, dtype=np.uint8)


def test_a_picture_with_fine_detail_in_it_scores_far_above_a_flat_one() -> None:
    assert quality.sharpness(sharp_chip()) > quality.MIN_SHARPNESS
    assert quality.sharpness(flat_chip()) == 0.0


def test_a_picture_too_small_to_measure_scores_nothing_rather_than_failing() -> None:
    assert quality.sharpness(np.zeros((2, 2, 3), dtype=np.uint8)) == 0.0


def turned(degrees: float) -> tuple[tuple[float, float], ...]:
    angle = np.radians(degrees)
    half = 20.0 * np.cos(angle)
    nose = 50.0 + 0.5 * 40.0 * np.sin(angle)
    return (
        (50.0 - half, 40.0),
        (50.0 + half, 40.0),
        (nose, 60.0),
        (50.0 - half / 2, 80.0),
        (50.0 + half / 2, 80.0),
    )


def test_a_face_looking_straight_ahead_scores_full_and_one_in_profile_scores_nothing() -> None:
    assert quality.frontality(FRONT_ON) == pytest.approx(1.0)
    assert quality.frontality(IN_PROFILE) == pytest.approx(0.0)


def test_a_head_turned_past_a_three_quarter_view_is_measured_rather_than_written_off() -> None:
    assert quality.frontality(turned(40.0)) > quality.MIN_FRONTALITY
    assert quality.frontality(turned(50.0)) > 0.0
    assert quality.frontality(turned(65.0)) > 0.0


def test_the_angle_measure_keeps_ranking_past_the_point_the_old_one_flattened() -> None:
    readings = [quality.frontality(turned(d)) for d in (45.0, 60.0, 75.0, 89.0)]

    assert readings == sorted(readings, reverse=True)
    assert all(nearer > further for nearer, further in itertools.pairwise(readings))
    assert readings[-1] == pytest.approx(0.0, abs=0.02)


def test_a_tilted_head_is_not_mistaken_for_a_turned_one() -> None:
    angle = np.radians(25.0)
    turn = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    tilted = tuple(tuple(turn @ np.array(point)) for point in FRONT_ON)

    assert quality.frontality(tilted) == pytest.approx(1.0, abs=1e-6)


def test_landmarks_that_cannot_describe_an_arrangement_score_nothing() -> None:
    assert quality.frontality(((0.0, 0.0), (0.0, 0.0))) == 0.0
    assert quality.frontality(((1.0, 1.0), (1.0, 1.0), (1.0, 1.0))) == 0.0
    assert quality.frontality(((0.0, 0.0),) * 5) == 0.0
    flat = ((30.0, 40.0), (70.0, 40.0), (50.0, 40.0), (35.0, 40.0), (65.0, 40.0))
    assert quality.frontality(flat) == 0.0


def test_a_face_the_detector_gave_only_three_points_for_is_refused_rather_than_guessed_at() -> None:
    assert quality.frontality(FRONT_ON[:3]) == 0.0


def test_a_good_face_is_accepted_with_no_reason_to_give() -> None:
    verdict = quality.assess(Box(x=0, y=0, width=120, height=120), FRONT_ON, sharp_chip())

    assert verdict.accepted is True
    assert verdict.reason is None
    assert 0.0 < verdict.score <= 1.0


def test_a_face_too_few_pixels_across_is_refused_and_the_message_says_how_few() -> None:
    verdict = quality.assess(Box(x=0, y=0, width=20, height=20), FRONT_ON, sharp_chip())

    assert verdict.accepted is False
    assert verdict.reason is not None
    assert "20 pixels" in verdict.reason


def test_a_blurred_face_is_refused_and_says_so() -> None:
    verdict = quality.assess(Box(x=0, y=0, width=120, height=120), FRONT_ON, flat_chip())

    assert verdict.accepted is False
    assert verdict.reason == "the face is too blurry"


def test_a_face_turned_away_from_the_camera_is_refused_and_says_so() -> None:
    verdict = quality.assess(Box(x=0, y=0, width=120, height=120), IN_PROFILE, sharp_chip())

    assert verdict.accepted is False
    assert verdict.reason == "the face is turned too far from the camera"


def test_a_face_cut_mostly_from_outside_the_frame_is_refused_and_says_so() -> None:
    verdict = quality.assess(
        Box(x=0, y=0, width=120, height=120), FRONT_ON, sharp_chip(), containment=0.4
    )

    assert verdict.accepted is False
    assert verdict.reason == "part of the face is outside the picture"


def test_a_square_that_only_grazes_the_edge_is_still_accepted() -> None:
    verdict = quality.assess(
        Box(x=0, y=0, width=120, height=120), FRONT_ON, sharp_chip(), containment=0.95
    )

    assert verdict.accepted is True


def test_how_much_was_invented_is_carried_on_the_verdict() -> None:
    verdict = quality.assess(
        Box(x=0, y=0, width=120, height=120), FRONT_ON, sharp_chip(), containment=0.9
    )

    assert verdict.containment == pytest.approx(0.9)


def test_the_bar_can_be_lowered_for_a_deeper_look() -> None:
    box = Box(x=0, y=0, width=36, height=36)

    assert quality.assess(box, FRONT_ON, sharp_chip()).accepted is False
    assert quality.assess(box, FRONT_ON, sharp_chip(), min_pixels=32).accepted is True


def test_failing_badly_on_one_measure_cannot_be_made_up_for_by_the_other_two() -> None:
    enormous_but_turned_away = quality.score(pixels=2000, sharp=1000.0, front=0.0)

    assert enormous_but_turned_away == 0.0


def test_a_bigger_sharper_more_front_on_face_scores_higher() -> None:
    modest = quality.score(pixels=60, sharp=100.0, front=0.6)
    better = quality.score(pixels=180, sharp=400.0, front=0.95)

    assert better > modest


def test_being_beyond_enormous_stops_helping() -> None:
    assert quality.score(pixels=200, sharp=500.0, front=1.0) == pytest.approx(1.0)
    assert quality.score(pixels=4000, sharp=9000.0, front=1.0) == pytest.approx(1.0)


def test_a_negative_measurement_does_not_produce_a_negative_score() -> None:
    assert quality.score(pixels=100, sharp=-5.0, front=0.5) == 0.0


def test_a_whole_square_beats_the_same_face_cut_off_at_the_side() -> None:
    whole = quality.score(pixels=150, sharp=400.0, front=0.9)
    clipped = quality.score(pixels=150, sharp=400.0, front=0.9, containment=0.8)

    assert clipped < whole


def test_a_square_measured_without_being_warped_is_not_penalised() -> None:
    assert quality.score(pixels=150, sharp=400.0, front=0.9) == quality.score(
        pixels=150, sharp=400.0, front=0.9, containment=1.0
    )


def test_a_face_is_measured_down_its_long_axis_rather_than_across_its_narrow_one() -> None:
    tall = Box(x=0, y=0, width=78, height=112)

    assert tall.long_side == 112
    assert tall.short_side == 78


def test_a_web_sized_portrait_face_clears_the_floor() -> None:
    measured = quality.assess(Box(x=0, y=0, width=78, height=112), FRONT_ON, sharp_chip())

    assert measured.pixels == 112
    assert measured.accepted, measured.reason


def test_a_face_that_is_small_on_both_axes_is_still_refused() -> None:
    measured = quality.assess(Box(x=0, y=0, width=60, height=70), FRONT_ON, sharp_chip())

    assert not measured.accepted
    assert measured.reason is not None and "pixels wide, and the minimum is" in measured.reason


def test_how_firmly_the_recognizer_answered_multiplies_the_score() -> None:
    firm = quality.score(200, 500.0, 1.0, 1.0, 1.0)
    weak = quality.score(200, 500.0, 1.0, 1.0, 0.25)

    assert weak == pytest.approx(firm * 0.25)


def test_a_face_measured_without_a_description_scores_as_it_always_did() -> None:
    assert quality.score(200, 500.0, 1.0, 1.0) == quality.score(200, 500.0, 1.0, 1.0, 1.0)


def test_assess_carries_the_raw_length_through_rather_than_only_the_term() -> None:
    verdict = quality.assess(
        Box(x=0, y=0, width=120, height=120),
        FRONT_ON,
        sharp_chip(),
        strength=18.4,
        recognisability=0.6,
    )

    assert verdict.strength == pytest.approx(18.4)


def _a_verdict(score: float = 0.8, accepted: bool = True, reason: str | None = None) -> Quality:
    return Quality(
        pixels=200, sharpness=500.0, frontality=1.0, score=score, accepted=accepted, reason=reason
    )


def test_agreeing_with_the_rest_of_an_appearance_leaves_a_face_exactly_where_it_was() -> None:
    assert quality.with_agreement(_a_verdict(), 1.0).score == pytest.approx(0.8)


def test_agreeing_with_nothing_costs_a_face_the_whole_weight_and_no_more() -> None:
    worst = quality.with_agreement(_a_verdict(), 0.0)

    assert worst.score == pytest.approx(0.8 * (1.0 - quality.AGREEMENT_WEIGHT))
    assert quality.AGREEMENT_WEIGHT <= 0.2


def test_a_description_pointing_away_from_its_own_appearance_is_clamped_not_inverted() -> None:
    assert (
        quality.with_agreement(_a_verdict(), -1.0).score
        == quality.with_agreement(_a_verdict(), 0.0).score
    )


def test_disagreeing_with_an_appearance_cannot_refuse_a_face() -> None:
    refused = quality.with_agreement(_a_verdict(accepted=True), -1.0)

    assert refused.accepted is True
    assert refused.reason is None


def test_a_face_already_refused_stays_refused_with_its_reason_intact() -> None:
    kept = quality.with_agreement(_a_verdict(accepted=False, reason="too blurred"), 1.0)

    assert kept.accepted is False
    assert kept.reason == "too blurred"


def test_every_refusal_is_coded_by_the_check_that_wrote_its_sentence() -> None:
    small = quality.assess(Box(x=0, y=0, width=20, height=20), FRONT_ON, sharp_chip())
    blurred = quality.assess(Box(x=0, y=0, width=120, height=120), FRONT_ON, flat_chip())
    away = quality.assess(Box(x=0, y=0, width=120, height=120), IN_PROFILE, sharp_chip())

    assert (small.failed, blurred.failed) == (Finding.TOO_SMALL, Finding.TOO_BLURRED)
    assert away.failed is Finding.TURNED_AWAY
    assert away.reason == "the face is turned too far from the camera"
    assert (
        quality.assess(Box(x=0, y=0, width=120, height=120), FRONT_ON, sharp_chip()).failed is None
    )


@pytest.mark.parametrize(
    ("failed", "frontality", "containment", "kept"),
    [
        (Finding.TURNED_AWAY, 0.2, 1.0, True),
        (Finding.TURNED_AWAY, 0.0, 1.0, False),
        (Finding.TURNED_AWAY, 0.2, 0.5, False),
        (Finding.TOO_BLURRED, 0.9, 1.0, False),
        (None, 0.9, 1.0, False),
    ],
)
def test_only_a_face_refused_for_its_angle_alone_is_kept_to_be_asked_about(
    failed: Finding | None, frontality: float, containment: float, kept: bool
) -> None:
    measured = Quality(
        pixels=300,
        sharpness=800.0,
        frontality=frontality,
        score=0.1,
        accepted=failed is None,
        containment=containment,
        failed=failed,
    )

    assert quality.asked_only(measured) is kept
