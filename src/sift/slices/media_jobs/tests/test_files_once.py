# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pass's row counts files, each once: its parts are made for the same files, so a library of
242,143 files is never "of 484,281"; and a Smart Search switch-over counts its own second pass,
never the first description and the second added together."""

from __future__ import annotations

from sift.kernel.jobs.families import Family
from sift.slices.media_jobs.activity_families import files_once, files_waiting
from sift.slices.media_jobs.activity_wire import PartOfWork

BOTH = ["face_scan", "watermark_read"]


def _part(job_type: str, done: int, total: int, *, on: bool = True) -> PartOfWork:
    return PartOfWork(type=job_type, caption=job_type, done=done, total=total, on=on)


def test_identify_counts_each_file_once_and_a_file_is_done_when_every_part_is() -> None:
    """The figures of an import's night: faces and watermarks over the same files. Added, they
    read 457,050 of 484,281 in a library of 242,143 files."""
    parts = [_part("face_scan", 228_529, 242_143), _part("watermark_read", 228_521, 242_138)]
    assert files_once(Family.IDENTIFY, parts, 457_050, 484_281) == (228_526, 242_143)


def test_generate_counts_its_files_not_its_pictures() -> None:
    """Every file wants a thumbnail; only videos want a preview and a strip."""
    parts = [
        _part("thumbnail", 229_485, 242_143),
        _part("preview", 15_800, 20_270),
        _part("sprite", 15_797, 20_270),
    ]
    assert files_once(Family.GENERATE, parts, 261_082, 282_683) == (229_485, 242_143)


def test_a_switch_over_counts_its_own_pass_alone() -> None:
    """Describing again beside the old descriptions: 249,677 of 471,405 was the first description's
    count and the second's added. The row is the second pass over the files described."""
    parts = [
        _part("semantic_describe", 229_263, 242_142),
        _part("semantic_describe_beside", 20_414, 229_263),
    ]
    assert files_once(Family.SEMANTIC, parts, 249_677, 471_405) == (20_414, 229_263)


def test_what_a_switch_over_has_left_is_its_own_files_alone() -> None:
    """12,879 new files wait for a first description beside it: added to what is left, the row
    said 20,414 of 242,142 files while Settings said 20,414 of 229,263."""
    parts = [
        _part("semantic_describe", 229_263, 242_142),
        _part("semantic_describe_beside", 20_414, 229_263),
    ]
    priced = ["semantic_describe", "semantic_describe_beside"]
    standing = {"semantic_describe": 12_879, "semantic_describe_beside": 40}
    assert files_waiting(Family.SEMANTIC, parts, 221_728.0, priced, standing) == (208_849, 40)


def test_a_switch_over_with_every_file_described_leaves_the_row_to_the_new_ones() -> None:
    first = _part("semantic_describe", 90, 100)
    again = _part("semantic_describe_beside", 90, 90)
    priced = ["semantic_describe", "semantic_describe_beside"]
    assert files_once(Family.SEMANTIC, [first, again], 180, 190) == (90, 100)
    assert files_waiting(Family.SEMANTIC, [first, again], 10.0, priced, {}) == (10, 0)
    all_done = [_part("semantic_describe", 100, 100), again]
    assert files_once(Family.SEMANTIC, all_done, 190, 190) == (90, 90)


def test_smart_search_with_no_switch_over_is_its_own_count() -> None:
    parts = [_part("semantic_describe", 229_263, 242_142)]
    assert files_once(Family.SEMANTIC, parts, 229_263, 242_142) == (229_263, 242_142)


def test_a_part_switched_off_or_alone_leaves_the_count_as_it_is() -> None:
    off = [_part("face_scan", 10, 20), _part("watermark_read", 0, 0, on=False)]
    assert files_once(Family.IDENTIFY, off, 10, 20) == (10, 20)
    beside_off = [_part("face_scan", 10, 20), _part("watermark_read", 5, 20, on=False)]
    assert files_once(Family.IDENTIFY, beside_off, 15, 40) == (15, 40)
    # A part that is not a product of the same files is no part of a file: summed as before.
    mixed = [_part("face_scan", 10, 20), _part("probe", 5, 20)]
    assert files_once(Family.IDENTIFY, mixed, 15, 40) == (15, 40)
    # A pass with no parts of its own keeps its count.
    assert files_once(Family.SCAN, [], 30, 40) == (30, 40)


def test_identify_says_its_waiting_files_once_and_not_its_faces_and_watermarks_added() -> None:
    """6,563 files want faces and 6,565 want watermarks, the same files: 13,128 added. What waits
    for the task is the most one part has standing, never past the files left."""
    parts = [_part("face_scan", 0, 6_563), _part("watermark_read", 0, 6_565)]
    standing = {"face_scan": 6_556, "watermark_read": 6_558}

    assert files_waiting(Family.IDENTIFY, parts, 13_128.0, BOTH, standing) == (6_565, 6_558)
    everything = {"face_scan": 9_000, "watermark_read": 9_000}
    assert files_waiting(Family.IDENTIFY, parts, 13_128.0, BOTH, everything) == (6_565, 6_565)


def test_a_pass_of_one_part_or_of_a_second_pass_keeps_its_own_count() -> None:
    one = [_part("face_scan", 10, 57)]
    assert files_waiting(Family.IDENTIFY, one, 47.0, ["face_scan"], {"face_scan": 40}) == (47, 40)
    again = [_part("semantic_describe", 5, 20), _part("thumbnail", 5, 20)]
    assert files_waiting(Family.SEMANTIC, again, 30.0, ["thumbnail"], {"thumbnail": 50}) == (30, 30)
    # Parts a press narrowed to fewer files than any one part has left: never more than is left.
    parts = [_part("face_scan", 0, 100), _part("watermark_read", 0, 100)]
    assert files_waiting(Family.IDENTIFY, parts, 8.0, BOTH, {}) == (8, 0)
