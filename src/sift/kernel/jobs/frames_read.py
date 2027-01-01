# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterable, Mapping

from sift.kernel.jobs.families import Family, products_of
from sift.kernel.jobs.registry import registered_families
from sift.kernel.sampling import face_moments, sample_frames

DESCRIBED = "meaning"
_ALL_THROUGH = frozenset({"faces", "sprites", "fingerprints"})


def frames_read(job_type: str, products: Iterable[str] | None, duration_ms: int | None) -> int:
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
    videos = sum(lengths.values())
    if videos <= 0:
        return None
    made = tuple(products) if products is not None else None
    read = sum(n * frames_read(job_type, made, seconds * 1000) for seconds, n in lengths.items())
    return read / videos
