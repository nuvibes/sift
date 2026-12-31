# SPDX-License-Identifier: AGPL-3.0-or-later
"""The frames a task reads of a video, by its products and the video's length."""

from __future__ import annotations

import pytest

from sift.kernel.jobs import register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.frames_read import frames_each, frames_read

pytestmark = pytest.mark.usefixtures("clean_handlers")


async def _nothing(_context: object) -> None:
    return None


@pytest.mark.parametrize(
    ("job_type", "products", "seconds", "frames"),
    [
        ("identify_file", ("meaning",), 11, 11),
        # The describing ladder thins out past 20 s; a face pass's count never falls.
        ("identify_file", ("meaning",), 30, 10),
        ("identify_file", ("faces", "meaning"), 30, 20),
        ("face_scan", None, 3600, 30),
        ("fingerprint_file", None, 2, 2),
        # One frame of a video of any length.
        ("watermark_read", None, 3600, 1),
        ("thumbnail", None, 3600, 1),
        ("probe", None, 3600, 1),
        # A length nobody read.
        ("face_scan", None, None, 1),
    ],
)
def test_a_task_reads_the_frames_its_products_are_made_from(
    job_type: str, products: tuple[str, ...] | None, seconds: int | None, frames: int
) -> None:
    assert frames_read(job_type, products, seconds and seconds * 1000) == frames


def test_describing_beside_the_models_in_use_reads_what_describing_does() -> None:
    register_handler("describe_beside", _nothing, name="Describing", family=Family.SEMANTIC)
    assert frames_read("describe_beside", None, 11_000) == 11


def test_the_videos_left_read_as_many_each_as_their_lengths_say() -> None:
    assert frames_each("face_scan", None, {4: 3, 12: 1}) == 6.0
    assert frames_each("face_scan", None, {}) is None
