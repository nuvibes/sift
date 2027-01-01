# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import asyncio
import io
import json
import logging
import re
import socket
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

import pytest
import structlog
from fastapi import FastAPI
from fastapi.testclient import TestClient

import sift.slices
from sift.kernel import redaction
from sift.kernel.config import get_settings
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobContext, JobQueue, WorkerPool, registered_handlers
from sift.kernel.jobs.queue import Job, JobState
from sift.kernel.log import apply_log_preferences, configure_logging, get_logger
from sift.main import create_app
from sift.testing.leaving_the_machine import no_model_arrives
from sift.testing.routes import leaf_routes
from sift.wiring import lifespan
from tests.gates.test_authz_matrix import (
    WEBSOCKET,
    _methods_of,
    fill,
    mounted_routes,
)

pytestmark = [pytest.mark.gate, pytest.mark.integration]


_HEARD = "diagnostics.capture_can_hear_the_app"


@contextmanager
def capture_events() -> Iterator[list[dict[str, object]]]:
    events: list[dict[str, object]] = []
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                structlog.processors.JSONRenderer(),
            ],
        )
    )
    root = logging.root
    root.addHandler(handler)

    get_logger(__name__).info(_HEARD)
    if _HEARD not in buffer.getvalue():
        root.removeHandler(handler)
        raise AssertionError(
            "the log capture is not receiving what the application writes, so every check in this "
            "file would report the app as silent. Something earlier in this run left the logging "
            "pipeline unable to deliver records: a replaced handler list, a raised level, or a "
            "logger bound under an earlier configuration."
        )
    buffer.seek(0)
    buffer.truncate(0)

    try:
        yield events
    finally:
        root.removeHandler(handler)
        for line in buffer.getvalue().splitlines():
            line = line.strip()
            if line:
                with suppress(json.JSONDecodeError):
                    events.append(json.loads(line))


def timing_records(events: list[dict[str, object]]) -> list[dict[str, object]]:
    return [event for event in events if event.get("event") == "timing"]


def request_records(events: list[dict[str, object]]) -> list[dict[str, object]]:
    return [event for event in events if event.get("event") == "http.request"]


SAFE_TIMING_FIELDS = frozenset(
    {
        "event",
        "level",
        "timestamp",
        "stage",
        "duration_ms",
        "waited_ms",
        "ran_ms",
        "failed",
        "job_type",
        "job_id",
        "file_size",
        "file_type",
        "statement",
        "component",
        "to_version",
        "asset_id",
        "media_type",
        "encoder",
        "frames",
        "root_id",
        "rows",
        "loop_backlog_ms",
    }
)

SAFE_REQUEST_FIELDS = frozenset(
    {
        "event",
        "level",
        "timestamp",
        "method",
        "route",
        "status",
        "duration_ms",
        "correlation_id",
        "reason",
    }
)

_TEMPLATE_KEYS = frozenset({"route"})

_LEAKS: tuple[re.Pattern[str], ...] = (
    re.compile(r"/home/|/usr/home/|/Users/|/Volumes/", re.IGNORECASE),
    re.compile(r"[A-Za-z]:\\Users\\", re.IGNORECASE),
    re.compile(r"\\\\[^\\]+\\"),
    re.compile(r"\bhttps?://|\bftp://"),
    re.compile(r"\.(?:mp4|mkv|mov|avi|webm|m4v|jpe?g|png|gif|webp)\b", re.IGNORECASE),
    re.compile(r"[^\s@]+@[^\s@]+\.[A-Za-z]{2,}"),
)


def leaks_in(record: dict[str, object]) -> list[str]:
    found: list[str] = []
    for key, value in record.items():
        if key in _TEMPLATE_KEYS or not isinstance(value, str):
            continue
        if any(pattern.search(value) for pattern in _LEAKS):
            found.append(f"{key}={value!r}")
    return found


def _planted_job(job_type: str) -> Job:
    return Job(
        id=new_id(),
        parent_id=None,
        type=job_type,
        state=JobState.RUNNING,
        priority=0,
        payload={},
        progress=0.0,
        attempts=1,
        max_attempts=1,
        claimed_by="conformance",
        heartbeat_at=None,
        error=None,
        note=None,
        run_after=None,
        created_at=0,
        updated_at=0,
    )


@pytest.fixture
def booted_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))

    async def _no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", _no_workers)
    no_model_arrives(monkeypatch)
    monkeypatch.setattr(lifespan, "apply_log_preferences", lambda **_: None)
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


def sweep_routes(client: TestClient, app: FastAPI) -> set[tuple[str, str]]:
    asked: set[tuple[str, str]] = set()
    for method, path in mounted_routes(app):
        if method == WEBSOCKET:
            continue
        filled = fill(path, {name: new_id() for name in _params_in(path)})
        with suppress(Exception):
            client.request(method, filled)
        asked.add((method, path))
    return asked


_PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)(?::[^{}]+)?\}")


def _params_in(path: str) -> set[str]:
    return {match.group(1) for match in _PLACEHOLDER.finditer(path)}


async def test_every_registered_job_type_emits_a_timing_record(booted_app: FastAPI) -> None:
    handler_count = 0
    untimed: list[str] = []
    bad_duration: list[str] = []
    async with booted_app.router.lifespan_context(booted_app):
        handlers = registered_handlers()
        handler_count = len(handlers)

        queue = JobQueue(booted_app.state.database)
        pool = WorkerPool(queue, concurrency=1)
        apply_log_preferences(detailed=True, per_file_bytes=0)

        for job_type, handler in handlers.items():
            context = JobContext(
                job=_planted_job(job_type), worker_id="conformance", queue=queue, capabilities=None
            )
            with capture_events() as events, suppress(BaseException):
                await asyncio.wait_for(pool._invoke(handler, context), timeout=30)
            recorded = [
                record
                for record in timing_records(events)
                if record.get("stage") == "job" and record.get("job_type") == job_type
            ]
            if not recorded:
                untimed.append(job_type)
            elif not isinstance(recorded[0].get("duration_ms"), int | float):
                bad_duration.append(job_type)

    assert handler_count, "no job handlers registered; the app did not finish starting"
    assert not untimed, (
        f"these job types ran without a timing record: {sorted(untimed)}. A job is timed by the "
        "pool that runs it, so one that is not means the work reached a worker some other way."
    )
    assert not bad_duration, f"these job types recorded no duration: {sorted(bad_duration)}"


def route_targets(app: FastAPI) -> set[tuple[str, str]]:
    targets: set[tuple[str, str]] = set()
    for _full, route in leaf_routes(app.routes):
        path = getattr(route, "path", None)
        if not isinstance(path, str):
            continue
        for method in _methods_of(route):
            if method != WEBSOCKET:
                targets.add((method, path))
    return targets


def untimed_routes(
    targets: set[tuple[str, str]], events: list[dict[str, object]]
) -> set[tuple[str, str]]:
    timed = {(record.get("method"), record.get("route")) for record in request_records(events)}
    return {target for target in targets if target not in timed}


def test_every_mounted_route_emits_a_request_timing_record(booted_app: FastAPI) -> None:
    with TestClient(booted_app) as client, capture_events() as events:
        sweep_routes(client, booted_app)

    missing = untimed_routes(route_targets(booted_app), events)
    assert not missing, (
        f"these routes answered without a request-timing record: {sorted(missing)}. Every route is "
        "timed by a middleware it inherits by being mounted, so one that is not was mounted outside "
        "it."
    )


def test_no_route_is_changed_by_what_this_machine_is_called(
    booted_app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = sorted({path for _, path in mounted_routes(booted_app)})
    words = {word for path in paths for word in re.findall(r"[^\W\d_]{4,}", path)}
    assert "desktop" in words

    changed = []
    for word in sorted(words):
        for name in (word, word.upper(), word.capitalize()):
            monkeypatch.setattr(socket, "gethostname", lambda name=name: name)
            monkeypatch.setattr(redaction, "_HOSTNAME", redaction._own_hostname())
            changed += [(name, path) for path in paths if redaction.hide_identity(path) != path]
    assert not changed, f"a machine's name struck a route's own word: {changed[:5]}"


NAMED_STAGES: tuple[tuple[str, str, str], ...] = (
    ("database read", "sift.kernel.db", '_judged("db.read"'),
    ("database write", "sift.kernel.db", '_judged("db.write"'),
    ("hashing", "sift.kernel.content.hashing", 'timing_hook("content.hash"'),
    ("ffprobe", "sift.slices.media_jobs.probing", 'timing_hook("probe.'),
    ("thumbnail", "sift.slices.media_jobs.thumbnails", 'timing_hook("thumbnail.render"'),
    ("preview", "sift.slices.media_jobs.previews", 'timing_hook("preview.encode"'),
    ("sprite", "sift.slices.media_jobs.sprites", 'timing_hook("sprite.render"'),
    ("transcode", "sift.slices.player.transcode", 'timing_hook(f"player.render.'),
    ("request waterfall", "sift.main", '"http.request"'),
)


@pytest.mark.parametrize(
    ("stage", "module", "marker"),
    NAMED_STAGES,
    ids=[stage for stage, _, _ in NAMED_STAGES],
)
def test_named_stage_is_emitted_by_its_owner(stage: str, module: str, marker: str) -> None:
    import importlib

    source = Path(importlib.import_module(module).__file__ or "").read_text(encoding="utf-8")
    assert marker in source, (
        f"the {stage!r} stage is no longer emitted as expected by {module}. If it was renamed, the "
        "slow-path analysis that reads this name back has to be updated in step, on purpose."
    )


def _collect_records(app: FastAPI) -> list[dict[str, object]]:
    with TestClient(app) as client, capture_events() as events:
        sweep_routes(client, app)
    return timing_records(events) + request_records(events)


def test_timing_records_carry_no_identifying_data(booted_app: FastAPI) -> None:
    records = _collect_records(booted_app)
    assert records, "the sweep produced no records to check"

    for record in records:
        allowed = (
            SAFE_REQUEST_FIELDS if record.get("event") == "http.request" else SAFE_TIMING_FIELDS
        )
        stray = set(record) - allowed
        assert not stray, (
            f"a {record.get('event')!r} record carries fields not in the contract: {sorted(stray)}. "
            "Add them to the allowlist only once you have decided the value is safe to share."
        )
        leaks = leaks_in(record)
        assert not leaks, f"a {record.get('event')!r} record carries identifying data: {leaks}"


def test_timing_records_are_clean_even_with_redaction_turned_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("SIFT_LOG_UNREDACTED", "true")

    async def _no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", _no_workers)
    get_settings.cache_clear()
    try:
        app = create_app()
        records = _collect_records(app)
        assert records, "the sweep produced no records to check"
        for record in records:
            leaks = leaks_in(record)
            assert not leaks, (
                f"with redaction off, a {record.get('event')!r} record carries identifying data: "
                f"{leaks}. The record should not contain it in the first place."
            )
    finally:
        get_settings.cache_clear()


def test_no_slice_logs_outside_the_kernel() -> None:
    slices_dir = Path(sift.slices.__file__ or "").parent
    raw_print = re.compile(r"(?<![\w.])print\s*\(")

    offenders: list[str] = []
    for source_file in slices_dir.rglob("*.py"):
        if "tests" in source_file.parts:
            continue
        text = source_file.read_text(encoding="utf-8")
        if raw_print.search(text) or "logging.getLogger" in text:
            offenders.append(str(source_file.relative_to(slices_dir.parent)))

    assert not offenders, (
        f"these slice files log outside the kernel logger: {sorted(offenders)}. Use `get_logger` so "
        "the record goes through redaction like every other."
    )


async def test_a_job_run_off_the_seam_produces_no_record(job_queue: JobQueue) -> None:
    configure_logging("INFO", redact_personal=True)
    apply_log_preferences(detailed=True, per_file_bytes=0)

    async def handler(_: JobContext) -> None:
        return None

    context = JobContext(
        job=_planted_job("planted"), worker_id="conformance", queue=job_queue, capabilities=None
    )
    pool = WorkerPool(job_queue, concurrency=1)

    with capture_events() as through_the_seam:
        await pool._invoke(handler, context)
    assert any(
        record.get("job_type") == "planted" for record in timing_records(through_the_seam)
    ), "a handler run through the pool must record"

    with capture_events() as off_the_seam:
        await handler(context)
    assert not any(
        record.get("job_type") == "planted" for record in timing_records(off_the_seam)
    ), "a handler run off the seam must not record: if it does, the check cannot catch a bypass"


def test_the_route_check_catches_a_route_that_was_not_timed() -> None:
    route = ("GET", "/planted")
    assert untimed_routes({route}, []) == {route}
    assert (
        untimed_routes({route}, [{"event": "http.request", "method": "GET", "route": "/planted"}])
        == set()
    )


def test_the_contract_catches_a_field_it_does_not_allow() -> None:
    assert set({"event": "timing", "abs_path": "x"}) - SAFE_TIMING_FIELDS == {"abs_path"}
    assert leaks_in({"detail": "/home/kate/Videos/holiday.mp4"})
    assert not leaks_in({"stage": "job", "job_type": "probe", "duration_ms": 12})
    assert not leaks_in({"event": "http.request", "route": "/api/assets/{asset_id}/hls/index.m3u8"})


_LEVELS = frozenset({"debug", "info", "warning", "error", "exception", "critical", "bind"})
_CARRIES_FIELDS = frozenset({"bound_contextvars", "bind_contextvars", "timing_hook", "measured"})


def blanked_fields(source: str) -> list[tuple[int, str]]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        said = ast.unparse(node.func).rsplit(".", 1)
        logs = len(said) == 2 and said[1] in _LEVELS and "log" in said[0].lower()
        if logs or said[-1] in _CARRIES_FIELDS:
            found += [
                (node.lineno, one.arg)
                for one in node.keywords
                if one.arg is not None and redaction._key_is_secret(one.arg)
            ]
    return found


def test_no_log_field_is_named_like_a_secret() -> None:
    source = Path(sift.slices.__file__ or "").parents[1]
    guilty = [
        f"{path.relative_to(source).as_posix()}:{line} {field}"
        for path in sorted(source.rglob("*.py"))
        if "tests" not in path.parts
        for line, field in blanked_fields(path.read_text(encoding="utf-8"))
    ]
    assert not guilty, (
        "the log blanks the whole value of a field with this name, so the record says nothing. "
        "Name the field for what it holds, with none of the parts in "
        f"sift.kernel.redaction._SECRET_KEY_PARTS: {guilty}"
    )


def test_a_field_the_log_would_blank_is_found() -> None:
    planted = (
        "log.info('theater.opened', session=one, files=3)\n"
        "self._log.warning('theater.closed', session_count=3)\n"
        "with timing_hook('sign_in', token_kind='short'):\n"
        "    catalog.add('a', cookie='b')\n"
    )
    assert blanked_fields(planted) == [(1, "session"), (3, "token_kind")]
