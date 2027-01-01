# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from pathlib import Path
from typing import cast

from sift.kernel.public_net import TOOL_PROXY, Traffic
from sift.slices.download.sources.resolved import NameFacts
from sift.slices.download.sources.tuning import (
    DEFAULT_USER_AGENT,
    GALLERYDL_BINARY,
    JS_RUNTIME,
    POLICY,
    QUALITY_BEST,
    YTDLP_BINARY,
    RunPolicy,
)


class Shape(StrEnum):
    NUMBER = "number"
    SIZE = "size"
    SWITCH = "switch"
    OPTIONAL = "optional"


@dataclass(frozen=True, slots=True)
class Concern:
    value: str
    ytdlp: str | None
    gallerydl: str | None
    shape: Shape = Shape.NUMBER


CONCERNS: tuple[Concern, ...] = (
    Concern(
        "pacing.seconds_between_requests", ytdlp="--sleep-requests", gallerydl="--sleep-request"
    ),
    Concern("pacing.seconds_between_requests", ytdlp="--sleep-interval", gallerydl="--sleep"),
    Concern("pacing.retries", ytdlp="--retries", gallerydl="--retries"),
    Concern("pacing.timeout_seconds", ytdlp="--socket-timeout", gallerydl="--http-timeout"),
    Concern("pacing.wait_after_too_many_requests", ytdlp=None, gallerydl="--sleep-429"),
    Concern(
        "pacing.bytes_per_second",
        ytdlp="--limit-rate",
        gallerydl="--limit-rate",
        shape=Shape.OPTIONAL,
    ),
    Concern(
        "filters.at_least_bytes",
        ytdlp="--min-filesize",
        gallerydl="--filesize-min",
        shape=Shape.SIZE,
    ),
    Concern(
        "filters.at_most_bytes",
        ytdlp="--max-filesize",
        gallerydl="--filesize-max",
        shape=Shape.SIZE,
    ),
    Concern("verbose", ytdlp="--verbose", gallerydl="--verbose", shape=Shape.SWITCH),
)


_SIFT_OWNED: frozenset[str] = frozenset(
    {
        "--output",
        "--directory",
        "--no-playlist",
        "--no-warnings",
        "--newline",
        "--progress-template",
        "--print-to-file",
        "--js-runtimes",
        "-S",
        "--restrict-filenames",
        "--continue",
        "--user-agent",
        "--cookies",
        "--proxy",
        "--flat-playlist",
        "--print",
        "--impersonate",
        "--ignore-config",
        "--no-plugin-dirs",
        "--config-ignore",
    }
)

_YTDLP_OWN_ONLY = ("--ignore-config", "--no-plugin-dirs")
_GALLERYDL_OWN_ONLY = ("--config-ignore",)


IMPERSONATE_TARGET = "chrome"


def _as_a_browser(wanted: bool) -> list[str]:
    return ["--impersonate", IMPERSONATE_TARGET] if wanted else []


# quirk: yt-dlp prints an unknown field as NA
PROGRESS_TEMPLATE = (
    "download:sift-progress %(progress.downloaded_bytes)s %(progress.total_bytes)s "
    "%(progress.total_bytes_estimate)s"
)

PROGRESS_MARKER = "sift-progress"

TOOL_FACTS_FILE = "sift-facts.json"
TOOL_FACTS_TEMPLATE = "after_move:%(.{id,title,upload_date,timestamp,extractor_key,filepath})j"

_NO_SITE_READER = "Generic"


ALLOWED_OPTIONS: frozenset[str] = _SIFT_OWNED | {
    flag for concern in CONCERNS for flag in (concern.ytdlp, concern.gallerydl) if flag is not None
}


REFUSED: dict[str, str] = {
    "--exec": "runs any command on the computer running Sift, which isn't a download setting by any reading. "
    "This is the option the whole allow-list exists for",
    "--exec-after": "runs an arbitrary command once a download finishes, which is the same thing "
    "with a delay in front of it",
    "--config-locations": "reads a configuration file chosen by whoever passed the option, and such "
    "a file can carry every option refused here",
    "--config": "the same for the other tool, a file of options chosen by whoever passed it",
    "--config-yaml": "the same again, in another format, which is why it's listed separately",
    "--prefer-insecure": "deliberately drops to an unencrypted connection, in an application whose "
    "whole posture is the opposite",
    "--username": "stores a password rather than a session and walks straight into two-factor. On "
    "exactly the Sites that matter, it's the fastest way to be locked out. Logins are cookies",
    "--password": "stores the password half of the same thing, with the same consequences",
    "--twofactor": "a one-time code has no place in stored settings. It's stale seconds later",
    "--download-archive": "a second record of what has been downloaded, which will disagree with "
    "the ledger. There's one answer to that question and it's Sift's",
    "--paths": "decides where the tool writes, which is the staging containment every file's one "
    "way into the library depends on",
    "--destination": "the other tool's way of deciding where it writes. Note this is NOT "
    "--directory, which Sift sets itself and which confines the tool to one folder",
    "--load-info-json": "reads a file describing what to download, chosen by whoever passed it. "
    "It's a way to point a download at something nobody typed into the box",
}


def _leaf(policy: RunPolicy, path: str) -> object:
    value: object = policy
    for part in path.split("."):
        value = getattr(value, part)
    return value


def _decided(policy: RunPolicy, tool: str) -> list[str]:
    options: list[str] = []
    for concern in CONCERNS:
        flag = getattr(concern, tool)
        if flag is None:
            continue
        value = _leaf(policy, concern.value)
        if concern.shape is Shape.SWITCH:
            if value:
                options.append(flag)
        elif value is not None:
            options += [
                flag,
                str(int(cast(float, value)) if concern.shape is Shape.SIZE else value),
            ]
    return options


# quirk: yt-dlp fails outright when a format filter matches nothing, where a sort always leaves a choice
_SORT_BY_QUALITY = {
    "compatible": "vcodec:h264,ext:mp4",
    QUALITY_BEST: "res,fps,vcodec:av01,ext:mp4",
}


def build_ytdlp_argv(
    url: str,
    dest_dir: Path,
    *,
    cookies_file: Path | None = None,
    proxy: str | None = None,
    policy: RunPolicy = POLICY,
    as_a_browser: bool = False,
) -> list[str]:
    argv = [
        YTDLP_BINARY,
        *_YTDLP_OWN_ONLY,
        "--output",
        str(dest_dir / "%(title).80B [%(id).40B].%(ext)s"),
        "--no-playlist",
        "--no-warnings",
        "--newline",
        "--progress-template",
        PROGRESS_TEMPLATE,
        "--print-to-file",
        TOOL_FACTS_TEMPLATE,
        str(dest_dir / TOOL_FACTS_FILE),
        # quirk: yt-dlp does not reach for a JavaScript engine beside it unless it is named
        "--js-runtimes",
        JS_RUNTIME,
        "-S",
        _SORT_BY_QUALITY.get(policy.quality, _SORT_BY_QUALITY["compatible"]),
        "--restrict-filenames",
        "--continue",
        "--user-agent",
        DEFAULT_USER_AGENT,
        *_decided(policy, "ytdlp"),
        *_as_a_browser(as_a_browser),
    ]
    if cookies_file is not None:
        argv += ["--cookies", str(cookies_file)]
    argv += _through_the_proxy(proxy)
    argv += ["--", url]
    return argv


def _through_the_proxy(route: str | None) -> list[str]:
    return ["--proxy", TOOL_PROXY.address_for(route)]


def proxy_traffic(command: list[str]) -> Traffic | None:
    if "--proxy" not in command:
        return None
    return TOOL_PROXY.traffic_of(command[command.index("--proxy") + 1])


def tool_name_facts(dest_dir: Path) -> dict[str, NameFacts]:
    try:
        text = (dest_dir / TOOL_FACTS_FILE).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    found: dict[str, NameFacts] = {}
    for line in text.splitlines():
        try:
            said = json.loads(line)
        except ValueError:
            continue
        if not isinstance(said, dict) or said.get("extractor_key") == _NO_SITE_READER:
            continue
        where = said.get("filepath")
        if not isinstance(where, str) or not where:
            continue
        found[Path(where).name] = NameFacts(
            id=_text(said.get("id")),
            title=_text(said.get("title")),
            posted=_posted(said.get("timestamp"), said.get("upload_date")),
        )
    return found


def _text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    return value.strip() or None


def _posted(timestamp: object, upload_date: object) -> datetime | date | None:
    if isinstance(timestamp, (int, float)) and not isinstance(timestamp, bool) and timestamp > 0:
        try:
            return datetime.fromtimestamp(timestamp, UTC)
        except (OverflowError, OSError, ValueError):
            pass
    if isinstance(upload_date, str) and len(upload_date) == 8 and upload_date.isdecimal():
        try:
            return datetime.strptime(upload_date, "%Y%m%d").date()
        except ValueError:
            return None
    return None


def build_enumerate_argv(
    url: str,
    *,
    policy: RunPolicy = POLICY,
    proxy: str | None = None,
    as_a_browser: bool = False,
) -> list[str]:
    return [
        YTDLP_BINARY,
        *_YTDLP_OWN_ONLY,
        "--flat-playlist",
        "--print",
        "%(url)s",
        "--no-warnings",
        "--user-agent",
        DEFAULT_USER_AGENT,
        *_decided(policy, "ytdlp"),
        *_as_a_browser(as_a_browser),
        *_through_the_proxy(proxy),
        "--",
        url,
    ]


def build_gallerydl_argv(
    url: str,
    dest_dir: Path,
    *,
    cookies_file: Path | None = None,
    proxy: str | None = None,
    policy: RunPolicy = POLICY,
) -> list[str]:
    argv = [
        GALLERYDL_BINARY,
        *_GALLERYDL_OWN_ONLY,
        "--directory",
        str(dest_dir),
        "--user-agent",
        DEFAULT_USER_AGENT,
        *_decided(policy, "gallerydl"),
    ]
    if cookies_file is not None:
        argv += ["--cookies", str(cookies_file)]
    argv += _through_the_proxy(proxy)
    argv += ["--", url]
    return argv
