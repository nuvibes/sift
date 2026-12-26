# SPDX-License-Identifier: AGPL-3.0-or-later
"""What sets the pace of the passes reading now: the network share their files are on."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast

from sift.kernel import lanes
from sift.kernel.content.library import LibraryStore

#: What sets the pace of the passes reading now, by the library folders on the share.
PACED_BY_SHARE = "Reading is limited by the network share that holds {folders}."
#: Said instead while a storage holding library folders has stopped answering (`lanes.stuck`).
NOT_ANSWERING = (
    "The drive or network share that holds {folders} stopped answering. Work that reads files"
    " there waits until the drive or share answers again."
)
#: How many of a share's folders its sentence names before the rest are counted.
NAMED_FOLDERS = 2

#: How long a share's readers are watched for, and the share of it they must have spent waiting,
#: between them, for the share to be named as what sets the pace.
PACE_WINDOW_SECONDS = 60.0
PACE_WAITED_SHARE = 0.5


class ShareWaits:
    """Each network share's seconds waited, as the page has seen them over the last minute."""

    def __init__(self, waits: tuple[str, ...] = ("urgent_wait_seconds", "ordinary_wait_seconds")):
        self._waits = waits
        self._seen: deque[tuple[float, dict[str, float]]] = deque()

    def busiest(self, readings: Mapping[str, Mapping[str, object]], now: float) -> str | None:
        """The share whose readers waited most of the last minute, by its key, or None."""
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
        # A page not read for a while has no last minute to speak of: watch again from here.
        if span > 2 * PACE_WINDOW_SECONDS:
            seen.clear()
            seen.append((now, totals))
        if not PACE_WINDOW_SECONDS <= span <= 2 * PACE_WINDOW_SECONDS:
            return None
        waited = {key: total - before.get(key, 0.0) for key, total in totals.items()}
        key = max(waited, key=waited.__getitem__, default=None)
        return key if key is not None and waited[key] >= PACE_WAITED_SHARE * span else None


_SHARE_WAITS = ShareWaits()
#: The files' reads alone: waiting on a share's places, the read is that share's, not the pool's.
_READ_WAITS = ShareWaits(("urgent_wait_seconds",))


def _pool_bound() -> bool:
    installed = lanes.installed()
    return installed is None or _READ_WAITS.busiest(installed.readings(), time.monotonic()) is None


def _joined(names: Sequence[str]) -> str:
    """Names said as "A", "A and B", "A, B and C", and past `NAMED_FOLDERS` + 1 the rest
    counted: "A, B and 10 more"."""
    if len(names) > NAMED_FOLDERS + 1:
        return f"{', '.join(names[:NAMED_FOLDERS])} and {len(names) - NAMED_FOLDERS:,} more"
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


async def _paced_by(library: LibraryStore | None) -> str | None:
    """The sentence naming the share that sets the read's pace, by its library folders, or None."""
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
    # No figure: the share's own count leaves out what the tools read through it, which is most
    # of what a pass after the read takes from it.
    return PACED_BY_SHARE.format(folders=_joined(names)) if names else None
