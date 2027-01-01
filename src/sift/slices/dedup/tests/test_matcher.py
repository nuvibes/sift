# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import random
from typing import Any

import pytest

from sift.kernel.content.duplicates import Fingerprint
from sift.kernel.settings_registry import get_registered
from sift.slices.dedup import LEVEL_KEY
from sift.slices.dedup import matcher as matcher_module
from sift.slices.dedup.matcher import (
    BATCH_PAIRS,
    DEFAULT_ACCURACY,
    FRAME_HEX,
    LEVELS,
    NEAR_FRAME_BITS,
    NEAR_VIDEO_FRAMES,
    VIDEO_FRAMES,
    VIDEO_HEX,
    WIDEST,
    Accuracy,
    Matcher,
    _apart,
    _parsed,
)

pytestmark = pytest.mark.unit

SEED = 20260719


def fresh(seed: int = SEED) -> random.Random:
    return random.Random(seed)


def a_hash(rng: random.Random) -> str:
    return f"{rng.getrandbits(64):016x}"


def nudged(fingerprint: str, bits: int, rng: random.Random) -> str:
    value = int(fingerprint, 16)
    for bit in rng.sample(range(63), bits):
        value ^= 1 << bit
    return f"{value:016x}"


def still(asset_id: str, phash: str, *, digest: str | None = None) -> Fingerprint:
    return Fingerprint(
        asset_id=asset_id,
        identity=digest or f"digest-{asset_id}",
        media_type="image",
        phash=phash,
        videohash=None,
    )


def video(asset_id: str, frames: list[str], *, digest: str | None = None) -> Fingerprint:
    return Fingerprint(
        asset_id=asset_id,
        identity=digest or f"digest-{asset_id}",
        media_type="gif",
        phash=frames[0],
        videohash="".join(frames),
    )


def movie(
    asset_id: str,
    video_phash: str,
    *,
    digest: str | None = None,
    duration_ms: int | None = 210_000,
) -> Fingerprint:
    return Fingerprint(
        asset_id=asset_id,
        identity=digest or f"digest-{asset_id}",
        media_type="video",
        phash=None,
        videohash=None,
        video_phash=video_phash,
        duration_ms=duration_ms,
    )


def frames_of(rng: random.Random, count: int = VIDEO_FRAMES) -> list[str]:
    return [a_hash(rng) for _ in range(count)]


@pytest.mark.parametrize("bits", [0, 1, 4, 8, NEAR_FRAME_BITS])
def test_a_picture_that_went_through_something_is_flagged(bits: int) -> None:
    rng = fresh()
    base = a_hash(rng)
    pairs = Matcher().find([still("a", base), still("b", nudged(base, bits, rng))])

    assert [(pair.asset_a, pair.asset_b, pair.distance) for pair in pairs] == [("a", "b", bits)]
    assert pairs[0].method == "phash"


def test_two_different_pictures_are_not_flagged() -> None:
    rng = fresh()
    stills = [still(f"a{index}", a_hash(rng)) for index in range(200)]

    assert Matcher().find(stills) == []


def test_a_picture_just_past_the_boundary_is_not_flagged() -> None:
    rng = fresh()
    base = a_hash(rng)
    far = nudged(base, NEAR_FRAME_BITS + 1, rng)

    assert Matcher().find([still("a", base), still("b", far)]) == []


def test_two_assets_with_the_same_digest_never_become_a_pair() -> None:
    rng = fresh()
    base = a_hash(rng)
    same = [still("a", base, digest="identical"), still("b", base, digest="identical")]

    assert Matcher().find(same) == []


def test_two_assets_with_different_digests_and_the_same_fingerprint_are_a_pair() -> None:
    rng = fresh()
    base = a_hash(rng)
    pairs = Matcher().find([still("a", base, digest="one"), still("b", base, digest="two")])

    assert len(pairs) == 1
    assert pairs[0].distance == 0


def test_a_photograph_is_never_a_duplicate_of_a_video() -> None:
    rng = fresh()
    shared = a_hash(rng)
    both = [still("picture", shared), video("movie", [shared, *frames_of(rng, VIDEO_FRAMES - 1)])]

    assert Matcher().find(both) == []


def test_a_fingerprint_of_the_wrong_width_is_skipped() -> None:
    rng = fresh()
    short = video("short", frames_of(rng, 29))
    other = video("other", frames_of(rng, 29))

    assert Matcher().find([short, other]) == []


def test_a_re_encoded_video_is_flagged() -> None:
    rng = fresh()
    original = frames_of(rng)
    copy = [nudged(frame, 4, rng) for frame in original]

    pairs = Matcher().find([video("a", original), video("b", copy)])

    assert len(pairs) == 1
    assert pairs[0].method == "videohash"
    assert pairs[0].distance == 0


def test_two_different_videos_are_not_flagged() -> None:
    rng = fresh()

    assert Matcher().find([video("a", frames_of(rng)), video("b", frames_of(rng))]) == []


def test_a_video_with_an_added_intro_is_still_the_same_video() -> None:
    rng = fresh()
    original = frames_of(rng)
    with_intro = frames_of(rng, 5) + original[5:]

    pairs = Matcher().find([video("a", original), video("b", with_intro)])

    assert len(pairs) == 1
    assert pairs[0].distance == 5


def test_a_video_that_differs_by_more_than_a_fifth_is_not_flagged() -> None:
    rng = fresh()
    original = frames_of(rng)
    changed = frames_of(rng, VIDEO_FRAMES - NEAR_VIDEO_FRAMES + 1) + original[7:]

    assert Matcher().find([video("a", original), video("b", changed)]) == []


def test_a_copy_whose_timeline_has_shifted_is_still_found() -> None:
    rng = fresh()
    original = frames_of(rng)
    shifted = original[5:] + frames_of(rng, 5)

    positional = Matcher().find([video("a", original), video("b", shifted)])

    assert len(positional) == 1, "a shifted copy is the case fixed sampling cannot see"
    assert positional[0].distance == 5


def test_candidate_generation_does_not_compare_everything_to_everything() -> None:
    rng = fresh()
    library = [still(f"a{index:06d}", a_hash(rng)) for index in range(10_000)]

    matcher = Matcher()
    matcher.find(library)

    all_pairs = len(library) * (len(library) - 1) // 2
    assert matcher.comparisons < 1_000_000
    assert matcher.comparisons < all_pairs // 40


def test_the_search_still_finds_what_it_is_supposed_to_in_a_large_library() -> None:
    rng = fresh()
    library = [still(f"a{index:06d}", a_hash(rng)) for index in range(10_000)]
    planted = a_hash(rng)
    library.append(still("planted-one", planted))
    library.append(still("planted-two", nudged(planted, NEAR_FRAME_BITS, rng)))

    found = Matcher().find(library)

    assert ("planted-one", "planted-two") in [(pair.asset_a, pair.asset_b) for pair in found]


def test_videos_are_bounded_too_and_not_merely_stills() -> None:
    rng = fresh()
    library = [video(f"v{index:04d}", frames_of(rng)) for index in range(400)]

    matcher = Matcher()
    found = matcher.find(library)

    all_pairs = len(library) * (len(library) - 1) // 2
    assert found == [], "unrelated videos are not duplicates of each other"
    assert matcher.comparisons < all_pairs, (
        "the search costs more than comparing everything to everything, which is the one thing "
        "it must never do"
    )


def test_a_static_video_is_not_a_duplicate_of_everything_it_shares_a_frame_with() -> None:
    rng = fresh()
    held = a_hash(rng)
    other = frames_of(rng)
    other[7] = held

    assert Matcher().find([video("static", [held] * VIDEO_FRAMES), video("movie", other)]) == []


def _frames_apart(first: str, second: str) -> int:
    kept, words = _parsed([first, second], VIDEO_HEX)
    assert kept.tolist() == [0, 1]
    return _apart(words[0], words[1])


def test_frames_pair_off_one_to_one() -> None:
    rng = fresh()
    held = a_hash(rng)
    held_throughout = [held] * VIDEO_FRAMES
    two_thirds = [held if index % 3 else a_hash(rng) for index in range(VIDEO_FRAMES)]

    apart = _frames_apart("".join(held_throughout), "".join(two_thirds))

    assert apart == 10, "twenty of thirty frames pair off, so ten do not"
    assert apart > VIDEO_FRAMES - NEAR_VIDEO_FRAMES, (
        "and that is far enough apart to keep the pair out of the queue"
    )


def test_a_video_pair_is_compared_the_same_way_round_either_way() -> None:
    rng = fresh()
    held = a_hash(rng)
    one = "".join([held] * VIDEO_FRAMES)
    two = "".join(held if index % 3 else a_hash(rng) for index in range(VIDEO_FRAMES))

    assert _frames_apart(one, two) == _frames_apart(two, one)


def test_a_pair_is_written_in_a_settled_order() -> None:
    rng = fresh()
    base = a_hash(rng)
    near = nudged(base, 2, rng)

    forwards = Matcher().find([still("zzz", base), still("aaa", near)])
    backwards = Matcher().find([still("aaa", near), still("zzz", base)])

    assert (forwards[0].asset_a, forwards[0].asset_b) == ("aaa", "zzz")
    assert (backwards[0].asset_a, backwards[0].asset_b) == ("aaa", "zzz")


def test_two_encodes_of_one_video_are_flagged() -> None:
    rng = fresh()
    original = a_hash(rng)
    pairs = Matcher().find([movie("a", original), movie("b", nudged(original, 2, rng))])

    assert [(pair.asset_a, pair.asset_b) for pair in pairs] == [("a", "b")]
    assert pairs[0].method == "video_phash"
    assert pairs[0].distance == 2


def test_two_unrelated_videos_are_left_alone() -> None:
    rng = fresh()
    assert Matcher().find([movie("a", a_hash(rng)), movie("b", a_hash(rng))]) == []


def test_the_scan_files_out_to_the_most_generous_level_and_no_further() -> None:
    rng = fresh()
    original = a_hash(rng)
    edge = WIDEST["video_phash"]

    at_the_edge = Matcher().find([movie("a", original), movie("b", nudged(original, edge, rng))])
    assert len(at_the_edge) == 1, f"the scan should reach {edge} bits"

    just_past = Matcher().find([movie("a", original), movie("b", nudged(original, edge + 1, rng))])
    assert just_past == [], f"the scan should not reach {edge + 1} bits"


@pytest.mark.parametrize(
    ("accuracy", "reach"),
    [(Accuracy.EXACT, 0), (Accuracy.HIGH, 2), (Accuracy.MEDIUM, 4), (Accuracy.LOW, 6)],
)
def test_each_named_level_means_exactly_the_distance_it_says(
    accuracy: Accuracy, reach: int
) -> None:
    assert LEVELS["video_phash"][accuracy] == reach


def test_the_outer_edge_differs_per_kind_and_is_what_the_scan_files_to() -> None:
    assert WIDEST == {"phash": NEAR_FRAME_BITS, "video_phash": 6, "videohash": 6}
    assert WIDEST["videohash"] == VIDEO_FRAMES - NEAR_VIDEO_FRAMES
    for kind, table in LEVELS.items():
        assert table[Accuracy.LOW] == WIDEST[kind], (
            f"{kind}'s loosest level is not what it files to"
        )
        assert table[Accuracy.EXACT] == 0, f"{kind} should call bit-for-bit exact"


def test_the_default_is_the_middle_level() -> None:
    assert DEFAULT_ACCURACY is Accuracy.MEDIUM
    assert LEVELS["video_phash"][DEFAULT_ACCURACY] == 4


def test_videos_of_very_different_lengths_are_filed_with_the_gap_recorded() -> None:
    rng = fresh()
    original = a_hash(rng)
    close = nudged(original, 2, rng)

    together = Matcher().find(
        [movie("a", original, duration_ms=210_000), movie("b", close, duration_ms=210_000)]
    )
    apart = Matcher().find(
        [movie("a", original, duration_ms=210_000), movie("b", close, duration_ms=600_000)]
    )

    assert [pair.duration_gap_ms for pair in together] == [0]
    assert [pair.duration_gap_ms for pair in apart] == [390_000]


def test_a_few_seconds_of_difference_is_still_the_same_video() -> None:
    rng = fresh()
    original = a_hash(rng)
    pairs = Matcher().find(
        [
            movie("a", original, duration_ms=1_468_000),
            movie("b", nudged(original, 2, rng), duration_ms=1_476_000),
        ]
    )
    assert [pair.duration_gap_ms for pair in pairs] == [8_000]


def test_a_video_of_unknown_length_records_no_gap_rather_than_zero() -> None:
    rng = fresh()
    original = a_hash(rng)
    pairs = Matcher().find(
        [movie("a", original, duration_ms=None), movie("b", nudged(original, 2, rng))]
    )
    assert [pair.duration_gap_ms for pair in pairs] == [None]


def test_the_scan_itself_applies_no_length_rule_at_all() -> None:
    rng = fresh()
    original = a_hash(rng)
    pairs = Matcher().find(
        [
            movie("a", original, duration_ms=1_000),
            movie("b", nudged(original, 2, rng), duration_ms=9_000_000),
        ]
    )
    assert [pair.duration_gap_ms for pair in pairs] == [8_999_000]


def test_a_video_not_yet_fingerprinted_is_skipped_rather_than_compared() -> None:
    rng = fresh()
    frames = frames_of(rng)

    def before_the_change(asset_id: str) -> Fingerprint:
        return Fingerprint(
            asset_id=asset_id,
            identity=f"digest-{asset_id}",
            media_type="video",
            phash=frames[0],
            videohash="".join(frames),
            video_phash=None,
            duration_ms=210_000,
        )

    assert Matcher().find([before_the_change("old"), before_the_change("twin")]) == []


def test_a_video_whose_whole_video_fingerprint_is_the_wrong_width_is_skipped() -> None:
    rng = fresh()
    frames = frames_of(rng)
    too_wide = "".join(frames)

    assert len(too_wide) != FRAME_HEX
    assert Matcher().find([movie("one", too_wide), movie("two", too_wide)]) == []


def test_the_three_kinds_are_never_compared_against_each_other() -> None:
    rng = fresh()
    shared = a_hash(rng)
    frames = frames_of(rng)
    frames[0] = shared

    pairs = Matcher().find([still("photo", shared), video("loop", frames), movie("video", shared)])

    assert pairs == []


def test_two_copies_of_the_same_bytes_are_not_a_near_duplicate() -> None:
    rng = fresh()
    original = a_hash(rng)
    same = [movie("a", original, digest="same"), movie("b", original, digest="same")]
    assert Matcher().find(same) == []


def _every_pair(rows: list[Fingerprint], column: str, reach: int) -> set[tuple[str, str, int]]:
    found = set()
    for later, row in enumerate(rows):
        for earlier in rows[:later]:
            bits = (int(getattr(row, column), 16) ^ int(getattr(earlier, column), 16)).bit_count()
            if bits <= reach and row.identity != earlier.identity:
                first, second = sorted((row.asset_id, earlier.asset_id))
                found.add((first, second, bits))
    return found


def _clustered(rng: random.Random, make: Any, count: int) -> list[Any]:
    rows = []
    for family in range(count):
        base = a_hash(rng)
        rows.append(make(f"f{family:03d}-0", base))
        for copy, bits in enumerate(range(NEAR_FRAME_BITS + 3), start=1):
            rows.append(make(f"f{family:03d}-{copy}", nudged(base, bits, rng)))
    crowd = rng.getrandbits(16)
    rows.extend(
        make(f"crowd-{one:03d}", f"{(rng.getrandbits(48) << 16) | crowd:016x}") for one in range(60)
    )
    rows.append(make("twin-a", rows[0].phash or rows[0].video_phash))
    rng.shuffle(rows)
    return rows


@pytest.mark.parametrize("batch", [BATCH_PAIRS, 3])
def test_the_block_search_finds_exactly_what_comparing_every_pair_finds(
    batch: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(matcher_module, "BATCH_PAIRS", batch)
    rng = fresh()
    stills = _clustered(rng, still, 20)
    movies = _clustered(rng, lambda name, value: movie(name, value), 20)

    found = Matcher().find(stills + movies)

    def seen(method: str) -> set[tuple[str, str, int]]:
        return {(p.asset_a, p.asset_b, p.distance) for p in found if p.method == method}

    assert seen("phash") == _every_pair(stills, "phash", WIDEST["phash"])
    assert seen("video_phash") == _every_pair(movies, "video_phash", WIDEST["video_phash"])
    assert len(found) == len({(p.asset_a, p.asset_b, p.method) for p in found}), "each pair once"


def test_pairs_come_in_scan_order() -> None:
    rng = fresh()
    base = a_hash(rng)
    rows = [still(f"s{one}", nudged(base, one % 3, rng)) for one in range(5)]

    found = Matcher().find(rows)

    assert [(p.asset_a, p.asset_b) for p in found] == [
        ("s0", "s1"),
        ("s0", "s2"),
        ("s1", "s2"),
        ("s0", "s3"),
        ("s1", "s3"),
        ("s2", "s3"),
        ("s0", "s4"),
        ("s1", "s4"),
        ("s2", "s4"),
        ("s3", "s4"),
    ]


def test_nothing_to_compare_finds_nothing() -> None:
    matcher = Matcher()
    rows = [still("a", "zzzzzzzzzzzzzzzz"), still("b", "zzzzzzzzzzzzzzzz")]

    assert matcher.find([]) == []
    assert matcher.find(rows) == []
    assert matcher.comparisons == 0


def test_a_loop_shares_frames_with_many_and_is_only_paired_where_enough_pair_off() -> None:
    rng = fresh()
    held = a_hash(rng)
    original = [held] * 6 + frames_of(rng, VIDEO_FRAMES - 6)
    close = original[:NEAR_VIDEO_FRAMES] + frames_of(rng, VIDEO_FRAMES - NEAR_VIDEO_FRAMES)
    short = original[: NEAR_VIDEO_FRAMES - 1] + frames_of(rng, VIDEO_FRAMES - NEAR_VIDEO_FRAMES + 1)
    matcher = Matcher()

    found = matcher.find([video("a", original), video("b", close), video("c", short)])

    assert [(p.asset_a, p.asset_b, p.distance) for p in found] == [("a", "b", 6)]
    assert matcher.comparisons == 1


def test_two_loops_of_the_same_two_frames_in_other_measures_are_compared_and_turned_down() -> None:
    rng = fresh()
    one, two = a_hash(rng), a_hash(rng)
    matcher = Matcher()

    found = matcher.find([video("a", [one] * 15 + [two] * 15), video("b", [one] * 25 + [two] * 5)])

    assert found == []
    assert matcher.comparisons == 1
    assert _frames_apart("".join([one] * 15 + [two] * 15), "".join([one] * 25 + [two] * 5)) == 10


def test_the_dial_says_the_four_words_the_list_says() -> None:
    declared = get_registered(LEVEL_KEY)
    assert declared is not None and declared.choice_labels == (
        "Exact: looks the same",
        "High: almost identical",
        "Medium: very similar",
        "Low: similar",
    )
