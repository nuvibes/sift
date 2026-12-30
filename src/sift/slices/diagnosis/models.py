# SPDX-License-Identifier: AGPL-3.0-or-later
"""A recording on the wire: what the browser sends on Stop, bounded, and what comes back."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from sift.kernel.wire import Wire

#: Every figure a browser sends is a duration or a size inside a five-minute window.
Ms = Annotated[float, Field(ge=0, le=3_600_000)]
Count = Annotated[int, Field(ge=0, le=10_000_000)]

#: What the browser may send; past these the recording is refused, never cut silently.
MOST_REQUESTS = 3000
MOST_LONG_TASKS = 1000
MOST_VIDEOS = 8


class BrowserRequest(Wire):
    """One of Sift's own requests as the browser timed it, by route template and id only."""

    correlation_id: Annotated[str | None, Field(pattern=r"^[0-9A-HJKMNP-TV-Z]{26}$")] = None
    route: Annotated[str, Field(max_length=160)]
    started_ms: Ms
    queued_ms: Ms
    waiting_ms: Ms
    download_ms: Ms
    total_ms: Ms
    transfer_bytes: Count = 0


class RecordedLongTask(Wire):
    started_ms: Ms
    duration_ms: Ms


class ScrollFrames(Wire):
    """Frame pacing while scrolling: how many frames, how many over 50 ms, and those frames' time."""

    frames: Count = 0
    slow_frames: Count = 0
    slow_frames_ms: Ms = 0.0
    worst_ms: Ms = 0.0


class RecordedVideo(Wire):
    stalls: Count = 0
    stalled_ms: Ms = 0.0
    dropped: Count = 0
    total: Count = 0
    bitrate_bps: Annotated[float | None, Field(ge=0, le=10_000_000_000)] = None


class DeviceSaid(Wire):
    """What the browser says of its device, where it says anything."""

    cores: Annotated[int | None, Field(ge=1, le=1024)] = None
    memory_gb: Annotated[float | None, Field(ge=0, le=4096)] = None


class RecordedDevice(Wire):
    """The device a recording was made on: Sift's own hardware report where it runs Sift, else what
    its browser said."""

    cores: int | None = None
    memory_gb: float | None = None
    runs_sift: bool = False


class NetworkProbe(Wire):
    """Three tiny timed requests and one fixed-size download, made on Stop."""

    latency_ms: list[Ms] = Field(default=[], max_length=3)
    megabytes_per_second: Annotated[float | None, Field(ge=0, le=100_000)] = None


class BrowserHalf(Wire):
    requests: list[BrowserRequest] = Field(default=[], max_length=MOST_REQUESTS)
    long_tasks: list[RecordedLongTask] = Field(default=[], max_length=MOST_LONG_TASKS)
    frames: ScrollFrames = ScrollFrames()
    videos: list[RecordedVideo] = Field(default=[], max_length=MOST_VIDEOS)
    device: DeviceSaid = DeviceSaid()
    probe: NetworkProbe = NetworkProbe()


class RecordingStop(Wire):
    #: None when this browser was not the one that pressed Start.
    browser: BrowserHalf | None = None


class RecordingStarted(Wire):
    id: str
    started_at: str
    most_seconds: float
    #: Every route template the server declares, so the browser names a request by its template.
    routes: list[str]


class RecordingRunning(Wire):
    id: str
    started_at: str
    seconds_left: float
    #: Closed after five minutes, waiting for the browser that pressed Start to send its half.
    ended_by_itself: bool


class KeptRecording(Wire):
    id: str
    started_at: str
    seconds: float
    headline: str


class RecorderState(Wire):
    running: RecordingRunning | None
    kept: list[KeptRecording]


class FindingLink(Wire):
    section: str
    setting: str | None = None


class RecordingFinding(Wire):
    name: str
    share: float
    headline: str
    figure: str
    context: str
    link: FindingLink | None
    at_the_same_time: bool


class RecordedRequest(Wire):
    route: str
    correlation_id: str | None
    status: int | None
    total_ms: float
    browser_ms: float | None
    queued_ms: float | None
    network_ms: float | None
    server_ms: float | None
    database_wait_ms: float
    database_ms: float
    slow: bool


class RecordedStatement(Wire):
    statement: str
    stage: str
    runs: int
    total_ms: float
    worst_ms: float
    over_budget: int
    budget_ms: float


class RecordedSample(Wire):
    at_ms: float
    processor_sift: float | None = None
    processor_others: float | None = None
    #: The system's side: the kernel, interrupts and the system's own services, in neither of the
    #: two above. None in a recording made before Sift kept it.
    processor_system: float | None = None
    engine_others: float | None = None
    memory_free: float | None = None
    #: What Sift's own processes hold of it. None in a recording made before Sift kept it.
    memory_sift: float | None = None
    workers: int | None = None
    stepping_back: bool = False
    turbo: bool = False
    backlog_ms: float | None = None
    thread_wait_ms: float | None = None
    read_wait_ms: float | None = None


class Recording(Wire):
    id: str
    started_at: str
    seconds: float
    ended_by_itself: bool
    findings: list[RecordingFinding]
    waited_ms: float
    explained_share: float
    not_explained: str | None
    settle: str | None
    notes: list[str]
    requests: list[RecordedRequest]
    statements: list[RecordedStatement]
    samples: list[RecordedSample]
    device: RecordedDevice | None
    probe: NetworkProbe | None
