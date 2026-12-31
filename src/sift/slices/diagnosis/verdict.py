# SPDX-License-Identifier: AGPL-3.0-or-later
"""The browser's, the video's and the storage's findings, and the verdict put together."""

from __future__ import annotations

from statistics import median
from typing import Any

from sift.kernel.lanes import WAIT_WARN_SECONDS
from sift.slices.diagnosis.evidence import FRAME_MS, SCREEN_BAR_MS, overlaps
from sift.slices.diagnosis.findings import (
    DROPPED_SHARE,
    Facts,
    Finding,
    Rule,
    background_whole_device,
    connection_measured,
    counted,
    loop_behind,
    memory_low,
    network,
    others_busy,
    slow_statement,
    took,
    writer_held,
)

#: How many of the slowest requests the evidence keeps.
REQUESTS_SHOWN = 200
STATEMENTS_SHOWN = 100


def storage_waits(facts: Facts) -> Finding | None:
    """Reads by a slow request that waited for their storage: tied by the request's own id."""
    slow = {one.correlation_id: one for one in facts.slow if one.correlation_id}
    claimed, longest, count = 0.0, 0.0, 0
    for wait in facts.events("lanes.waited"):
        one = slow.get(str(wait.get("correlation_id")))
        seconds = wait.get("seconds", 0.0)
        if one is None or seconds < WAIT_WARN_SECONDS:
            continue
        claimed += facts.claim_rest(one, seconds * 1000)
        longest, count = max(longest, seconds * 1000), count + 1
    if not count:
        return None
    return Finding(
        name="storage_slow",
        claimed_ms=claimed,
        headline="The drive or network share with your files was slow.",
        figure=(
            f"{counted(count, 'read', 'reads')} waited for the drive or share, the longest "
            f"{took(longest)}."
        ),
        context=(
            "Sift only reads a few files at a time from each drive or network share, so the"
            " rest have to wait."
        ),
        link={"section": "library"},
    )


def storage_stopped(facts: Facts) -> Finding | None:
    stopped = facts.events("lanes.read_stopped_answering")
    if not stopped:
        return None
    again = facts.events("lanes.storage_answers_again")
    end = (facts.document.get("seconds") or 0.0) * 1000
    spans = []
    for one in stopped:
        back = [later["at_ms"] for later in again if later["at_ms"] >= one["at_ms"]]
        spans.append((one["at_ms"], min(back) if back else end))
    claimed = 0.0
    for request in facts.slow:
        claimed += facts.claim_rest(
            request, sum(overlaps(request, began, ended) for began, ended in spans)
        )
    return Finding(
        name="storage_stopped",
        claimed_ms=claimed,
        headline="The drive or network share with your files stopped responding at the same time.",
        figure=(
            "The drive or network share stopped responding "
            f"{counted(len(stopped), 'time', 'times')} during the recording."
        ),
        context=(
            "Sift waits for it to respond again, and doesn't mark any files as missing until then."
        ),
        link={"section": "library"},
        at_the_same_time=True,
    )


#: The most a browser says of its memory, whatever the device has: 32 in Chromium on a computer, 8
#: on Android and in every older Chromium. At either, the figure is only a floor.
_MEMORY_CEILINGS_GB = (8, 32)


def _memory(gigabytes: float) -> str:
    return f"{gigabytes:g} GB of memory"


def _memory_said(gigabytes: float) -> str:
    floor = gigabytes in _MEMORY_CEILINGS_GB or gigabytes > max(_MEMORY_CEILINGS_GB)
    return f"{'at least' if floor else 'about'} {_memory(gigabytes)}"


def _device_said(device: dict[str, Any]) -> str | None:
    """The device in one sentence; a browser may count fewer threads than there are, never more."""
    threads, memory = device.get("cores"), device.get("memory_gb")
    if device.get("runs_sift"):
        lead = "This device is the computer running Sift, with"
        parts = [counted(threads, "CPU thread", "CPU threads") if threads else None]
        parts.append(_memory(memory) if memory else None)
    else:
        lead = "This device's browser reports"
        parts = [f"at least {counted(threads, 'CPU thread', 'CPU threads')}" if threads else None]
        parts.append(_memory_said(memory) if memory else None)
    said = [part for part in parts if part]
    return f"{lead} {' and '.join(said)}." if said else None


def browser_busy(facts: Facts) -> Finding | None:
    browser = facts.browser
    tasks = browser.get("long_tasks", [])
    frames = browser.get("frames") or {}
    slow_frames = int(frames.get("slow_frames", 0))
    if not tasks and not slow_frames:
        return None
    totals = [one.browser_ms for one in facts.requests if one.browser_ms is not None]
    if totals and median(totals) >= SCREEN_BAR_MS:
        return None
    device = _device_said(browser.get("device") or {})
    connection = connection_measured(facts)
    held = sum(one["duration_ms"] for one in tasks)
    return Finding(
        name="browser_busy",
        claimed_ms=facts.waited.long_tasks_ms + facts.waited.frames_ms,
        headline="The browser on this device was busy. Sift responded quickly.",
        figure=f"The page was held for {took(held)} by {counted(len(tasks), 'long task', 'long tasks')}"
        f", and {counted(slow_frames, 'frame', 'frames')} took over 50 ms while scrolling.",
        context=" ".join(
            part
            for part in (device or "This browser doesn't describe its device.", connection)
            if part
        ),
    )


def _storage_short(facts: Facts, needs: float | None) -> bool:
    """A read of a storage waited past its bar, or one read slower than the video needs."""
    if any(one.get("seconds", 0.0) >= WAIT_WARN_SECONDS for one in facts.events("lanes.waited")):
        return True
    if facts.events("lanes.read_stopped_answering"):
        return True
    if needs is None:
        return False
    for sample in facts.server.get("samples", []):
        for storage in (sample.get("storages") or {}).values():
            rate = storage.get("achieved_mb_per_second")
            if rate is not None and rate * 8_000_000 < needs:
                return True
    return False


def video_storage(facts: Facts) -> Finding | None:
    videos = [one for one in facts.browser.get("videos", []) if one["stalls"] > 0]
    if not videos:
        return None
    needs = max((one.get("bitrate_bps") or 0.0 for one in videos), default=0.0) or None
    if not _storage_short(facts, needs):
        return None
    stalled = sum(one["stalled_ms"] for one in videos)
    stalls = sum(one["stalls"] for one in videos)
    return Finding(
        name="video_storage",
        claimed_ms=stalled,
        headline="The video paused because the drive or network share with its file was slow.",
        figure=f"The video stalled {counted(stalls, 'time', 'times')}, {took(stalled)} in all.",
        context="Reads from the drive or share were waiting at the same time."
        + (f" The video needs {needs / 1_000_000:.1f} Mbps." if needs else ""),
        link={"section": "playback"},
        at_the_same_time=True,
    )


def video_decoding(facts: Facts) -> Finding | None:
    videos = [
        one
        for one in facts.browser.get("videos", [])
        if one["stalls"] == 0
        and one["total"] > 0
        and one["dropped"] >= DROPPED_SHARE * one["total"]
    ]
    if not videos:
        return None
    dropped = sum(one["dropped"] for one in videos)
    total = sum(one["total"] for one in videos)
    return Finding(
        name="video_decoding",
        claimed_ms=dropped * FRAME_MS,
        headline="This device couldn't play the video fast enough.",
        figure=(
            f"This device dropped {dropped:,} of {total:,} frames, even though the video"
            " loaded in time."
        ),
        context="Choose a lower resolution for smoother playback on this device.",
        link={"section": "playback"},
    )


#: Tied by an id or an explicit wait first, then by time, so the first take what they can show.
RULES: tuple[Rule, ...] = (
    network,
    slow_statement,
    writer_held,
    storage_waits,
    loop_behind,
    background_whole_device,
    others_busy,
    memory_low,
    storage_stopped,
    browser_busy,
    video_storage,
    video_decoding,
)
