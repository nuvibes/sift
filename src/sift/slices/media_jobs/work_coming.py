# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping

from sift.kernel.content.identity_counts import UNREAD_KINDS
from sift.kernel.jobs.families import LONG_PASSES, PRODUCT_FAMILIES, PRODUCT_TYPES
from sift.kernel.jobs.queue_rows import FilesToRead
from sift.slices.media_jobs.activity_wire import KindOfWork
from sift.slices.media_jobs.job_types import PROBE


def with_unread(
    work: Mapping[str, KindOfWork],
    kinds: Mapping[str, Mapping[str, float]],
    unread: FilesToRead,
) -> tuple[dict[str, KindOfWork], dict[str, dict[str, float]]]:
    added = dict(work)
    mixed = {job_type: dict(mix) for job_type, mix in kinds.items()}
    for key, job_type in (("", PROBE), *PRODUCT_TYPES.items()):
        kind = work.get(job_type)
        if kind is None or kind.waiting is None or not (kind.total or job_type == PROBE):
            continue
        wanted = UNREAD_KINDS.get(key)
        coming = {one: n for one, n in unread.by_kind.items() if wanted is None or one in wanted}
        files = round(sum(coming.values()))
        if files <= 0 or (key and PRODUCT_FAMILIES[key] not in LONG_PASSES):
            continue
        added[job_type] = kind.model_copy(
            update={"waiting": kind.waiting + files, "total": (kind.total or 0) + files}
        )
        mix = mixed.setdefault(job_type, {})
        for one, n in coming.items():
            mix[one] = mix.get(one, 0.0) + n
    return added, mixed


def less_standing(
    work: Mapping[str, KindOfWork],
    kinds: Mapping[str, Mapping[str, float]],
    standing: Mapping[str, int],
    arriving: Mapping[str, Mapping[str, float]],
) -> tuple[dict[str, KindOfWork], dict[str, Mapping[str, float]]]:
    coming = {
        one: kind
        if not kind.waiting or not standing.get(one)
        else kind.model_copy(update={"waiting": max(0, kind.waiting - standing[one])})
        for one, kind in work.items()
    }
    return coming, {**kinds, **{one: arriving.get(one, {}) for one, n in standing.items() if n}}
