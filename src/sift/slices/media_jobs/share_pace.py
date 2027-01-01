# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast

from sift.kernel import lanes
from sift.kernel.content.library import LibraryStore

PACED_BY_SHARE = "The network share with {folders} is limiting the speed of this task."
NOT_ANSWERING = (
    "Sift can't connect to the drive or network share with {folders}. Tasks that use"
    " its files wait until it's back."
)
NAMED_FOLDERS = 2

PACE_WINDOW_SECONDS = 60.0
PACE_WAITED_SHARE = 0.5


class ShareWaits:
    def __init__(self, waits: tuple[str, ...] = ("urgent_wait_seconds", "ordinary_wait_seconds")):
        self._waits = waits
        self._seen: deque[tuple[float, dict[str, float]]] = deque()

    def busiest(self, readings: Mapping[str, Mapping[str, object]], now: float) -> str | None:
        totals = {
            key: sum(cast(float, one[wait]) for wait in self._waits)
            for key, one in readings.items()
            if one.get("remote")
        }
        seen = self._seen
        seen.append((now, totals))
        while len(seen) > 1 and now - seen[1][0] >= PACE_WINDOW_SECONDS:
            seen.popleft()
        then, before = seen[0]
        span = now - then
        if span > 2 * PACE_WINDOW_SECONDS:
            seen.clear()
            seen.append((now, totals))
        if not PACE_WINDOW_SECONDS <= span <= 2 * PACE_WINDOW_SECONDS:
            return None
        waited = {key: total - before.get(key, 0.0) for key, total in totals.items()}
        key = max(waited, key=waited.__getitem__, default=None)
        return key if key is not None and waited[key] >= PACE_WAITED_SHARE * span else None


_SHARE_WAITS = ShareWaits()
_READ_WAITS = ShareWaits(("urgent_wait_seconds",))


def _pool_bound() -> bool:
    installed = lanes.installed()
    return installed is None or _READ_WAITS.busiest(installed.readings(), time.monotonic()) is None


def _joined(names: Sequence[str]) -> str:
    if len(names) > NAMED_FOLDERS + 1:
        return f"{', '.join(names[:NAMED_FOLDERS])} and {len(names) - NAMED_FOLDERS:,} more"
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


async def _paced_by(library: LibraryStore | None) -> str | None:
    installed = lanes.installed()
    if installed is None:
        return None
    if library is not None and lanes.stuck():
        quiet = sorted(
            root.name
            for root in await library.roots()
            if lanes.stopped_answering(Path(root.abs_path))
        )
        if quiet:
            return NOT_ANSWERING.format(folders=_joined(quiet))
    readings = installed.readings()
    busiest = _SHARE_WAITS.busiest(readings, time.monotonic())
    if busiest is None or library is None:
        return None
    names = sorted(
        root.name
        for root in await library.roots()
        if lanes.storage_for(Path(root.abs_path) / "walk").key == busiest
    )
    return PACED_BY_SHARE.format(folders=_joined(names)) if names else None
