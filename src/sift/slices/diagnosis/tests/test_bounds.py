# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every list a recording keeps stops at its bound and says lines were left out."""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.routing import Mount, Route

from sift.kernel import device_load
from sift.slices.diagnosis import capture, kept, sources
from sift.slices.diagnosis.capture import Listener, Window
from sift.slices.diagnosis.judge import judge
from sift.slices.diagnosis.router import route_templates
from sift.slices.diagnosis.tests.scene import Scene, cid
from sift.testing.eventually import until


@pytest.fixture
def small(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "MOST_REQUESTS",
        "MOST_STATEMENTS_PER_REQUEST",
        "MOST_STATEMENT_NAMES",
        "MOST_WRITE_BLOCKS",
        "MOST_EVENTS",
        "MOST_SAMPLES",
    ):
        monkeypatch.setattr(capture, name, 2)


@pytest.mark.usefixtures("small")
def test_each_list_stops_at_its_bound() -> None:
    scene = Scene()
    for n in range(4):
        scene.request(n, at_ms=n, server_ms=10.0)
        scene.statement(1, at_ms=n, name=f"select:assets#0000000{n}", ran_ms=1.0)
        scene.statement(None, at_ms=n, name="select:assets#00000000", ran_ms=1.0)
        scene.write_block(0.0, 1.0, 2.0)
        scene.event(n, "loop.held", seconds=0.1)
        scene.sample(n)
    server = scene.window.as_dict()
    assert len(server["requests"]) == 2
    assert len(server["totals"]) == 2
    assert len(server["statements"][cid(1)]) == 2
    assert len(server["writes"]) == 2 and len(server["events"]) == 2
    assert len(server["samples"]) == 2
    assert server["dropped"] > 0
    assert (
        "Sift left out some lines to keep the recording small." in judge(scene.document())["notes"]
    )


def test_a_line_without_its_id_or_duration_is_not_a_request() -> None:
    window = Window()
    window.take({"event": "http.request", "duration_ms": 5.0}, logging.INFO)
    window.take({"event": "timing", "duration_ms": 5.0}, logging.DEBUG)
    window.take({"event": "http.request", "correlation_id": cid(1)}, logging.INFO)
    assert window.as_dict()["requests"] == {} and window.as_dict()["totals"] == {}


def test_a_held_write_is_kept_with_what_its_time_went_on() -> None:
    window = Window()
    parts = {
        "held_ms": 900,
        "statement_ms": 300,
        "statements_ms": 500,
        "commit_ms": 200,
        "rollback_ms": 0,
        "other_ms": 200,
        "waited_ms": 40,
    }
    window.take({"event": "db.write_held", "blocks": 1, **parts}, logging.DEBUG)
    [kept] = window.as_dict()["events"]
    assert {name: kept.get(name) for name in parts} == parts


def test_a_line_that_breaks_the_window_is_counted_and_the_log_goes_on() -> None:
    window = Window()
    listener = Listener(window)
    record = logging.LogRecord(
        "x", logging.INFO, __file__, 1, {"event": "http.request"}, None, None
    )
    window.take = None  # type: ignore[method-assign,assignment]
    listener.emit(record)
    assert window.dropped == 1


def test_the_sample_reads_only_what_the_watches_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        device_load.READER,
        "latest",
        device_load.Load(
            own=12.34,
            processor=40.0,
            system=20.04,
            engines={"3D": 5.0},
            memory_free=33.3,
            memory_own=21.04,
        ),
        raising=False,
    )
    lanes = SimpleNamespace(
        readings=lambda: {
            "//nas/first/Videos": {
                "remote": True,
                "active": 1,
                "waiting": 2,
                "achieved_mb_per_second": 3.0,
            },
            "C:/disk/idle": {
                "remote": False,
                "active": 0,
                "waiting": 0,
                "achieved_mb_per_second": 0,
            },
        }
    )
    read = sources.reader(
        backlog=SimpleNamespace(latest_seconds=0.5),  # type: ignore[arg-type]
        threads=SimpleNamespace(waiting_seconds=0.0),  # type: ignore[arg-type]
        reads=SimpleNamespace(waiting_seconds=0.01),  # type: ignore[arg-type]
        pool=SimpleNamespace(concurrency=4),  # type: ignore[arg-type]
        lanes=lanes,  # type: ignore[arg-type]
    )
    said: dict[str, Any] = read()
    assert said["backlog_ms"] == 500.0 and said["workers"] == 4 and said["processor_sift"] == 12.3
    assert (said["processor_system"], said["processor_others"]) == (20.0, 40.0)
    assert (said["memory_free"], said["memory_sift"]) == (33.3, 21.0)
    assert list(said["storages"]) == [capture.storage_id("//nas/first/Videos")]
    assert "nas" not in str(said)
    monkeypatch.setattr(device_load.READER, "latest", None, raising=False)
    bare = sources.reader(backlog=None, threads=None, reads=None, pool=None, lanes=None)()
    assert bare["backlog_ms"] is None and "processor_sift" not in bare and "storages" not in bare


def test_a_recording_that_ended_by_itself_says_so() -> None:
    document = Scene().document()
    document["ended_by_itself"] = True
    assert "The recording stopped automatically after 5 minutes." in judge(document)["notes"]


def test_kept_skips_what_it_cannot_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    document = Scene().document()
    kept.save(tmp_path, document, now=time.time())
    broken = kept.folder_of(tmp_path) / f"{cid(98)}.json"
    broken.write_text("{not json", encoding="utf-8")
    assert [one["id"] for one in kept.listed(tmp_path)] == [cid(99)]
    real_stat = Path.stat

    def stat(self: Path, **kwargs: Any) -> os.stat_result:
        if self.name == broken.name:
            raise OSError
        return real_stat(self, **kwargs)

    monkeypatch.setattr(Path, "stat", stat)
    kept.trim(kept.folder_of(tmp_path), now=time.time())
    monkeypatch.undo()
    assert broken.exists()


def test_route_names_come_from_mounted_routers_too() -> None:
    def nothing() -> None:
        return None

    routes = [
        Route("/top", nothing),
        Mount("/inner", routes=[Route("/{item_id}", nothing)]),
        SimpleNamespace(path=None, methods=None),
    ]
    assert route_templates(routes) == ["/top", "/{item_id}"]  # type: ignore[arg-type]


def test_a_window_begun_earlier_keeps_its_start_and_one_requests_statements_stop() -> None:
    assert Window(began=5.0, clock=lambda: 6.0).at_ms() == 1000.0
    scene = Scene()
    for _ in range(capture.MOST_STATEMENTS_PER_REQUEST + 2):
        scene.statement(1, at_ms=1.0, name="select:assets#00000000", ran_ms=1.0)
    assert len(scene.window.as_dict()["statements"][cid(1)]) == capture.MOST_STATEMENTS_PER_REQUEST


@pytest.mark.parametrize(
    ("stopped", "bitrate", "rate", "said"),
    [
        (True, None, None, ["video_storage"]),
        (False, None, 0.5, []),
        (False, 8_000_000.0, None, []),
        (False, 8_000_000.0, 50.0, []),
    ],
)
def test_a_stall_is_the_storage_only_on_its_evidence(
    stopped: bool, bitrate: float | None, rate: float | None, said: list[str]
) -> None:
    scene = Scene()
    scene.browser["videos"] = [
        {"stalls": 2, "stalled_ms": 900.0, "dropped": 0, "total": 500, "bitrate_bps": bitrate}
    ]
    if stopped:
        scene.event(10.0, "lanes.read_stopped_answering", storage="//nas/first", seconds=10.0)
    scene.sample(20.0)
    storages = {"s1": {"remote": True, "active": 1, "waiting": 0, "achieved_mb_per_second": rate}}
    scene.sample(30.0, storages=storages)
    assert [one["name"] for one in judge(scene.document())["findings"]] == said


def test_a_task_holding_the_writer_outside_the_slow_request_is_not_named() -> None:
    scene = Scene()
    scene.write_block(0.0, 10.0, 20.0, task="scan")
    scene.request(1, at_ms=5000.0, server_ms=1500.0, browser_ms=1500.0)
    scene.write_block(5000.0, 6000.0, 6400.0, n=1)
    assert "writer_held" not in [one["name"] for one in judge(scene.document())["findings"]]


async def test_a_sample_that_fails_is_counted_and_the_recording_goes_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.slices.diagnosis import recorder as recorder_module

    monkeypatch.setattr(recorder_module, "SAMPLE_SECONDS", 0.001)

    asked = 0

    def broken() -> dict[str, Any]:
        nonlocal asked
        asked += 1
        raise RuntimeError

    async def finish(document: dict[str, Any]) -> dict[str, Any]:
        return document

    recorder = recorder_module.Recorder(most_seconds=10.0)
    running = recorder.start(broken, finish)
    await until(lambda: asked > 1, "a sample after the one that failed")
    document = await recorder.stop(running.id, None, finish)
    assert document["server"]["dropped"] > 0


def test_a_request_the_server_never_logged_is_not_put_down_to_the_loop() -> None:
    scene = Scene()
    scene.browser["requests"].append(
        {
            "correlation_id": cid(7),
            "route": "/api/assets",
            "started_ms": 10.0,
            "queued_ms": 0.0,
            "waiting_ms": 1800.0,
            "download_ms": 10.0,
            "total_ms": 1810.0,
            "transfer_bytes": 10,
        }
    )
    scene.event(900.0, "loop.held", seconds=0.8)
    assert "loop_behind" not in [one["name"] for one in judge(scene.document())["findings"]]
