# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pass's row counts files, each once: its parts are made for the same files, so a library of
242,143 files is never "of 484,281"; and a Smart Search switch-over counts its own second pass,
never the first description and the second added together."""

from __future__ import annotations

from sift.kernel.jobs.families import Family
from sift.slices.media_jobs.activity_families import files_once
from sift.slices.media_jobs.activity_wire import PartOfWork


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
