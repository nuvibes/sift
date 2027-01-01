# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import NamedTuple

from sift.kernel.jobs.families import PRODUCT_TYPES, Family
from sift.kernel.jobs.frames_read import frames_each
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.queue_rows import LiveProducts, LiveWork
from sift.kernel.jobs.registry import counted_alike
from sift.kernel.jobs.time_left import ANY_KIND, Key

Lengths = Mapping[str, Mapping[int, int]]


def frames_left(
    lines: Sequence[LiveProducts | LiveWork], lengths: Lengths, ledger: Ledger
) -> dict[Key, float]:
    brought: dict[str, LiveProducts | LiveWork] = {}
    for line in lines:
        for key in line.products:
            job_type = PRODUCT_TYPES.get(key, "")
            if job_type not in brought or brought[job_type].count < line.count:
                brought[job_type] = line
    found: dict[Key, float] = {}
    for one in {*brought, *lengths}:
        by = brought.get(one)
        task, products = (one, None) if by is None else (by.type, by.products)
        each = frames_each(task, products, lengths.get(one, {}))
        found[(one, "video")] = each or ledger.frames_each((task, "video"))
        found[(one, ANY_KIND)] = ledger.frames_each((task, ANY_KIND))
    return found


def by_frames(
    left: Mapping[Key, float], frames: Mapping[Key, float], ledger: Ledger
) -> dict[Key, float]:
    return {
        key: n * (frames[key] if key in frames else ledger.frames_each(key))
        for key, n in left.items()
    }


class VideoLengths(NamedTuple):
    left: Lengths
    arriving: Lengths

    def where(self, standing: Mapping[str, int]) -> Lengths:
        return {
            **self.left,
            **{one: self.arriving.get(one, {}) for one, n in standing.items() if n},
        }


def at_their_like(
    prices: Mapping[Key, float], own: Mapping[Family, Mapping[Key, float]]
) -> dict[Key, float]:
    found = dict(prices)
    known = {job_type for job_type, _kind in prices}
    for job_type in {one for mine in own.values() for one, _kind in mine} - known:
        like = [
            prices[(one, ANY_KIND)] for one in counted_alike(job_type) if (one, ANY_KIND) in prices
        ]
        if like:
            found[(job_type, ANY_KIND)] = max(like)
    return found
