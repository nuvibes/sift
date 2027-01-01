# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

_VIEW_FRACTION = 4
_VIEW_CAP_MS = 30_000

_STILL_DWELL_MS = 2_000


def watch_needed(media_type: str, duration_ms: int | None) -> int:
    if media_type != "video":
        return 0
    if not duration_ms or duration_ms <= 0:
        return _STILL_DWELL_MS
    return min(_VIEW_CAP_MS, max(_STILL_DWELL_MS, duration_ms // _VIEW_FRACTION), duration_ms)


def counts_as_a_view(media_type: str, duration_ms: int | None, watch_ms: int) -> bool:
    if watch_ms < 0:
        return False
    return watch_ms >= watch_needed(media_type, duration_ms)
