# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import structlog

from sift.kernel.db_judged import statement_budget
from sift.kernel.log import hashed

MOST_REQUESTS = 3000
MOST_STATEMENTS_PER_REQUEST = 40
MOST_STATEMENT_NAMES = 400
MOST_WRITE_BLOCKS = 6000
MOST_EVENTS = 1500
MOST_SAMPLES = 400

_ULID = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")
_STATEMENT = re.compile(r"[a-z0-9_.]{1,64}(?::[a-z0-9_-]{1,32}#[0-9a-f]{8})?")
_NAME = re.compile(r"[a-z0-9_.]{1,64}")
_ROUTE = re.compile(r"/[A-Za-z0-9_./{}-]{0,160}")

_OTHERS_BUSY = ("processor_others", "processor_system", "memory_free", "memory_sift")

_EVENT_FIELDS: dict[str, tuple[str, ...]] = {
    "loop.held": ("seconds",),
    "loop.stalled": ("seconds",),
    "loop.backlogged": ("seconds",),
    "threads.pool.full": ("seconds",),
    "db.readers.queued": ("seconds",),
    "db.writer_held": ("seconds", "statement_ms"),
    "db.write_held": (
        "held_ms",
        "statement_ms",
        "statements_ms",
        "commit_ms",
        "rollback_ms",
        "other_ms",
        "waited_ms",
    ),
    "lanes.waited": ("seconds",),
    "lanes.read_stopped_answering": (),
    "lanes.storage_answers_again": (),
    "device_load.others_busy": _OTHERS_BUSY,
    "device_load.others_still_busy": _OTHERS_BUSY,
    "attention.stepping_back": ("workers", "full"),
    "attention.full_count": ("workers", "full"),
    "attention.turbo_mode": ("workers", "full"),
}

_STATEMENT_STAGES = frozenset({"db.read", "db.write", "db.sweep"})


def name_or_none(value: object, shape: re.Pattern[str] = _NAME) -> str | None:
    return value if isinstance(value, str) and shape.fullmatch(value) else None


def correlation_or_none(value: object) -> str | None:
    return name_or_none(value, _ULID)


def route_or_none(value: object) -> str | None:
    return name_or_none(value, _ROUTE)


def number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def storage_id(value: object) -> str | None:
    return None if not isinstance(value, str) or not value else f"s{hashed(value)[:8]}"


@dataclass
class Window:
    clock: Callable[[], float] = time.perf_counter
    routes: frozenset[str] = frozenset()
    began: float = -1.0
    requests: dict[str, dict[str, Any]] = field(default_factory=dict)
    statements: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    totals: dict[str, dict[str, Any]] = field(default_factory=dict)
    writes: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    samples: list[dict[str, Any]] = field(default_factory=list)
    dropped: int = 0

    def __post_init__(self) -> None:
        if self.began < 0:
            self.began = self.clock()

    def at_ms(self, moment: float | None = None) -> float:
        return round(((self.clock() if moment is None else moment) - self.began) * 1000, 1)

    def take(self, said: Mapping[str, Any], level: int) -> None:
        event = said.get("event")
        if event == "http.request":
            self._request(said)
        elif event == "timing" and said.get("stage") in _STATEMENT_STAGES:
            self._statement(said, level)
        elif isinstance(event, str) and event in _EVENT_FIELDS:
            self._event(event, said)

    def _request(self, said: Mapping[str, Any]) -> None:
        cid = correlation_or_none(said.get("correlation_id"))
        duration = number(said.get("duration_ms"))
        if cid is None or duration is None:
            return
        if len(self.requests) >= MOST_REQUESTS:
            self.dropped += 1
            return
        status = number(said.get("status"))
        self.requests[cid] = {
            "route": route
            if (route := route_or_none(said.get("route"))) in self.routes
            else "unmatched",
            "status": None if status is None else int(status),
            "server_ms": round(duration, 1),
            "at_ms": round(self.at_ms() - duration, 1),
        }

    def _statement(self, said: Mapping[str, Any], level: int) -> None:
        name = name_or_none(said.get("statement"), _STATEMENT)
        stage = name_or_none(said.get("stage"))
        took = number(said.get("duration_ms"))
        if name is None or stage is None or took is None:
            return
        ran = number(said.get("ran_ms"))
        ran = took if ran is None else ran
        waited = number(said.get("waited_ms")) or 0.0
        budget = statement_budget().threshold_ms(name)
        over = ran > budget
        total = self.totals.get(name)
        if total is None:
            if len(self.totals) >= MOST_STATEMENT_NAMES:
                self.dropped += 1
                return
            total = self.totals[name] = {
                "stage": stage,
                "runs": 0,
                "total_ms": 0.0,
                "worst_ms": 0.0,
                "over_budget": 0,
                "budget_ms": round(budget, 1),
            }
        total["runs"] += 1
        total["total_ms"] = round(total["total_ms"] + ran, 1)
        total["worst_ms"] = max(total["worst_ms"], round(ran, 1))
        total["over_budget"] += int(over)
        cid = correlation_or_none(said.get("correlation_id"))
        if cid is None:
            return
        kept = self.statements.setdefault(cid, [])
        if len(kept) < MOST_STATEMENTS_PER_REQUEST:
            kept.append(
                {
                    "statement": name,
                    "stage": stage,
                    "ran_ms": round(ran, 1),
                    "waited_ms": round(waited, 1),
                    "over_budget": over,
                    "budget_ms": round(budget, 1),
                }
            )

    def _event(self, event: str, said: Mapping[str, Any]) -> None:
        if len(self.events) >= MOST_EVENTS:
            self.dropped += 1
            return
        kept: dict[str, Any] = {"event": event, "at_ms": self.at_ms()}
        for one in _EVENT_FIELDS[event]:
            value = number(said.get(one))
            if value is not None:
                kept[one] = value
        task = name_or_none(said.get("job_type"))
        if task is not None:
            kept["task"] = task
        cid = correlation_or_none(said.get("correlation_id"))
        if cid is not None:
            kept["correlation_id"] = cid
        storage = storage_id(said.get("storage"))
        if storage is not None:
            kept["storage"] = storage
        self.events.append(kept)

    def wrote(self, asked: float, got: float, ended: float) -> None:
        if len(self.writes) >= MOST_WRITE_BLOCKS:
            self.dropped += 1
            return
        bound = structlog.contextvars.get_contextvars()
        cid = correlation_or_none(bound.get("correlation_id"))
        task = name_or_none(bound.get("job_type"))
        self.writes.append(
            {
                "asked_ms": self.at_ms(asked),
                "got_ms": self.at_ms(got),
                "ended_ms": self.at_ms(ended),
                "correlation_id": cid,
                "task": task,
            }
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "requests": self.requests,
            "statements": self.statements,
            "totals": self.totals,
            "writes": self.writes,
            "events": self.events,
            "samples": self.samples,
            "dropped": self.dropped,
        }

    def sampled(self, reading: dict[str, Any]) -> None:
        if len(self.samples) < MOST_SAMPLES:
            self.samples.append({"at_ms": self.at_ms(), **reading})


class Listener(logging.Handler):
    def __init__(self, window: Window) -> None:
        super().__init__(level=logging.DEBUG)
        self._window = window

    def emit(self, record: logging.LogRecord) -> None:
        said = record.msg
        if not isinstance(said, Mapping):
            return
        try:
            self._window.take(said, record.levelno)
        except Exception:
            self.dropped()

    def dropped(self) -> None:
        self._window.dropped += 1


Reader = Callable[[], dict[str, Any]]
