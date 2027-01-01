# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass

from sift.kernel.config import vendored_tool

YTDLP_BINARY = vendored_tool("yt-dlp")
GALLERYDL_BINARY = vendored_tool("gallery-dl")


@dataclass(frozen=True, slots=True)
class Pacing:
    seconds_between_requests: float
    retries: int
    timeout_seconds: float
    wait_after_too_many_requests: float
    bytes_per_second: int | None
    wait_chosen: bool = False


PACING = Pacing(
    seconds_between_requests=0.5,
    retries=3,
    timeout_seconds=30.0,
    wait_after_too_many_requests=60.0,
    bytes_per_second=None,
)


@dataclass(frozen=True, slots=True)
class Filters:
    at_least_bytes: int | None
    at_most_bytes: int | None


FILTERS = Filters(at_least_bytes=None, at_most_bytes=None)


QUALITY_COMPATIBLE = "compatible"

QUALITY_BEST = "best"


@dataclass(frozen=True, slots=True)
class RunPolicy:
    pacing: Pacing = PACING
    filters: Filters = FILTERS
    quality: str = QUALITY_COMPATIBLE
    verbose: bool = False


POLICY = RunPolicy()

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

SUBPROCESS_TIMEOUT_SECONDS = 600.0

JS_RUNTIME = "quickjs"

JS_RUNTIME_NG_MIN_VERSION = "0.12.0"
