# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each number on Concurrency's page stands at: a person's own, or what Automatic uses."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from sift.kernel import measured
from sift.kernel.hardware import HardwareReport
from sift.kernel.lanes import NETWORK_READS_AT_A_TIME
from sift.kernel.measured import Automatic
from sift.slices import faces, performance

#: The settings read to say it, as `automatic_numbers` takes them.
READ_FOR_IT = (
    performance.WORKER_COUNT_KEY,
    performance.GENERATION_LIMIT_KEY,
    performance.SCAN_LIMIT_KEY,
    performance.SHARE_READS_KEY,
    faces.BUDGET_KEY,
    faces.CORE_SHARE_KEY,
    faces.THREAD_COUNT_KEY,
)


def automatic_numbers(
    values: Mapping[str, Any], *, hardware: HardwareReport, shares: Sequence[int]
) -> dict[str, Automatic]:
    """What Automatic uses now for each ceiling, by setting, at the full worker count (eco mode
    keeps to a share of it). `values` are the stored settings and `shares` the files each measured
    network share is read at. The one place these numbers are worked out for a screen: a division
    of the workers that decides them another way answers here."""
    workers = performance.resolve_worker_count(values.get(performance.WORKER_COUNT_KEY), hardware)
    auto = performance.AUTOMATIC
    share = faces.resolve_core_share(performance.AUTOMATIC)
    recognized = measured.number(faces.CORE_SHARE_KEY) is not None
    return {
        performance.WORKER_COUNT_KEY: Automatic(
            performance.resolve_worker_count(auto, hardware),
            measured=measured.number(performance.WORKER_COUNT_KEY) is not None,
        ),
        performance.GENERATION_LIMIT_KEY: Automatic(
            performance.resolve_generation_limit(auto, workers),
            measured=measured.number(performance.GENERATION_LIMIT_KEY) is not None,
        ),
        # The benchmark reads no folder scans: a share of the tasks, whose number it measured.
        performance.SCAN_LIMIT_KEY: Automatic(performance.resolve_scan_share(auto, workers)),
        performance.SHARE_READS_KEY: Automatic(
            min(shares, default=NETWORK_READS_AT_A_TIME),
            highest=max(shares) if len(set(shares)) > 1 else None,
            measured=bool(shares),
        ),
        faces.CORE_SHARE_KEY: Automatic(share, measured=recognized),
        faces.THREAD_COUNT_KEY: Automatic(
            faces.scans_at_once(
                budget="share", core_share=performance.AUTOMATIC, threads=0, workers=workers
            ),
            measured=recognized,
        ),
    }


def in_force(values: Mapping[str, Any], automatic: Mapping[str, Automatic]) -> dict[str, int]:
    """Each setting's number: the one a person set, or what Automatic uses. Recognition's is its
    share, or its fixed number where that is what it goes by. Shares read at different numbers
    have no one number, so theirs is left out."""
    fixed = values.get(faces.BUDGET_KEY) == "threads" and int(values[faces.THREAD_COUNT_KEY]) > 0
    unused = faces.CORE_SHARE_KEY if fixed else faces.THREAD_COUNT_KEY
    return {
        key: int(values[key]) or one.number
        for key, one in automatic.items()
        if key != unused and (int(values[key]) or one.highest is None)
    }


class NumbersInForce:
    """The two readings: the settings screen's (`automatic`), and the benchmark's (`__call__`)."""

    def __init__(
        self,
        *,
        hardware: HardwareReport,
        get_app: Callable[[str], Awaitable[Any]],
        rates: Callable[[], Awaitable[performance.MachineRates | None]],
    ) -> None:
        self._hardware = hardware
        self._get_app = get_app
        self._rates = rates

    async def automatic(self, values: Mapping[str, Any]) -> dict[str, Automatic]:
        kept = await self._rates()
        shares = kept.share_reads() if kept is not None else ()
        return automatic_numbers(values, hardware=self._hardware, shares=shares)

    async def __call__(self) -> dict[str, int]:
        values = {key: await self._get_app(key) for key in READ_FOR_IT}
        return in_force(values, await self.automatic(values))
