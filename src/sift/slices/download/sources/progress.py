# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now
from sift.kernel.wiring import Part
from sift.slices.download.sources.argv import PROGRESS_MARKER

REPORT_EVERY_SECONDS = 0.25


@dataclass(frozen=True, slots=True)
class Progress:
    done_bytes: int = 0
    total_bytes: int | None = None
    total_is_estimated: bool = False
    done_files: int = 0
    total_files: int | None = None
    bytes_per_second: float | None = None
    seconds_left: float | None = None

    @property
    def fraction(self) -> float | None:
        if self.total_files and self.total_files > 1:
            return min(1.0, self.done_files / self.total_files)
        if self.total_bytes:
            return min(1.0, self.done_bytes / self.total_bytes)
        if self.total_files:
            return min(1.0, self.done_files / self.total_files)
        return None


Report = Callable[[Progress], None]


def nowhere(_progress: Progress) -> None: ...


@dataclass
class Watcher:
    clock: Callable[[], float] = time.monotonic
    latest: Progress = field(default_factory=Progress)
    _anchor_at: float = 0.0
    _anchor_bytes: int = 0
    _started: bool = False

    def update(self, reading: Progress) -> Progress:
        now = self.clock()
        if not self._started or reading.done_bytes < self._anchor_bytes:
            self._anchor_at = now
            self._anchor_bytes = reading.done_bytes
            self._started = True

        elapsed = now - self._anchor_at
        moved = reading.done_bytes - self._anchor_bytes
        rate = moved / elapsed if elapsed > 0 and moved > 0 else None

        left: float | None = None
        if rate and reading.total_bytes:
            remaining = reading.total_bytes - reading.done_bytes
            left = remaining / rate if remaining > 0 else 0.0

        self.latest = Progress(
            done_bytes=reading.done_bytes,
            total_bytes=reading.total_bytes,
            done_files=reading.done_files,
            total_files=reading.total_files,
            bytes_per_second=rate,
            seconds_left=left,
        )
        return self.latest


class Registry:
    def __init__(self) -> None:
        self._watching: dict[str, Watcher] = {}

    def reporter(self, download_id: str) -> Report:
        watcher = self._watching.setdefault(download_id, Watcher())

        def report(reading: Progress) -> None:
            watcher.update(reading)
            announce_now(EVERY_ADMIN, About.DOWNLOADS)

        return report

    def of(self, download_id: str) -> Progress | None:
        watcher = self._watching.get(download_id)
        return watcher.latest if watcher is not None else None

    def all(self) -> dict[str, Progress]:
        return {download_id: watcher.latest for download_id, watcher in self._watching.items()}

    def hold(self, download_id: str) -> None:
        watcher = self._watching.get(download_id)
        if watcher is not None:
            watcher.latest = replace(watcher.latest, bytes_per_second=None, seconds_left=None)

    def forget(self, download_id: str) -> None:
        self._watching.pop(download_id, None)


_LINE = re.compile(rf"^{re.escape(PROGRESS_MARKER)}\s+(\S+)\s+(\S+)\s+(\S+)$")


def read_tool_line(line: str) -> Progress | None:
    found = _LINE.match(line.strip())
    if found is None:
        return None
    done, total, estimate = (_number(part) for part in found.groups())
    if done is None:
        return None
    return Progress(
        done_bytes=done,
        total_bytes=total if total is not None else estimate,
        total_is_estimated=total is None and estimate is not None,
    )


def _number(text: str) -> int | None:
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


_PLAYLIST_ITEM = re.compile(r"^\[download\]\s+Downloading item (\d+) of (\d+)\b", re.IGNORECASE)


def read_playlist_line(line: str) -> tuple[int, int] | None:
    found = _PLAYLIST_ITEM.match(line.strip())
    if found is None:
        return None
    return int(found.group(1)), int(found.group(2))


_GALLERY_FILE = re.compile(r"^(?:# )?/\S+")


def looks_like_a_finished_file(line: str) -> bool:
    return bool(_GALLERY_FILE.match(line.strip()))


__all__ = [
    "REPORT_EVERY_SECONDS",
    "Progress",
    "Registry",
    "Report",
    "Watcher",
    "looks_like_a_finished_file",
    "nowhere",
    "read_playlist_line",
    "read_tool_line",
]


PROGRESS: Part[Registry] = Part("download_progress")
