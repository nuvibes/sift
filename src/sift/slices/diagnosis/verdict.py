# SPDX-License-Identifier: AGPL-3.0-or-later
"""The browser's, the video's and the storage's findings, and the verdict put together."""

from __future__ import annotations

from statistics import median

from sift.kernel.lanes import WAIT_WARN_SECONDS
from sift.slices.diagnosis.evidence import FRAME_MS, SCREEN_BAR_MS, overlaps
from sift.slices.diagnosis.findings import (
    DROPPED_SHARE,
    Facts,
    Finding,
    Rule,
    background_whole_device,
    counted,
    loop_behind,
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
        headline="The drive or network share your files are on was slow to answer.",
        figure=(
            f"{counted(count, 'read', 'reads')} waited for the drive or share, the longest "
            f"{took(longest)}."
        ),
        context=("Each drive or share is read a few files at a time, so the rest wait their turn."),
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
        headline="The drive or network share your files are on stopped answering at the same time.",
        figure=(
            f"The drive or share stopped answering {counted(len(stopped), 'time', 'times')} during "
            "the recording."
        ),
        context=(
            "Sift waits for the drive or share to answer again, and marks no files missing until "
            "then."
        ),
        link={"section": "library"},
        at_the_same_time=True,
    )


#: A browser says its memory as a class, never more than its top one, and its connection as a
#: class whose best is "4g": neither top class is a measurement.
_TOP_MEMORY_CLASS_GB = 8
_TOP_CONNECTION_CLASS = "4g"


def _memory_said(reported: object) -> str | None:
    if not isinstance(reported, int | float) or not reported:
        return None
    said = f"{reported:g} GB of memory"
    return f"{said} or more" if reported >= _TOP_MEMORY_CLASS_GB else f"about {said}"


def _connection_said(kind: object) -> str | None:
    """A slow class is worth saying; the top one says only that the connection is not slow."""
    if not kind or kind == _TOP_CONNECTION_CLASS:
        return None
    return f"a slow connection ({kind})"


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
    device = browser.get("device") or {}
    described = [
        f"{device['cores']} CPU threads" if device.get("cores") else None,
        _memory_said(device.get("memory_gb")),
        _connection_said(device.get("connection")),
    ]
    said = [part for part in described if part]
    held = sum(one["duration_ms"] for one in tasks)
    return Finding(
        name="browser_busy",
        claimed_ms=facts.waited.long_tasks_ms + facts.waited.frames_ms,
        headline="The browser on this device was busy, while Sift answered quickly.",
        figure=f"The page was held for {took(held)} by {counted(len(tasks), 'long task', 'long tasks')}"
        f", and {counted(slow_frames, 'frame', 'frames')} took over 50 ms while scrolling.",
        context=("This device reports " + ", ".join(said) + ".")
        if said
        else "This browser doesn't describe its device.",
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
        headline="The video paused because the drive or share its file is on was slow.",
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
        headline="This device couldn't decode the video fast enough.",
        figure=(
            f"This device dropped {dropped:,} of {total:,} frames, even though the video's data came "
            "in time."
        ),
        context="A smaller version plays more smoothly on this device.",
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
    storage_stopped,
    browser_busy,
    video_storage,
    video_decoding,
)
