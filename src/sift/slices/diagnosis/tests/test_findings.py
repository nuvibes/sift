# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each finding is said on a recording that has its cause, and stays silent on one that does not."""

from __future__ import annotations

import pytest

from sift.kernel.db_writer import WRITE_HELD_BUDGET_MS
from sift.kernel.jobs.registry import job_name
from sift.slices.diagnosis.judge import NOT_EXPLAINED, SETTLE_AGAIN, SETTLE_BROWSER, judge
from sift.slices.diagnosis.tests.scene import Scene, cid

SLOW_READ = "select:assets#1f3c9a2b"


def names(scene: Scene) -> list[str]:
    return [one["name"] for one in judge(scene.document())["findings"]]


def slow_request(scene: Scene, n: int = 1, *, browser_ms: float = 1500.0) -> None:
    scene.request(n, at_ms=0.0, server_ms=1400.0, browser_ms=browser_ms)


# --- the network -------------------------------------------------------------------------------


def test_the_network_is_named_when_the_browser_waited_far_longer_than_the_server_took() -> None:
    scene = Scene()
    scene.request(1, at_ms=0.0, server_ms=100.0, browser_ms=1500.0, network_ms=1300.0)
    scene.browser["probe"] = {"latency_ms": [180.0, 200.0, 220.0], "megabytes_per_second": 0.4}
    verdict = judge(scene.document())
    assert [one["name"] for one in verdict["findings"]] == ["network"]
    said = verdict["findings"][0]
    assert said["share"] > 0.8
    assert "200 ms" in said["context"] and "0.4 MB/s" in said["context"]


def test_the_network_stays_silent_when_the_server_took_the_time() -> None:
    scene = Scene()
    scene.request(1, at_ms=0.0, server_ms=1400.0, browser_ms=1500.0, network_ms=20.0)
    assert "network" not in names(scene)


def test_a_browser_request_is_joined_by_its_id_never_by_the_time() -> None:
    scene = Scene()
    # The server's quick line at the very moment the browser's slow request began, another id.
    scene.request(1, at_ms=0.0, server_ms=100.0)
    scene.browser["requests"].append(
        {
            "correlation_id": cid(2),
            "route": "/api/assets",
            "started_ms": 0.0,
            "queued_ms": 0.0,
            "waiting_ms": 1400.0,
            "download_ms": 100.0,
            "total_ms": 1500.0,
            "transfer_bytes": 10,
        }
    )
    verdict = judge(scene.document())
    assert "network" not in [one["name"] for one in verdict["findings"]]
    unjoined = [one for one in verdict["requests"] if one["browser_ms"] == 1500.0]
    assert unjoined[0]["server_ms"] is None


# --- a slow statement --------------------------------------------------------------------------


def test_a_slow_statement_is_named_by_its_shape_when_it_ran_inside_the_slow_request() -> None:
    scene = Scene()
    slow_request(scene)
    scene.statement(1, at_ms=200.0, name=SLOW_READ, ran_ms=1200.0)
    verdict = judge(scene.document())
    assert verdict["findings"][0]["name"] == "slow_statement"
    assert SLOW_READ in verdict["findings"][0]["figure"]
    assert verdict["statements"][0]["statement"] == SLOW_READ


def test_a_slow_statement_of_other_work_is_not_blamed_for_a_request() -> None:
    scene = Scene()
    slow_request(scene)
    scene.statement(None, at_ms=200.0, name=SLOW_READ, ran_ms=1200.0)
    # Another request's own slow statement, at the same moment, is that request's.
    scene.request(2, at_ms=100.0, server_ms=900.0, browser_ms=900.0)
    scene.statement(2, at_ms=300.0, name=SLOW_READ, ran_ms=800.0)
    assert "slow_statement" not in names(scene)


# --- the writer held by background work ----------------------------------------------------------


def test_a_write_that_waited_names_the_task_that_held_the_writer() -> None:
    scene = Scene()
    slow_request(scene)
    scene.write_block(50.0, 1300.0, 1320.0, n=1)
    scene.write_block(0.0, 10.0, 1300.0, task="probe")
    verdict = judge(scene.document())
    said = [one for one in verdict["findings"] if one["name"] == "writer_held"]
    assert said and job_name("probe") in said[0]["figure"]
    assert said[0]["link"] == {"section": "tasks"}


def test_a_write_held_by_another_request_names_no_task() -> None:
    scene = Scene()
    slow_request(scene)
    scene.write_block(50.0, 1300.0, 1320.0, n=1)
    scene.write_block(0.0, 10.0, 1300.0, n=2)
    assert "writer_held" not in names(scene)


def test_a_wait_under_the_writers_budget_is_not_a_finding() -> None:
    scene = Scene()
    slow_request(scene)
    short = WRITE_HELD_BUDGET_MS - 10
    scene.write_block(50.0, 50.0 + short, 60.0 + short, n=1)
    scene.write_block(0.0, 10.0, 50.0 + short, task="probe")
    assert "writer_held" not in names(scene)


# --- the loop, the device, other programs --------------------------------------------------------


def test_a_held_loop_during_the_request_is_said_at_the_same_time() -> None:
    scene = Scene()
    slow_request(scene)
    scene.event(1000.0, "loop.held", seconds=0.8, worst_seconds=0.8, occurrences=1)
    said = judge(scene.document())["findings"][0]
    assert said["name"] == "loop_behind" and said["at_the_same_time"]
    assert "at the same time" in said["headline"]


def test_a_held_loop_long_after_the_request_is_not_blamed() -> None:
    scene = Scene()
    slow_request(scene)
    scene.event(30_000.0, "loop.held", seconds=0.8, worst_seconds=0.8, occurrences=1)
    assert "loop_behind" not in names(scene)


def test_background_work_on_the_whole_device_points_to_eco_mode() -> None:
    scene = Scene()
    slow_request(scene)
    for at in (500.0, 1000.0, 1500.0):
        scene.sample(at, stepping_back=False, processor_sift=92.0, workers=12)
    said = judge(scene.document())["findings"][0]
    assert said["name"] == "background_whole_device"
    assert said["link"]["section"] == "performance"


def test_background_work_while_eco_mode_steps_back_is_not_a_finding() -> None:
    scene = Scene()
    slow_request(scene)
    for at in (500.0, 1000.0, 1500.0):
        scene.sample(at, stepping_back=True, processor_sift=92.0)
    assert "background_whole_device" not in names(scene)


def test_other_programs_over_their_bar_are_said() -> None:
    scene = Scene()
    slow_request(scene)
    for at in (500.0, 1000.0, 1500.0):
        scene.sample(at, processor_others=70.0)
    assert names(scene)[0] == "others_busy"


def test_other_programs_under_their_bar_are_not() -> None:
    scene = Scene()
    slow_request(scene)
    for at in (500.0, 1000.0, 1500.0):
        scene.sample(at, processor_others=10.0, memory_free=50.0)
    assert "others_busy" not in names(scene)


@pytest.mark.parametrize(
    ("held", "figure"),
    [
        ((30.0, 61.2, 55.0), "As little as 4% of memory was free, with Sift using 61%."),
        ((None, None, None), "As little as 4% of memory was free."),
    ],
    ids=["what Sift held at the fullest reading", "a recording made before Sift kept it"],
)
def test_memory_almost_full_says_what_sift_held_and_blames_no_other_program(
    held: tuple[float | None, ...], figure: str
) -> None:
    scene = Scene()
    slow_request(scene)
    for at, free, own in zip((500.0, 1000.0, 1500.0), (6.0, 4.0, 5.0), held, strict=True):
        scene.sample(at, processor_others=10.0, memory_free=free, memory_sift=own)
    said = judge(scene.document())["findings"]
    assert "others_busy" not in names(scene)
    (low,) = [one for one in said if one["name"] == "memory_low"]
    assert low["headline"] == (
        "The computer running Sift was almost out of memory at the same time."
    )
    assert low["figure"] == figure


def test_busy_programs_with_little_memory_are_said_once() -> None:
    scene = Scene()
    slow_request(scene)
    for at in (500.0, 1000.0, 1500.0):
        scene.sample(at, processor_others=70.0, memory_free=4.0)
    assert "others_busy" in names(scene)
    assert "memory_low" not in names(scene)


# --- the browser -------------------------------------------------------------------------------


def test_a_busy_browser_with_quick_answers_is_this_device() -> None:
    scene = Scene()
    scene.request(1, at_ms=0.0, server_ms=20.0, browser_ms=40.0)
    scene.browser["long_tasks"] = [{"started_ms": 100.0, "duration_ms": 900.0}]
    said = judge(scene.document())["findings"]
    assert [one["name"] for one in said] == ["browser_busy"]
    assert said[0]["context"] == (
        "This device's browser reports at least 8 CPU threads and at least 8 GB of memory."
    )


def test_a_busy_browser_is_not_blamed_while_the_answers_themselves_were_slow() -> None:
    scene = Scene()
    slow_request(scene)
    scene.browser["long_tasks"] = [{"started_ms": 100.0, "duration_ms": 900.0}]
    assert "browser_busy" not in names(scene)


# --- video -------------------------------------------------------------------------------------


def video(stalls: int, stalled_ms: float, dropped: int, total: int) -> dict[str, object]:
    return {
        "stalls": stalls,
        "stalled_ms": stalled_ms,
        "dropped": dropped,
        "total": total,
        "bitrate_bps": 8_000_000.0,
    }


def test_a_stall_while_the_storage_waited_is_the_storage() -> None:
    scene = Scene()
    scene.browser["videos"] = [video(3, 4000.0, 0, 900)]
    scene.event(2000.0, "lanes.waited", storage="//nas/first/videos", seconds=2.0, first=True)
    said = judge(scene.document())["findings"]
    assert said[0]["name"] == "video_storage" and said[0]["at_the_same_time"]


def test_a_stall_with_no_storage_evidence_names_no_cause() -> None:
    scene = Scene()
    scene.browser["videos"] = [video(3, 4000.0, 0, 900)]
    verdict = judge(scene.document())
    assert verdict["findings"] == []
    assert verdict["not_explained"] == NOT_EXPLAINED


def test_a_slow_storage_against_the_videos_bitrate_is_the_storage() -> None:
    scene = Scene()
    scene.browser["videos"] = [video(1, 1000.0, 0, 900)]
    scene.sample(
        500.0,
        storages={"s1": {"remote": True, "active": 1, "waiting": 0, "achieved_mb_per_second": 0.5}},
    )
    assert names(scene) == ["video_storage"]


def test_dropped_frames_with_no_stall_are_decoding() -> None:
    scene = Scene()
    scene.browser["videos"] = [video(0, 0.0, 300, 1000)]
    assert names(scene) == ["video_decoding"]


def test_dropped_frames_while_the_video_stalled_are_not_called_decoding() -> None:
    scene = Scene()
    scene.browser["videos"] = [video(2, 500.0, 300, 1000)]
    assert "video_decoding" not in names(scene)


# --- storage -----------------------------------------------------------------------------------


def test_a_slow_requests_own_wait_for_its_storage_is_said() -> None:
    scene = Scene()
    slow_request(scene)
    scene.event(
        800.0, "lanes.waited", storage="//nas/first", seconds=1.0, first=True, correlation_id=cid(1)
    )
    assert names(scene)[0] == "storage_slow"


def test_another_works_wait_for_storage_is_not_this_requests() -> None:
    scene = Scene()
    slow_request(scene)
    scene.event(800.0, "lanes.waited", storage="//nas/first", seconds=1.0, first=True)
    assert "storage_slow" not in names(scene)


def test_a_storage_that_stopped_answering_during_the_request_is_said() -> None:
    scene = Scene()
    slow_request(scene)
    scene.event(100.0, "lanes.read_stopped_answering", storage="//nas/first")
    assert "storage_stopped" in names(scene)


def test_a_storage_that_answered_again_before_the_request_is_not_blamed() -> None:
    scene = Scene()
    scene.event(10.0, "lanes.read_stopped_answering", storage="//nas/first")
    scene.event(20.0, "lanes.storage_answers_again", storage="//nas/first")
    scene.request(1, at_ms=5000.0, server_ms=1500.0, browser_ms=1500.0)
    assert "storage_stopped" not in names(scene)


# --- the verdict as a whole --------------------------------------------------------------------


def test_nothing_slow_says_so_with_the_slowest_and_never_a_cause() -> None:
    scene = Scene()
    scene.request(1, at_ms=0.0, server_ms=120.0, browser_ms=300.0)
    scene.request(2, at_ms=10.0, server_ms=20.0, browser_ms=40.0)
    scene.sample(500.0, processor_others=90.0)
    verdict = judge(scene.document())
    assert [one["name"] for one in verdict["findings"]] == ["nothing_slow"]
    assert "300 ms" in verdict["findings"][0]["figure"]
    assert verdict["not_explained"] is None


def test_a_wait_nothing_explains_says_so_and_what_would_settle_it() -> None:
    scene = Scene()
    slow_request(scene)
    verdict = judge(scene.document())
    assert verdict["findings"] == []
    assert verdict["not_explained"] == NOT_EXPLAINED
    assert verdict["settle"] == SETTLE_AGAIN


def test_a_half_explained_wait_still_says_most_is_not_explained() -> None:
    scene = Scene()
    slow_request(scene, 1)
    slow_request(scene, 2)
    scene.statement(1, at_ms=200.0, name=SLOW_READ, ran_ms=500.0)
    verdict = judge(scene.document())
    assert verdict["explained_share"] < 0.5
    assert verdict["not_explained"] == NOT_EXPLAINED


def test_without_the_browser_the_verdict_asks_for_it() -> None:
    scene = Scene()
    scene.with_browser = False
    slow_request(scene)
    verdict = judge(scene.document())
    assert verdict["settle"] == SETTLE_BROWSER
    assert any("browser" in note for note in verdict["notes"])


def test_findings_are_ranked_by_the_share_of_the_wait_each_explains() -> None:
    scene = Scene()
    slow_request(scene, 1)
    scene.statement(1, at_ms=200.0, name=SLOW_READ, ran_ms=300.0)
    scene.request(2, at_ms=0.0, server_ms=100.0, browser_ms=1500.0, network_ms=1300.0)
    verdict = judge(scene.document())
    shares = [one["share"] for one in verdict["findings"]]
    assert [one["name"] for one in verdict["findings"]] == ["network", "slow_statement"]
    assert shares == sorted(shares, reverse=True)


def device_line(device: dict[str, object], probe: dict[str, object] | None = None) -> str:
    scene = Scene()
    scene.request(1, at_ms=0.0, server_ms=20.0, browser_ms=40.0)
    scene.browser["long_tasks"] = [{"started_ms": 100.0, "duration_ms": 900.0}]
    scene.browser["device"] = device
    if probe is not None:
        scene.browser["probe"] = probe
    (said,) = judge(scene.document())["findings"]
    assert said["name"] == "browser_busy"
    return str(said["context"])


@pytest.mark.parametrize(
    ("device", "line"),
    [
        (
            {"cores": 24, "memory_gb": 32.0},
            "This device's browser reports at least 24 CPU threads and at least 32 GB of memory.",
        ),
        (
            {"cores": 8, "memory_gb": 64.0},
            "This device's browser reports at least 8 CPU threads and at least 64 GB of memory.",
        ),
        (
            {"cores": 12, "memory_gb": 16.0},
            "This device's browser reports at least 12 CPU threads and about 16 GB of memory.",
        ),
        ({"cores": 1, "memory_gb": None}, "This device's browser reports at least 1 CPU thread."),
        (
            {"cores": None, "memory_gb": 0.5},
            "This device's browser reports about 0.5 GB of memory.",
        ),
        ({"cores": None, "memory_gb": None}, "This browser doesn't describe its device."),
        ({}, "This browser doesn't describe its device."),
        (
            {"cores": 24, "memory_gb": 64, "runs_sift": True},
            "This device is the computer running Sift, with 24 CPU threads and 64 GB of memory.",
        ),
        (
            {"cores": 24, "memory_gb": None, "runs_sift": True},
            "This device is the computer running Sift, with 24 CPU threads.",
        ),
        # A recording kept from when the browser's own word for its connection was kept too.
        (
            {"cores": 24, "memory_gb": 32.0, "connection": "4g"},
            "This device's browser reports at least 24 CPU threads and at least 32 GB of memory.",
        ),
    ],
)
def test_the_device_is_said_only_as_far_as_it_is_known(
    device: dict[str, object], line: str
) -> None:
    assert device_line(device) == line


@pytest.mark.parametrize(
    ("latency", "rate", "line"),
    [
        (
            [3.1, 2.2, 9.0],
            84.0,
            "A round trip to Sift took 3 ms and a download ran at 84.0 MB/s.",
        ),
        ([0.3, 0.4, 0.2], None, "A round trip to Sift took under 1 ms."),
        ([], 84.0, "A download ran at 84.0 MB/s."),
    ],
)
def test_the_connection_is_said_as_the_recorder_timed_it(
    latency: list[float], rate: float | None, line: str
) -> None:
    said = device_line({"cores": 8}, {"latency_ms": latency, "megabytes_per_second": rate})
    assert said == f"This device's browser reports at least 8 CPU threads. {line}"
