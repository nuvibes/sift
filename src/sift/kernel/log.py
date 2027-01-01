# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import atexit
import functools
import hashlib
import logging
import queue
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator, MutableMapping
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from logging.handlers import QueueHandler, QueueListener, RotatingFileHandler
from pathlib import Path
from typing import Any, TypeVar, cast

import structlog

from sift.kernel import redaction
from sift.kernel.redaction import REDACTED as REDACTED
from sift.kernel.redaction import hide_identity as hide_identity
from sift.kernel.redaction import hide_identity_in_path as hide_identity_in_path
from sift.kernel.sizes import megabytes

F = TypeVar("F", bound=Callable[..., Any])

LOG_FILENAME = "sift.log"


_redact_personal = True


def redacts_personal() -> bool:
    return _redact_personal


def level_name() -> str:
    return logging.getLevelName(logging.getLogger().level)


def hashed(value: object) -> str:
    digest = hashlib.sha256(str(value).encode("utf-8", "replace")).hexdigest()
    return digest[:12]


def redact(value: Any, _key: str = "", *, always_personal: bool = False) -> Any:
    return redaction.redact(value, _key, personal=_redact_personal or always_personal)


def _redaction_processor(
    _logger: object, _name: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    return {k: redact(v, str(k)) for k, v in event_dict.items()}


_boot_level = logging.INFO


def tell_the_shell(line: str) -> None:
    sys.stdout.write(f"{line}\n")
    sys.stdout.flush()


_listener: QueueListener | None = None
_listener_lock = threading.Lock()
_on_a_thread = False


def _written_on_a_thread_of_its_own(handlers: list[logging.Handler]) -> logging.Handler:
    global _listener
    stop_writing()
    lines: queue.SimpleQueue[logging.LogRecord] = queue.SimpleQueue()
    listener = QueueListener(lines, *handlers)
    listener.start()
    with _listener_lock:
        _listener = listener
    return QueueHandler(lines)


def stop_writing() -> None:
    global _listener
    with _listener_lock:
        listener, _listener = _listener, None
    if listener is None:
        return
    listener.stop()
    for handler in listener.handlers:
        handler.close()


def written_through() -> list[logging.Handler]:
    behind = list(_listener.handlers) if _listener is not None else []
    return [*logging.getLogger().handlers, *behind]


atexit.register(stop_writing)


def _pin_driver_logger() -> None:
    # quirk: The SQLite driver's debug lines carry the values bound to a statement
    logging.getLogger("aiosqlite").setLevel(logging.INFO)


_chosen_detailed = False
_held_detailed = False


def _set_root_level() -> None:
    detailed = _chosen_detailed or _held_detailed
    logging.getLogger().setLevel(logging.DEBUG if detailed else max(_boot_level, logging.INFO))


def hold_detailed(on: bool) -> None:
    global _held_detailed
    _held_detailed = on
    _set_root_level()


def root_level() -> int:
    return logging.getLogger().level


def root_handlers() -> list[logging.Handler]:
    return list(logging.getLogger().handlers)


@contextmanager
def root_handed_back() -> Iterator[None]:
    root = logging.getLogger()
    level, handlers = root.level, list(root.handlers)
    try:
        yield
    finally:
        left = [one for one in root.handlers if one not in handlers]
        root.handlers[:] = handlers
        root.setLevel(level)
        for one in left:
            one.close()


def listen(handler: logging.Handler, on: bool) -> None:
    root = logging.getLogger()
    if on:
        root.addHandler(handler)
    else:
        root.removeHandler(handler)


def listening[H: logging.Handler](kind: type[H]) -> list[H]:
    return [one for one in logging.getLogger().handlers if isinstance(one, kind)]


_tag_requests = False


def tag_requests(on: bool) -> None:
    global _tag_requests
    _tag_requests = on


@contextmanager
def request_tagged(correlation_id: str) -> Iterator[None]:
    if not _tag_requests:
        yield
        return
    with structlog.contextvars.bound_contextvars(correlation_id=correlation_id):
        yield


def apply_log_preferences(
    *, detailed: bool, per_file_bytes: int, hide_personal: bool | None = None
) -> None:
    global _redact_personal, _chosen_detailed
    if hide_personal is not None:
        _redact_personal = hide_personal
    _chosen_detailed = detailed
    _set_root_level()
    _pin_driver_logger()
    for handler in written_through():
        if isinstance(handler, RotatingFileHandler):
            lowered = per_file_bytes < handler.maxBytes
            handler.maxBytes = per_file_bytes
            if lowered:
                from sift.kernel.log_settings import fit_within

                handler.acquire()
                try:
                    fit_within(
                        Path(handler.baseFilename),
                        handler.backupCount,
                        per_file_bytes * (handler.backupCount + 1),
                    )
                finally:
                    handler.release()


class _CappedRotatingFileHandler(RotatingFileHandler):
    def doRollover(self) -> None:
        super().doRollover()
        from sift.kernel.log_settings import fit_within

        fit_within(
            Path(self.baseFilename), self.backupCount, self.maxBytes * (self.backupCount + 1)
        )


SAID_BY_THE_SUMMARY = frozenset({"job.claimed", "job.done"})

COUNTED_PER_BATCH = frozenset(
    {"content.location_missing", "importing.skipped", "job.enqueue_deduped"}
)

FOLDED_EVERY_SECONDS = 60.0

_folded_outside: dict[str, int] = {}
_folded_since = time.monotonic()
_folded_lock = threading.Lock()


def _detailed() -> bool:
    return logging.getLogger().getEffectiveLevel() <= logging.DEBUG


def _fold(
    _logger: object, _name: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    event = event_dict.get("event")
    if _door_seen and time.monotonic() - _door_checked[0] >= 1.0:
        say_door_counts()
    if event in COUNTED_PER_BATCH:
        cost = _JOB_COST.get()
        if cost is not None:
            cost.counted(event)
        else:
            with _folded_lock:
                _folded_outside[event] = _folded_outside.get(event, 0) + 1
    elif _folded_outside and time.monotonic() - _folded_since >= FOLDED_EVERY_SECONDS:
        _say_folded()
    said = event in SAID_BY_THE_SUMMARY or (
        event == "timing" and event_dict.get("stage") == _JOB_STAGE
    )
    if (said or event in COUNTED_PER_BATCH) and not _detailed():
        raise structlog.DropEvent
    return event_dict


def _say_folded() -> None:
    global _folded_since
    with _folded_lock:
        counts = dict(sorted(_folded_outside.items()))
        _folded_outside.clear()
        seconds = round(time.monotonic() - _folded_since)
        _folded_since = time.monotonic()
    if counts:
        get_logger(__name__).info("log.folded", counts=counts, seconds=seconds)


def configure_logging(
    level: str = "INFO",
    *,
    redact_personal: bool = True,
    log_file: Path | None = None,
    max_bytes: int = 0,
    backups: int = 0,
    warn_unredacted: bool = True,
    on_a_thread: bool | None = None,
) -> None:
    global _redact_personal, _on_a_thread
    _redact_personal = redact_personal
    if on_a_thread is not None:
        _on_a_thread = on_a_thread

    level_name = level.upper()

    shared: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.format_exc_info,
        _redaction_processor,
    ]

    structlog.configure(
        processors=[_fold, *shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(),
        ],
    )

    as_rendered = logging.Formatter("%(message)s") if _on_a_thread else formatter
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(as_rendered)
    handlers: list[logging.Handler] = [handler]
    if log_file is not None and max_bytes > 0:
        rotating = _log_file_handler(log_file, max_bytes, backups)
        if rotating is not None:
            rotating.setFormatter(as_rendered)
            handlers.append(rotating)

    if _on_a_thread:
        queued = _written_on_a_thread_of_its_own(handlers)
        queued.setFormatter(formatter)
        handlers = [queued]
    else:
        stop_writing()
    root = logging.getLogger()
    replaced, root.handlers = root.handlers, handlers
    for one in replaced:
        one.close()
    root.setLevel(level_name)
    global _boot_level
    _boot_level = logging.getLevelNamesMapping().get(level_name, logging.INFO)
    _quiet_library_loggers()
    if not redact_personal and warn_unredacted:
        _say_unredacted()


def _log_file_handler(log_file: Path, max_bytes: int, backups: int) -> logging.Handler | None:
    from sift.kernel.log_settings import largest_file_bytes

    try:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        return _CappedRotatingFileHandler(
            log_file,
            maxBytes=max(max_bytes, largest_file_bytes(backups)),
            backupCount=backups,
            encoding="utf-8",
        )
    except OSError as exc:
        print(f"sift: could not open the log file {log_file}: {exc}", file=sys.stderr)
        return None


def _say_unredacted() -> None:
    get_logger(__name__).warning(
        "log.unredacted",
        detail=(
            "Logs now contain file paths and usernames. They are no longer safe to share, "
            "post in a bug report, or attach to a support request. Unset SIFT_LOG_UNREDACTED "
            "to turn this back off."
        ),
    )


def _quiet_library_loggers() -> None:
    for name in ("uvicorn", "uvicorn.error"):
        third_party = logging.getLogger(name)
        third_party.handlers = []
        third_party.propagate = True
    _pin_driver_logger()
    # quirk: uvicorn logs requests whenever its logger has a handler to reach, whatever access_log says
    access = logging.getLogger("uvicorn.access")
    access.handlers = []
    access.propagate = False


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    return cast(structlog.stdlib.BoundLogger, structlog.get_logger(name))


_security_log = None


def security_event(kind: str, **fields: Any) -> None:
    global _security_log
    if _security_log is None:
        _security_log = get_logger("sift.security")
    if kind.startswith(_DOOR):
        say_door_counts()
        if not _door_first(kind, str(fields.get("caller", ""))):
            return
    _security_log.warning(f"security.{kind}", **fields)


_DOOR = "door."
DOOR_EVERY_SECONDS = 60.0
DOOR_MOST_CALLERS = 4096
_door_seen: dict[tuple[str, str], list[float]] = {}
_door_lock = threading.Lock()
_door_checked = [0.0]


def _door_first(kind: str, caller: str) -> bool:
    with _door_lock:
        if (kind, caller) not in _door_seen and len(_door_seen) >= DOOR_MOST_CALLERS:
            caller = "many"
        held = _door_seen.get((kind, caller))
        if held is None:
            _door_seen[(kind, caller)] = [0, time.monotonic()]
            return True
        held[0] += 1
        return False


def say_door_counts(*, every: float = DOOR_EVERY_SECONDS) -> None:
    now = _door_checked[0] = time.monotonic()
    said: list[tuple[str, str, int, float]] = []
    with _door_lock:
        for key, (count, began) in list(_door_seen.items()):
            if now - began < every:
                continue
            if count:
                said.append((*key, int(count), now - began))
                _door_seen[key] = [0, now]
            else:
                del _door_seen[key]
    if said and _security_log is not None:
        for kind, caller, count, seconds in said:
            fields = {"caller": caller} if caller else {}
            _security_log.warning(
                f"security.{kind}", repeated=count, seconds=round(seconds), **fields
            )


def user_safe_message(error: Exception) -> str:
    if isinstance(error, PermissionError):
        return "You don't have access to that."
    if isinstance(error, FileNotFoundError):
        return "That isn't available anymore."
    if isinstance(error, TimeoutError):
        return "That took too long. Try again."
    return "Something went wrong. If it keeps happening, contact the admin."


class Timing:
    __slots__ = ("_acquired", "_measured", "_started", "ran_ms")

    def __init__(self, started: float) -> None:
        self._started = started
        self._acquired: float | None = None
        self._measured: dict[str, Any] = {}
        self.ran_ms = 0.0

    def measured(self, **facts: Any) -> None:
        self._measured.update(facts)

    def acquired(self) -> None:
        if self._acquired is None:
            self._acquired = time.perf_counter()

    def _split(self, ended: float) -> tuple[float, dict[str, float]]:
        total_ms = round((ended - self._started) * 1000, 2)
        if self._acquired is None:
            self.ran_ms = total_ms
            return total_ms, {}
        waited_ms = round((self._acquired - self._started) * 1000, 2)
        self.ran_ms = round(total_ms - waited_ms, 2)
        return total_ms, {
            "waited_ms": waited_ms,
            "ran_ms": self.ran_ms,
        }


_backlog_source: Callable[[], float] | None = None

BACKLOGGED_SECONDS = 0.25


def set_loop_backlog(source: Callable[[], float] | None) -> None:
    global _backlog_source
    _backlog_source = source


_work_sink: Callable[[str, float], None] | None = None


def set_work_sink(sink: Callable[[str, float], None] | None) -> None:
    global _work_sink
    _work_sink = sink


_stage_sink: Callable[[str, float], None] | None = None


def set_stage_sink(sink: Callable[[str, float], None] | None) -> None:
    global _stage_sink
    _stage_sink = sink


def _report_work(stage: str, milliseconds: float) -> None:
    if _work_sink is not None:
        with suppress(Exception):
            _work_sink(stage, milliseconds)
    if _stage_sink is not None:
        with suppress(Exception):
            _stage_sink(stage, milliseconds)


WIDE_READ_ROWS = 500

SLOW_LEVEL = "info"

_rows_sink: Callable[[str, int, str | None], None] | None = None


def set_rows_sink(sink: Callable[[str, int, str | None], None] | None) -> None:
    global _rows_sink
    _rows_sink = sink


def _report_rows(stage: str, rows: int, sql: str | None) -> None:
    if _rows_sink is None:
        return
    with suppress(Exception):
        _rows_sink(stage, rows, sql)


_write_sink: Callable[[float, float, float], None] | None = None


def set_write_sink(sink: Callable[[float, float, float], None] | None) -> None:
    global _write_sink
    _write_sink = sink


def report_write_block(asked: float, got: float, ended: float) -> None:
    if _write_sink is None:
        return
    with suppress(Exception):
        _write_sink(asked, got, ended)


_TIMING_LOGGER = "sift.timing"


_WRITE_STAGE = "db.write"
_READ_STAGES = frozenset({"db.read", "db.sweep"})
_JOB_STAGE = "job"
_KEPT_SPANS = 2048


def _union(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    merged: list[tuple[float, float]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            if end > merged[-1][1]:
                merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


_WRITER_WAIT, _WRITER_HELD, _READ, _STORAGE_WAIT, _TOOL, _SCREENS_WAIT = (
    "writer_wait_ms",
    "writer_held_ms",
    "read_ms",
    "storage_wait_ms",
    "tool_ms",
    "screens_wait_ms",
)
_STEP_WAIT, _MODEL_WAIT = "step_wait_ms", "model_wait_ms"
_TIMED = (
    _WRITER_WAIT,
    _WRITER_HELD,
    _READ,
    _STORAGE_WAIT,
    _TOOL,
    _SCREENS_WAIT,
    _STEP_WAIT,
    _MODEL_WAIT,
)


class _Spent:
    __slots__ = ("closed", "spans", "summed")

    def __init__(self) -> None:
        self.spans: list[tuple[float, float]] = []
        self.summed = 0.0
        self.closed = 0.0

    def add(self, start: float, end: float) -> None:
        self.summed += end - start
        self.spans.append((start, end))
        if len(self.spans) > _KEPT_SPANS:
            self.spans, gap = _coarsened(_union(self.spans), _KEPT_SPANS // 2)
            self.closed += gap

    def within(self, began: float, ended: float) -> float:
        return max(0.0, _within(self.spans, began, ended) - self.closed)


def _coarsened(
    spans: list[tuple[float, float]], keep: int
) -> tuple[list[tuple[float, float]], float]:
    extra = len(spans) - keep
    if extra <= 0:
        return spans, 0.0
    gaps = sorted(spans[i + 1][0] - spans[i][1] for i in range(len(spans) - 1))
    widest_closed = gaps[extra - 1]
    out = [spans[0]]
    closed = 0
    held = 0.0
    for start, end in spans[1:]:
        gap = start - out[-1][1]
        if closed < extra and gap <= widest_closed:
            out[-1] = (out[-1][0], max(out[-1][1], end))
            closed += 1
            held += gap
        else:
            out.append((start, end))
    return out, held


def _within(spans: list[tuple[float, float]], began: float, ended: float) -> float:
    return sum(max(0.0, min(end, ended) - max(start, began)) for start, end in _union(spans))


class JobCost:
    def __init__(self, began: float | None = None) -> None:
        self.began = time.perf_counter() if began is None else began
        self.stages: dict[str, _Spent] = {}
        self.timed: dict[str, _Spent] = {name: _Spent() for name in _TIMED}
        self.writes = 0
        self.opens = 0
        self.screens_waits = self.storage_waits = self.model_waits = 0
        self.last_opened: str | None = None
        self.reads = 0
        self.launches = 0
        self.tool_read_bytes = 0
        self.tool_peak_bytes: int | None = None
        self.ran_ms = 0.0
        self.folded: dict[str, int] = {}
        self._covered = _Spent()
        self._lock = threading.Lock()

    def staged(self, stage: str, start: float, end: float) -> None:
        if stage == _JOB_STAGE:
            self.ran_ms = (end - start) * 1000
            return
        if stage == _WRITE_STAGE:
            return
        with self._lock:
            if stage in _READ_STAGES:
                self.reads += 1
                self.timed[_READ].add(start, end)
            else:
                self.stages.setdefault(stage, _Spent()).add(start, end)
            self._covered.add(start, end)

    def wrote(self, asked: float, got: float, ended: float) -> None:
        with self._lock:
            self.writes += 1
            self.timed[_WRITER_WAIT].add(asked, got)
            self.timed[_WRITER_HELD].add(got, ended)
            self._covered.add(asked, ended)

    def yielded(self, start: float, end: float) -> None:
        with self._lock:
            self.screens_waits += 1
            self.timed[_SCREENS_WAIT].add(start, end)
            self._covered.add(start, end)

    def waited_for_storage(self, start: float, end: float) -> None:
        with self._lock:
            self.storage_waits += 1
            self.timed[_STORAGE_WAIT].add(start, end)
            self._covered.add(start, end)

    def waited_for_step(self, start: float, end: float) -> None:
        with self._lock:
            self.timed[_STEP_WAIT].add(start, end)
            self._covered.add(start, end)

    def waited_for_model(self, start: float, end: float) -> None:
        with self._lock:
            self.model_waits += 1
            self.timed[_MODEL_WAIT].add(start, end)
            self._covered.add(start, end)

    def opened(self, path: str | None = None) -> None:
        with self._lock:
            self.opens += 1
            if path is not None:
                self.last_opened = path

    def launched(
        self, start: float, end: float, read_bytes: int, peak_bytes: int | None = None
    ) -> None:
        with self._lock:
            self.launches += 1
            self.timed[_TOOL].add(start, end)
            self.tool_read_bytes += read_bytes
            if peak_bytes is not None:
                self.tool_peak_bytes = max(self.tool_peak_bytes or 0, peak_bytes)
            self._covered.add(start, end)

    def counted(self, event: str) -> None:
        with self._lock:
            self.folded[event] = self.folded.get(event, 0) + 1

    def summary(self, ended: float | None = None) -> dict[str, Any]:
        ended = time.perf_counter() if ended is None else ended
        parts: dict[str, int] = {}

        def took(name: str, spent: _Spent) -> int:
            union = round(spent.within(self.began, ended) * 1000)
            if round(spent.summed * 1000) > union + 1:
                parts[name] = round(spent.summed * 1000)
            return union

        with self._lock:
            covered_ms = self._covered.within(self.began, ended) * 1000
            timed = {name: took(name, spent) for name, spent in self.timed.items()}
            stages = {name: took(name, spent) for name, spent in sorted(self.stages.items())}
            folded = dict(sorted(self.folded.items()))
        wall_ms = (ended - self.began) * 1000
        return {
            "wall_ms": round(wall_ms),
            "ran_ms": round(self.ran_ms),
            "covered_ms": round(covered_ms),
            "covered_pct": round(100 * covered_ms / wall_ms, 1) if wall_ms > 0 else 100.0,
            "writer_wait_ms": timed[_WRITER_WAIT],
            "writer_held_ms": timed[_WRITER_HELD],
            "writes": self.writes,
            "read_ms": timed[_READ],
            "reads": self.reads,
            "storage_wait_ms": timed[_STORAGE_WAIT],
            "screens_wait_ms": timed[_SCREENS_WAIT],
            "screens_waits": self.screens_waits,
            "storage_waits": self.storage_waits,
            "step_wait_ms": timed[_STEP_WAIT],
            "model_wait_ms": timed[_MODEL_WAIT],
            "model_waits": self.model_waits,
            "opens": self.opens,
            "launches": self.launches,
            "tool_ms": timed[_TOOL],
            "tool_read_bytes": self.tool_read_bytes,
            "tool_peak_memory_mb": megabytes(self.tool_peak_bytes),
            "stages": stages,
            "parts_ms": dict(sorted(parts.items())),
            "folded": folded,
            "loop_backlog_ms": _loop_backlog_ms(),
        }


_JOB_COST: ContextVar[JobCost | None] = ContextVar("sift_job_cost", default=None)


def job_cost() -> JobCost | None:
    return _JOB_COST.get()


@contextmanager
def costing(cost: JobCost | None) -> Iterator[JobCost | None]:
    token = _JOB_COST.set(cost)
    try:
        yield cost
    finally:
        _JOB_COST.reset(token)


def note_storage_wait(start: float, end: float) -> None:
    cost = _JOB_COST.get()
    if cost is not None:
        cost.waited_for_storage(start, end)


def note_step_wait(start: float, end: float) -> None:
    cost = _JOB_COST.get()
    if cost is not None:
        cost.waited_for_step(start, end)


_READING_FOR: ContextVar[tuple[JobCost, ...] | None] = ContextVar("sift_reading_for", default=None)


@contextmanager
def reading_for(costs: Iterable[JobCost | None]) -> Iterator[None]:
    token = _READING_FOR.set(tuple(cost for cost in costs if cost is not None))
    try:
        yield
    finally:
        _READING_FOR.reset(token)


def note_model_wait(start: float, end: float) -> None:
    costs = _READING_FOR.get()
    if costs is None:
        own = _JOB_COST.get()
        costs = () if own is None else (own,)
    for cost in costs:
        cost.waited_for_model(start, end)


def note_opened(path: object = None) -> None:
    cost = _JOB_COST.get()
    if cost is not None:
        cost.opened(None if path is None else str(path))


_LOG_LEVELS = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}


def _loop_backlog_ms() -> float | None:
    if _backlog_source is None:
        return None
    try:
        return round(_backlog_source() * 1000, 1)
    except Exception:
        return None


@contextmanager
def timing_hook(
    stage: str,
    *,
    level: str = "info",
    slow_ms: float | None = None,
    sql: str | None = None,
    **fields: Any,
) -> Iterator[Timing]:
    log = get_logger(_TIMING_LOGGER)
    started = time.perf_counter()
    timing = Timing(started)
    failed = stopped = False
    try:
        yield timing
    except BaseException as failure:
        failed = True
        stopped = isinstance(failure, asyncio.CancelledError)
        raise
    finally:
        ended = time.perf_counter()
        cost = _JOB_COST.get()
        if cost is not None:
            cost.staged(stage, started, ended)
        elapsed_ms, split = timing._split(ended)
        judged_ms = split.get("ran_ms", elapsed_ms)
        backlog_ms = _loop_backlog_ms()
        behind = backlog_ms is not None and backlog_ms > BACKLOGGED_SECONDS * 1000
        if backlog_ms is not None:
            split = {**split, "loop_backlog_ms": backlog_ms}
        chosen = level
        if (slow_ms is not None and not failed and judged_ms > slow_ms and not behind) or (
            failed and not stopped and level == "debug"
        ):
            chosen = "warning" if failed else max(level, SLOW_LEVEL, key=_LOG_LEVELS.__getitem__)
        _report_work(stage, elapsed_ms)
        measured = timing._measured
        rows = measured.get("rows")
        if isinstance(rows, int):
            _report_rows(stage, rows, sql)
            if rows >= WIDE_READ_ROWS and not failed:
                chosen = max(chosen, SLOW_LEVEL, key=_LOG_LEVELS.__getitem__)
        # quirk: In Python a return inside finally swallows the exception on its way out
        if logging.getLogger(_TIMING_LOGGER).isEnabledFor(_LOG_LEVELS[chosen]):
            getattr(log, chosen)(
                "timing",
                stage=stage,
                duration_ms=elapsed_ms,
                failed=failed,
                **split,
                **measured,
                **fields,
            )


def timed(stage: str) -> Callable[[F], F]:

    def decorate(fn: F) -> F:
        import inspect

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                with timing_hook(stage):
                    return await fn(*args, **kwargs)

            return cast(F, async_wrapper)

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            with timing_hook(stage):
                return fn(*args, **kwargs)

        return cast(F, wrapper)

    return decorate
