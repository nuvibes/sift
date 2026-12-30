# SPDX-License-Identifier: AGPL-3.0-or-later
"""The verdict: a fixed set of named findings, each said only when its own evidence is there.

A finding claims part of the time a person waited, and is ranked by that share. Where only the
time ties two things together, its sentence says "at the same time", never "because"."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sift.kernel.db_writer import WRITE_HELD_BUDGET_MS
from sift.kernel.device_load import BUSY_ENGINE, BUSY_PROCESSOR, LOW_MEMORY
from sift.kernel.diagnostics import BACKLOG_WARN_SECONDS, LAG_WARN_SECONDS
from sift.kernel.jobs.registry import job_name
from sift.slices.diagnosis.evidence import Request, Waited, overlaps

#: A request's time is the network's when at least this share of it was spent outside the server.
NETWORK_SHARE = 0.5

#: Sift's own share of the processor that counts as using the whole device.
SIFT_BUSY_PROCESSOR = 75.0

#: A video dropping at least this share of its frames, with no stall, could not decode in time.
DROPPED_SHARE = 0.1

#: Below this share explained, the verdict says most of the wait is not explained.
EXPLAINED_ENOUGH = 0.5

PERFORMANCE = "performance"


@dataclass
class Finding:
    name: str
    claimed_ms: float
    headline: str
    figure: str
    context: str
    link: dict[str, str] | None = None
    at_the_same_time: bool = False


def took(ms: float) -> str:
    """A duration as a person reads it."""
    if ms < 1000:
        return f"{round(ms)} ms"
    return f"{ms / 1000:.1f} seconds"


def counted(count: int, one: str, many: str) -> str:
    return f"{count:,} {one if count == 1 else many}"


@dataclass
class Facts:
    document: dict[str, Any]
    requests: list[Request]
    waited: Waited
    #: What each slow request has left to explain inside the server once a finding claims some.
    rest: dict[int, float]

    @property
    def slow(self) -> list[Request]:
        return [one for one in self.requests if one.slow]

    @property
    def server(self) -> dict[str, Any]:
        return self.document.get("server") or {}

    @property
    def browser(self) -> dict[str, Any]:
        return self.document.get("browser") or {}

    def events(self, *names: str) -> list[dict[str, Any]]:
        return [one for one in self.server.get("events", []) if one["event"] in names]

    def claim_rest(self, one: Request, ms: float) -> float:
        """Take up to `ms` of what this request has left to explain; what was taken."""
        left = self.rest.get(id(one), 0.0)
        taken = min(left, max(0.0, ms))
        self.rest[id(one)] = left - taken
        return taken


def connection_measured(facts: Facts) -> str | None:
    """The way to Sift as the recorder timed it: a browser's own word for it is a coarse class."""
    probe = facts.browser.get("probe") or {}
    latency = probe.get("latency_ms") or []
    rate = probe.get("megabytes_per_second")
    measured = []
    if latency:
        middle = sorted(latency)[len(latency) // 2]
        trip = "under 1 ms" if middle < 1 else took(middle)
        measured.append(f"a round trip to Sift took {trip}")
    if rate is not None:
        measured.append(f"a download ran at {rate:.1f} MB/s")
    if not measured:
        return None
    said = " and ".join(measured)
    return f"{said[0].upper()}{said[1:]}."


def network(facts: Facts) -> Finding | None:
    hit = [
        one
        for one in facts.slow
        if one.joined
        and one.network_ms is not None
        and one.network_ms >= NETWORK_SHARE * (one.browser_ms or 0.0)
    ]
    if not hit:
        return None
    outside = sum(one.network_ms or 0.0 for one in hit)
    inside = sum(one.server_ms or 0.0 for one in hit)
    return Finding(
        name="network",
        claimed_ms=outside,
        headline="The connection between this device and Sift was slow, not Sift itself.",
        figure=f"{took(outside)} on the way, against {took(inside)} for Sift to answer "
        f"{counted(len(hit), 'request', 'requests')}.",
        context=connection_measured(facts) or "Sift answered quickly.",
    )


def slow_statement(facts: Facts) -> Finding | None:
    by_name: dict[str, float] = {}
    for one in facts.slow:
        for name, ms in one.slow_statements.items():
            by_name[name] = by_name.get(name, 0.0) + ms
    if not by_name:
        return None
    worst = max(by_name, key=lambda name: by_name[name])
    total = facts.server.get("totals", {}).get(worst, {})
    return Finding(
        name="slow_statement",
        claimed_ms=sum(by_name.values()),
        headline="Sift answered slowly because a database statement was slow.",
        figure=f"{worst} ran for up to {took(total.get('worst_ms', 0.0))}, against its usual "
        f"{took(total.get('budget_ms', 0.0))}.",
        context=(
            f"The statement ran {counted(int(total.get('runs', 0)), 'time', 'times')} in the "
            f"recording, {counted(int(total.get('over_budget', 0)), 'time', 'times')} over its usual "
            "cost."
        ),
    )


def _holders(facts: Facts, began: float, ended: float) -> dict[str, float]:
    """Which tasks held the writer while a write waited for it, and for how long of the wait."""
    held: dict[str, float] = {}
    for block in facts.server.get("writes", []):
        task = block.get("task")
        if task is None:
            continue
        common = min(block["ended_ms"], ended) - max(block["got_ms"], began)
        if common > 0:
            held[task] = held.get(task, 0.0) + common
    return held


def writer_held(facts: Facts) -> Finding | None:
    held: dict[str, float] = {}
    waited_ms = 0.0
    hit = 0
    slow_ids = {one.correlation_id for one in facts.slow if one.correlation_id}
    for block in facts.server.get("writes", []):
        wait = block["got_ms"] - block["asked_ms"]
        if block.get("correlation_id") not in slow_ids or wait < WRITE_HELD_BUDGET_MS:
            continue
        holders = _holders(facts, block["asked_ms"], block["got_ms"])
        if not holders:
            continue
        hit += 1
        waited_ms += wait
        for task, ms in holders.items():
            held[task] = held.get(task, 0.0) + ms
    if not held:
        return None
    task = max(held, key=lambda one: held[one])
    return Finding(
        name="writer_held",
        claimed_ms=waited_ms,
        headline="Your changes waited while background work held the database.",
        figure=(
            f"{job_name(task)} held the database for {took(held[task])} while "
            f"{counted(hit, 'request', 'requests')} waited to write."
        ),
        context=f"Sift counts a wait of over {took(WRITE_HELD_BUDGET_MS)} to write as too long.",
        link={"section": "tasks"},
    )


def _claim_over(facts: Facts, spans: list[tuple[float, float]]) -> tuple[float, int]:
    """The slow requests' unexplained server time inside the spans, and how many it touched."""
    claimed, touched = 0.0, 0
    for one in facts.slow:
        common = sum(overlaps(one, began, ended) for began, ended in spans)
        taken = facts.claim_rest(one, common)
        if taken > 0:
            claimed += taken
            touched += 1
    return claimed, touched


def loop_behind(facts: Facts) -> Finding | None:
    held = facts.events("loop.held", "loop.stalled", "loop.backlogged")
    bar = min(BACKLOG_WARN_SECONDS, LAG_WARN_SECONDS) * 1000
    spans = [(one["at_ms"] - one.get("seconds", 0.0) * 1000, one["at_ms"]) for one in held]
    spans += [
        (one["at_ms"] - one["backlog_ms"], one["at_ms"])
        for one in facts.server.get("samples", [])
        if (one.get("backlog_ms") or 0.0) >= bar
    ]
    if not spans:
        return None
    claimed, touched = _claim_over(facts, spans)
    longest = max(end - start for start, end in spans)
    return Finding(
        name="loop_behind",
        claimed_ms=claimed,
        headline="Sift was behind on its work at the same time.",
        figure=(
            f"Sift fell behind {counted(len(spans), 'time', 'times')}, by up to {took(longest)}."
        ),
        context="Every request waits while Sift catches up"
        + (
            f", and {counted(touched, 'slow request', 'slow requests')} ran then."
            if touched
            else "."
        ),
        at_the_same_time=True,
    )


def _sample_spans(
    facts: Facts, test: Callable[[dict[str, Any]], bool]
) -> list[tuple[float, float]]:
    """Each matching one-second reading as the second before it."""
    return [
        (one["at_ms"] - 1000.0, one["at_ms"])
        for one in facts.server.get("samples", [])
        if test(one)
    ]


def _whole_device(one: dict[str, Any]) -> bool:
    return (
        not one.get("stepping_back", True)
        and (one.get("processor_sift") or 0.0) >= SIFT_BUSY_PROCESSOR
    )


def background_whole_device(facts: Facts) -> Finding | None:
    spans = _sample_spans(facts, _whole_device)
    if not spans:
        return None
    readings = [one for one in facts.server.get("samples", []) if _whole_device(one)]
    claimed, _ = _claim_over(facts, spans)
    most = max(one.get("processor_sift") or 0.0 for one in readings)
    workers = max(one.get("workers") or 0 for one in readings)
    turbo = any(one.get("turbo") for one in readings)
    return Finding(
        name="background_whole_device",
        claimed_ms=claimed,
        headline="Background work was using the whole computer running Sift at the same time.",
        figure=f"Sift used up to {round(most)}% of the CPU, with "
        f"{counted(int(workers), 'task', 'tasks')} running together.",
        context="Turbo mode was on, so Sift didn't use eco mode."
        if turbo
        else "Sift wasn't in eco mode.",
        link={"section": PERFORMANCE, "setting": "performance.step_back_while_used"},
        at_the_same_time=True,
    )


def _memory_free(one: dict[str, Any]) -> float:
    free = one.get("memory_free")
    return 100.0 if free is None else float(free)


def _others_busy(one: dict[str, Any]) -> bool:
    return (one.get("processor_others") or 0.0) >= BUSY_PROCESSOR or (
        one.get("engine_others") or 0.0
    ) >= BUSY_ENGINE


def others_busy(facts: Facts) -> Finding | None:
    spans = _sample_spans(facts, _others_busy)
    if not spans:
        return None
    readings = [one for one in facts.server.get("samples", []) if _others_busy(one)]
    claimed, _ = _claim_over(facts, spans)
    processor = max(one.get("processor_others") or 0.0 for one in readings)
    graphics = max(one.get("engine_others") or 0.0 for one in readings)
    memory = min(_memory_free(one) for one in readings)
    return Finding(
        name="others_busy",
        claimed_ms=claimed,
        headline="Other programs were busy on the computer running Sift at the same time.",
        figure=(
            f"Other programs used up to {round(processor)}% of the CPU and {round(graphics)}% of the "
            f"GPU, with {round(memory)}% of memory free."
        ),
        context=(
            "To slow Sift's tasks at those times, turn on Use less system resources while other "
            "programs are busy."
        ),
        link={"section": PERFORMANCE, "setting": "performance.step_back_while_busy"},
        at_the_same_time=True,
    )


def _memory_low(one: dict[str, Any]) -> bool:
    return not _others_busy(one) and _memory_free(one) < LOW_MEMORY


def memory_low(facts: Facts) -> Finding | None:
    """Memory nearly full with no other program over its bar. It can be Sift's own, so the figure
    says what Sift held of it at the fullest reading, where the recording kept that."""
    spans = _sample_spans(facts, _memory_low)
    if not spans:
        return None
    readings = [one for one in facts.server.get("samples", []) if _memory_low(one)]
    claimed, _ = _claim_over(facts, spans)
    fullest = min(readings, key=_memory_free)
    own = fullest.get("memory_sift")
    sift = "" if own is None else f", with Sift using {round(own)}%"
    return Finding(
        name="memory_low",
        claimed_ms=claimed,
        headline="The computer running Sift was almost out of memory at the same time.",
        figure=f"As little as {round(_memory_free(fullest))}% of memory was free{sift}.",
        context=(
            "Sift's tasks and other programs share that memory. Run fewer of Sift's tasks at the "
            "same time, or close programs you don't need."
        ),
        link={"section": PERFORMANCE, "setting": "performance.step_back_while_busy"},
        at_the_same_time=True,
    )


Rule = Callable[[Facts], Finding | None]
