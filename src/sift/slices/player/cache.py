# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from sift.kernel.log import get_logger
from sift.kernel.threads import waits_on_storage
from sift.kernel.wiring import Part

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Entry:
    key: str
    size_bytes: int


class SegmentCache:
    def __init__(self, directory: Path, *, max_bytes: int) -> None:
        if max_bytes <= 0:
            raise ValueError("a cache cap must be a positive number of bytes")
        self._directory = directory
        self._max_bytes = max_bytes
        self._entries: OrderedDict[str, Entry] = OrderedDict()
        self._total_bytes = 0

    @property
    def total_bytes(self) -> int:
        return self._total_bytes

    @property
    def max_bytes(self) -> int:
        return self._max_bytes

    def __contains__(self, key: str) -> bool:
        return key in self._entries

    def __len__(self) -> int:
        return len(self._entries)

    def keys(self) -> tuple[str, ...]:
        return tuple(self._entries)

    def path_for(self, key: str) -> Path:
        return self._directory / key

    def touch(self, key: str) -> Path | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        path = self.path_for(key)
        if not path.exists():
            self._forget(key)
            return None
        self._entries.move_to_end(key)
        return path

    def admit(self, key: str, size_bytes: int) -> bool:
        if size_bytes < 0:
            raise ValueError("a segment cannot have a negative size")

        if key in self._entries:
            self._forget(key)

        if size_bytes > self._max_bytes:
            log.info(
                "player.segment_too_large_to_cache",
                key=key,
                size_bytes=size_bytes,
                max_bytes=self._max_bytes,
            )
            return False

        self._evict_until_room_for(size_bytes)
        self._entries[key] = Entry(key=key, size_bytes=size_bytes)
        self._total_bytes += size_bytes
        return True

    @waits_on_storage
    def reload(self) -> int:
        try:
            entries = list(os.scandir(self._directory))
        except OSError:
            return 0
        found: list[tuple[float, str, int]] = []
        for entry in entries:
            try:
                if not entry.is_file(follow_symlinks=False) or entry.name.startswith(".build-"):
                    continue
                stat = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            found.append((stat.st_mtime, entry.name, stat.st_size))
        for _, key, size in sorted(found):
            if not self.admit(key, size):
                _unlink(self.path_for(key))
        kept = len(self._entries)
        log.info(
            "player.segment_cache_reloaded",
            found=len(found),
            kept=kept,
            bytes=self._total_bytes,
            max_bytes=self._max_bytes,
        )
        return kept

    def discard(self, key: str) -> None:
        if key in self._entries:
            self._forget(key)
        _unlink(self.path_for(key))

    def discard_asset(self, asset_id: str) -> int:
        prefix = f"{asset_id}-"
        held = [key for key in self._entries if key.startswith(prefix)]
        for key in held:
            self.discard(key)
        if held:
            log.info("player.segments_discarded", asset_id=asset_id, segments=len(held))
        return len(held)

    def resize(self, max_bytes: int) -> bool:
        if max_bytes <= 0:
            raise ValueError("a cache cap must be a positive number of bytes")
        if max_bytes == self._max_bytes:
            return False
        self._max_bytes = max_bytes
        self._evict_until_room_for(0)
        return True

    def _evict_until_room_for(self, size_bytes: int) -> None:
        while self._entries and self._total_bytes + size_bytes > self._max_bytes:
            oldest = next(iter(self._entries))
            _unlink(self.path_for(oldest))
            self._forget(oldest)
            log.debug("player.segment_evicted", key=oldest)

    def _forget(self, key: str) -> None:
        entry = self._entries.pop(key)
        self._total_bytes -= entry.size_bytes


def _unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as error:
        log.warning("player.segment_unlink_failed", path=str(path), error=str(error))


def size_on_disk(path: Path) -> int:
    try:
        return os.stat(path).st_size
    except OSError:
        return 0


SEGMENT_CACHE: Part[SegmentCache] = Part("segment_cache")
