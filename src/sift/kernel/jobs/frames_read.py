# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many frames a task reads of a video: what its cost goes by, where a video's length does."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from sift.kernel.jobs.families import Family, products_of
from sift.kernel.jobs.registry import registered_families
from sift.kernel.sampling import face_moments, sample_frames

#: Smart Search's product, read at the sampler's own ladder.
DESCRIBED = "meaning"
#: The products read at moments all through a video, their count held as a face pass's is. A
#: thumbnail, a hover preview and a watermark read about as much of a long video as of a short one.
_ALL_THROUGH = frozenset({"faces", "sprites", "fingerprints"})


def frames_read(job_type: str, products: Iterable[str] | None, duration_ms: int | None) -> int:
    """The frames a task of this type, making these `products`, reads of a video this long; 1 for
    work that costs about the same at any length, and for a video of no known length."""
    if not duration_ms or duration_ms <= 0:
        return 1
    made = {*(products or products_of(job_type=job_type))}
    if not made and registered_families().get(job_type) is Family.SEMANTIC:
        made = {DESCRIBED}
    found = 1
    if made & _ALL_THROUGH:
        found = face_moments(duration_ms)
    if DESCRIBED in made:
        found = max(found, len(sample_frames(duration_ms)))
    return found


def frames_each(
    job_type: str, products: Iterable[str] | None, lengths: Mapping[int, int]
) -> float | None:
    """The mean frames such a task reads of these videos, counted by their length in seconds; None
    for no videos."""
    videos = sum(lengths.values())
    if videos <= 0:
        return None
    made = tuple(products) if products is not None else None
    read = sum(n * frames_read(job_type, made, seconds * 1000) for seconds, n in lengths.items())
    return read / videos
