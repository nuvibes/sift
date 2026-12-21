# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two halves of a recording joined: each browser request matched to its server line by the
correlation id the server sent with the answer, never by the time on either clock."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: A screen answers within a second: the bar each request of a recording is judged by.
SCREEN_BAR_MS = 1000.0

#: Routes whose answer is a stream: its time follows the player's own pace, not the server's.
STREAMED = ("/stream", "/hls/", "/local-file", "/diagnosis/probe")

#: A frame at 60 frames a second, which a dropped one costs.
FRAME_MS = 1000 / 60


@dataclass
class Request:
    """One request's time, split by where it went."""

    route: str
    correlation_id: str | None
    at_ms: float | None
    browser_ms: float | None = None
    queued_ms: float | None = None
    network_ms: float | None = None
    server_ms: float | None = None
    writer_wait_ms: float = 0.0
    read_wait_ms: float = 0.0
    database_ms: float = 0.0
    status: int | None = None
    #: What is left of the server's time once the database's share is taken.
    rest_ms: float = 0.0
    #: Over-budget statements of this request, by name, and their time.
    slow_statements: dict[str, float] = field(default_factory=dict)

    @property
    def total_ms(self) -> float:
        return self.browser_ms if self.browser_ms is not None else (self.server_ms or 0.0)

    @property
    def streamed(self) -> bool:
        return any(part in self.route for part in STREAMED)

    @property
    def slow(self) -> bool:
        return not self.streamed and self.total_ms >= SCREEN_BAR_MS

    @property
    def joined(self) -> bool:
        return self.browser_ms is not None and self.server_ms is not None


def _server_parts(one: Request, cid: str, server: dict[str, Any]) -> None:
    """The server's time split: the wait for the writer, the database's work, the rest."""
    for block in server.get("writes", []):
        if block.get("correlation_id") == cid:
            one.writer_wait_ms += max(0.0, block["got_ms"] - block["asked_ms"])
    for said in server.get("statements", {}).get(cid, []):
        one.database_ms += said["ran_ms"]
        if said["stage"] != "db.write":
            one.read_wait_ms += said["waited_ms"]
        if said["over_budget"]:
            name = said["statement"]
            one.slow_statements[name] = one.slow_statements.get(name, 0.0) + said["ran_ms"]
    spent = one.writer_wait_ms + one.read_wait_ms + one.database_ms
    one.rest_ms = max(0.0, (one.server_ms or 0.0) - spent)


def joined(document: dict[str, Any]) -> list[Request]:
    """Every request of the recording, either half or both, the slowest first."""
    server = document.get("server") or {}
    on_server: dict[str, dict[str, Any]] = server.get("requests", {})
    browser = document.get("browser") or {}
    out: list[Request] = []
    matched: set[str] = set()
    for seen in browser.get("requests", []):
        cid = seen.get("correlation_id")
        line = on_server.get(cid) if cid else None
        one = Request(
            route=line["route"] if line else seen["route"],
            correlation_id=cid if line else None,
            at_ms=None,
            browser_ms=seen["total_ms"],
            queued_ms=seen["queued_ms"],
        )
        if line is not None and cid is not None:
            matched.add(cid)
            one.server_ms, one.status, one.at_ms = line["server_ms"], line["status"], line["at_ms"]
            # The wait for the first byte, less the server's own time, and the download.
            one.network_ms = max(0.0, seen["waiting_ms"] - line["server_ms"]) + seen["download_ms"]
            _server_parts(one, cid, server)
        out.append(one)
    for cid, line in on_server.items():
        if cid in matched:
            continue
        one = Request(
            route=line["route"],
            correlation_id=cid,
            at_ms=line["at_ms"],
            server_ms=line["server_ms"],
            status=line["status"],
        )
        _server_parts(one, cid, server)
        out.append(one)
    out.sort(key=lambda one: -one.total_ms)
    return out


@dataclass
class Waited:
    """The time a person waited, by kind: what every finding's share is a share of."""

    requests_ms: float
    long_tasks_ms: float
    frames_ms: float
    stalled_ms: float
    dropped_ms: float

    @property
    def total_ms(self) -> float:
        return (
            self.requests_ms
            + self.long_tasks_ms
            + self.frames_ms
            + self.stalled_ms
            + self.dropped_ms
        )


def waited(document: dict[str, Any], requests: list[Request]) -> Waited:
    browser = document.get("browser") or {}
    frames = browser.get("frames") or {}
    videos = browser.get("videos", [])
    return Waited(
        requests_ms=sum(one.total_ms for one in requests if one.slow),
        long_tasks_ms=sum(task["duration_ms"] for task in browser.get("long_tasks", [])),
        frames_ms=float(frames.get("slow_frames_ms", 0.0)),
        stalled_ms=sum(video["stalled_ms"] for video in videos),
        dropped_ms=sum(video["dropped"] for video in videos) * FRAME_MS,
    )


def overlaps(one: Request, began_ms: float, ended_ms: float) -> float:
    """How long a request's server time and a span of the server's clock had in common."""
    if one.at_ms is None or one.server_ms is None:
        return 0.0
    return max(0.0, min(one.at_ms + one.server_ms, ended_ms) - max(one.at_ms, began_ms))
