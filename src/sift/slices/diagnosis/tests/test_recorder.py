# SPDX-License-Identifier: AGPL-3.0-or-later
"""A recording's switches: on for its window only, and the person's own setting put back exactly."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest
import structlog

from sift.kernel import log as kernel_log
from sift.slices.diagnosis import recorder as recorder_module
from sift.slices.diagnosis.capture import Listener, Window
from sift.slices.diagnosis.recorder import AlreadyRecording, NotRecording, Recorder
from sift.slices.diagnosis.tests.scene import cid
from sift.testing.eventually import HELD_SECONDS, until

BIG = 64 * 1024 * 1024


def quiet() -> dict[str, Any]:
    return {}


class Kept:
    def __init__(self) -> None:
        self.documents: list[dict[str, Any]] = []

    async def __call__(self, document: dict[str, Any]) -> dict[str, Any]:
        self.documents.append(document)
        return document


def switches() -> tuple[bool, bool]:
    """Whether a write sink is set, and whether requests are tagged."""
    return kernel_log._write_sink is not None, kernel_log._tag_requests


def listening() -> list[Listener]:
    return kernel_log.listening(Listener)


@pytest.fixture(autouse=True)
def boot_level() -> Any:
    chosen = kernel_log._chosen_detailed
    yield
    kernel_log._chosen_detailed = chosen
    kernel_log.hold_detailed(False)
    kernel_log.tag_requests(False)
    kernel_log.set_write_sink(None)


@pytest.mark.parametrize("chosen", [False, True])
async def test_detail_is_held_for_the_window_and_the_setting_put_back_exactly(chosen: bool) -> None:
    kernel_log.apply_log_preferences(detailed=chosen, per_file_bytes=BIG)
    before = kernel_log.root_level()
    recorder, kept = Recorder(), Kept()
    running = recorder.start(quiet, kept)
    assert kernel_log.root_level() == logging.DEBUG
    # The settings applier runs every few seconds meanwhile and must not undo the hold.
    kernel_log.apply_log_preferences(detailed=chosen, per_file_bytes=BIG)
    assert kernel_log.root_level() == logging.DEBUG
    await recorder.stop(running.id, None, kept)
    assert kernel_log.root_level() == before
    assert before == (logging.DEBUG if chosen else max(kernel_log._boot_level, logging.INFO))


async def test_nothing_listens_outside_a_recording() -> None:
    recorder, kept = Recorder(), Kept()
    assert listening() == [] and switches() == (False, False)
    running = recorder.start(quiet, kept)
    assert listening() == [running.listener]
    assert switches() == (True, True)
    assert not running.sampler.done()
    await recorder.stop(running.id, None, kept)
    await asyncio.sleep(0)
    assert listening() == [] and switches() == (False, False)
    assert running.sampler.done()


async def test_one_recording_at_a_time_and_stop_names_its_own() -> None:
    recorder, kept = Recorder(), Kept()
    running = recorder.start(quiet, kept)
    with pytest.raises(AlreadyRecording):
        recorder.start(quiet, kept)
    with pytest.raises(NotRecording):
        await recorder.stop(cid(7), None, kept)
    await recorder.stop(running.id, {"requests": []}, kept)
    assert kept.documents[0]["browser"] == {"requests": []}
    assert recorder.running is None


async def test_a_recording_ends_by_itself_and_waits_for_the_browser(monkeypatch: Any) -> None:
    monkeypatch.setattr(recorder_module, "SAMPLE_SECONDS", 0.01)
    recorder, kept = Recorder(most_seconds=0.05, grace=0.05), Kept()
    running = recorder.start(lambda: {"workers": 3}, kept)
    await until(lambda: kept.documents, "the recording kept")
    assert running.ended_by_itself and running.closed
    assert kept.documents[0]["ended_by_itself"]
    assert kept.documents[0]["server"]["samples"][0]["workers"] == 3
    assert listening() == []


async def test_a_browser_half_sent_in_the_grace_is_kept() -> None:
    recorder, kept = Recorder(most_seconds=0.01, grace=HELD_SECONDS), Kept()
    running = recorder.start(quiet, kept)
    await until(lambda: running.closed, "the recording ended")
    assert recorder.running is running
    await recorder.stop(running.id, {"requests": []}, kept)
    assert len(kept.documents) == 1 and kept.documents[0]["browser"] == {"requests": []}


async def test_abandon_puts_everything_back() -> None:
    recorder, kept = Recorder(), Kept()
    recorder.start(quiet, kept)
    await recorder.abandon()
    await recorder.abandon()
    assert listening() == [] and recorder.running is None and kept.documents == []


async def test_a_request_is_tagged_only_while_recording() -> None:
    with kernel_log.request_tagged(cid(1)):
        assert "correlation_id" not in structlog.contextvars.get_contextvars()
    kernel_log.tag_requests(True)
    with kernel_log.request_tagged(cid(1)):
        assert structlog.contextvars.get_contextvars()["correlation_id"] == cid(1)
    assert "correlation_id" not in structlog.contextvars.get_contextvars()


def test_a_write_block_is_told_only_to_a_listener() -> None:
    heard: list[tuple[float, float, float]] = []
    kernel_log.report_write_block(1.0, 2.0, 3.0)
    kernel_log.set_write_sink(lambda *block: heard.append(block))
    kernel_log.report_write_block(1.0, 2.0, 3.0)

    def broken(*_block: float) -> None:
        raise ZeroDivisionError

    kernel_log.set_write_sink(broken)
    kernel_log.report_write_block(1.0, 2.0, 3.0)
    assert heard == [(1.0, 2.0, 3.0)]


def test_the_listener_keeps_only_sifts_own_records_by_their_fields() -> None:
    window = Window(clock=lambda: 5.0)
    listener = Listener(window)
    record = logging.LogRecord("sift.timing", logging.INFO, "x", 1, "text", None, None)
    listener.emit(record)
    line = {
        "event": "http.request",
        "route": "/api/assets",
        "status": 200,
        "duration_ms": 12.0,
        "correlation_id": cid(1),
        "method": "GET",
    }
    listener.emit(logging.LogRecord("sift.main", logging.INFO, "x", 1, line, None, None))
    broken = logging.LogRecord(
        "sift.main",
        logging.INFO,
        "x",
        1,
        {
            "event": "timing",
            "stage": "db.read",
            "statement": "select:assets#1f3c9a2b",
            "duration_ms": object(),
        },
        None,
        None,
    )
    listener.emit(broken)
    assert list(window.requests) == [cid(1)]
