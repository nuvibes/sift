# SPDX-License-Identifier: AGPL-3.0-or-later
"""Synthetic recordings: the server's lines in the shapes the code writes them, fed to a window on
a clock the test moves, and a browser half shaped as the client sends it."""

from __future__ import annotations

import logging
from typing import Any

import structlog

from sift.slices.diagnosis.capture import Window

CID = "01HX00000000000000000000"

#: The route templates these recordings' server declares.
ROUTES = frozenset({"/api/assets", "/api/assets/{asset_id}", "/api/assets/{asset_id}/stream"})


def cid(n: int) -> str:
    return f"{CID}{n:02d}"


class Scene:
    def __init__(self) -> None:
        self.now = 1000.0
        self.window = Window(clock=lambda: self.now, routes=ROUTES)
        self.browser: dict[str, Any] = {
            "requests": [],
            "long_tasks": [],
            "frames": {"frames": 0, "slow_frames": 0, "slow_frames_ms": 0.0, "worst_ms": 0.0},
            "videos": [],
            "device": {"cores": 8, "memory_gb": 8.0, "connection": "4g"},
            "probe": {"latency_ms": [], "megabytes_per_second": None},
        }
        self.with_browser = True

    def at(self, ms: float) -> None:
        self.now = 1000.0 + ms / 1000

    def line(self, at_ms: float, said: dict[str, Any], level: int = logging.INFO) -> None:
        self.at(at_ms)
        self.window.take(said, level)

    def request(
        self,
        n: int,
        *,
        at_ms: float,
        server_ms: float,
        route: str = "/api/assets",
        browser_ms: float | None = None,
        network_ms: float = 0.0,
        queued_ms: float = 0.0,
        status: int = 200,
    ) -> None:
        """`main.time_every_request`'s line, written as the answer leaves; and the browser's."""
        self.line(
            at_ms + server_ms,
            {
                "event": "http.request",
                "method": "GET",
                "route": route,
                "status": status,
                "duration_ms": server_ms,
                "correlation_id": cid(n),
            },
        )
        if browser_ms is not None:
            download = max(0.0, browser_ms - queued_ms - server_ms - network_ms)
            self.browser["requests"].append(
                {
                    "correlation_id": cid(n),
                    "route": route,
                    "started_ms": at_ms,
                    "queued_ms": queued_ms,
                    "waiting_ms": server_ms + network_ms,
                    "download_ms": download,
                    "total_ms": browser_ms,
                    "transfer_bytes": 2048,
                }
            )

    def statement(
        self,
        n: int | None,
        *,
        at_ms: float,
        name: str,
        ran_ms: float,
        stage: str = "db.read",
        waited_ms: float = 0.0,
    ) -> None:
        """`kernel.log.timing_hook`'s record for one statement, as `db_judged._judged` names it."""
        said: dict[str, Any] = {
            "event": "timing",
            "stage": stage,
            "duration_ms": ran_ms + waited_ms,
            "failed": False,
            "waited_ms": waited_ms,
            "ran_ms": ran_ms,
            "statement": name,
        }
        if n is not None:
            said["correlation_id"] = cid(n)
        self.line(at_ms, said, logging.DEBUG)

    def write_block(
        self,
        asked_ms: float,
        got_ms: float,
        ended_ms: float,
        *,
        n: int | None = None,
        task: str | None = None,
    ) -> None:
        """`Database.write` telling the sink, inside the context its own lines carry."""
        bound: dict[str, Any] = {}
        if n is not None:
            bound["correlation_id"] = cid(n)
        if task is not None:
            bound["job_type"] = task
        base = self.window.began
        with structlog.contextvars.bound_contextvars(**bound):
            self.window.wrote(base + asked_ms / 1000, base + got_ms / 1000, base + ended_ms / 1000)

    def event(self, at_ms: float, event: str, **fields: Any) -> None:
        self.line(at_ms, {"event": event, **fields}, logging.WARNING)

    def sample(self, at_ms: float, **reading: Any) -> None:
        self.at(at_ms)
        base: dict[str, Any] = {
            "backlog_ms": 0.1,
            "thread_wait_ms": 0.0,
            "read_wait_ms": 0.0,
            "workers": 2,
            "stepping_back": True,
            "turbo": False,
            "processor_sift": 5.0,
            "processor_others": 2.0,
            "engine_others": 0.0,
            "memory_free": 60.0,
        }
        self.window.sampled({**base, **reading})

    def document(self, seconds: float = 60.0) -> dict[str, Any]:
        return {
            "id": cid(99),
            "started_at": "2026-01-01T00:00:00+00:00",
            "seconds": seconds,
            "ended_by_itself": False,
            "server": self.window.as_dict(),
            "browser": self.browser if self.with_browser else None,
        }
