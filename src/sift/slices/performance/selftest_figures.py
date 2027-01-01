# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from sift.slices.performance import choosing
from sift.slices.performance.clip import Decode

NEAR_BEST = 0.95

KEEPS_PACE = 0.75

TOO_BUSY_SECONDS = 0.25

BUSY = f"measured while {choosing.DISTURBED}"


async def steady[T](
    take: Callable[[], Awaitable[T]], mark: Callable[[T], T], busy: Callable[[], bool]
) -> T:
    level = await take()
    return mark(level) if busy() else level


def middle_by[T](runs: Sequence[T], *, key: Callable[[T], float]) -> T:
    ordered = sorted(runs, key=key)
    return ordered[(len(ordered) - 1) // 2]


class _Rung(Protocol):
    @property
    def at_once(self) -> int: ...


def near_best[T: _Rung](levels: Sequence[T], *, key: Callable[[T], float]) -> T | None:
    if not levels:
        return None
    top = max(key(one) for one in levels)
    return next(one for one in levels if key(one) >= top * NEAR_BEST)


def midpoint[T: _Rung](levels: Sequence[T], *, key: Callable[[T], float]) -> int | None:
    if len(levels) < 2:
        return None
    best = max(range(len(levels)), key=lambda at: key(levels[at]))
    other = max((levels[at] for at in (best - 1, best + 1) if 0 <= at < len(levels)), key=key)
    total = levels[best].at_once + other.at_once
    if total % 2 or total // 2 in {one.at_once for one in levels}:
        return None
    return total // 2


def sureness(low: float | None, high: float | None, figure: float, unit: str) -> str:
    if low is None or high is None or figure <= 0 or low == high:
        return ""
    apart = round((high - low) / figure * 100)
    margin = round((1 - NEAR_BEST) * 100)
    said = f" The readings ranged from {low:.3g} to {high:.3g} {unit}, {apart}% apart"
    if apart > margin:
        return f"{said}. That's more than {margin}%, so the result may be different next time."
    return f"{said}."


CANT_TELL = {
    choosing.BUSY: f"{choosing.DISTURBED} for most of the time it had",
    choosing.OUT_OF_TIME: "it ran out of time before it tested each number enough times",
    choosing.TOO_CLOSE: "the results varied too much to compare the numbers",
    choosing.NONE_FIT: "every number it tested slowed Sift down",
}


def how_sure(
    why: str | None, *, sure: bool, rounds: int, low: float | None, high: float | None, unit: str
) -> str:
    if why is None:
        return ""
    if sure:
        between = (
            f", between {low:.3g} and {high:.3g} {unit}"
            if low is not None and high is not None
            else ""
        )
        if why == choosing.TIE:
            margin = round((1 - NEAR_BEST) * 100)
            return (
                f" Sift tested each number {rounds} times{between}. The best numbers were "
                f"within {margin}% of each other, so Sift uses the lowest one."
            )
        if why == choosing.SMALLER:
            return (
                f" Sift tested each number {rounds} times{between}. Higher numbers weren't "
                "faster, so Sift uses the lower one."
            )
        return f" Sift tested each number {rounds} times{between}. Higher numbers weren't faster."
    return (
        f" Sift couldn't tell for sure: {CANT_TELL.get(why, why)}. Sift keeps this number until "
        "the benchmark runs again."
    )


@dataclass(frozen=True)
class Level:
    at_once: int
    seconds: float
    finished: int
    worst_lag_seconds: float
    worst_wait_seconds: float
    low: float | None = None
    high: float | None = None
    busy: bool = False
    fell_behind: int = 0
    per_second: float | None = None

    @property
    def throughput(self) -> float:
        if self.per_second is not None:
            return self.per_second
        if self.seconds <= 0:
            return 0.0
        return self.finished / self.seconds

    @property
    def responsive(self) -> bool:
        worst = max(self.worst_lag_seconds, self.worst_wait_seconds)
        return worst < TOO_BUSY_SECONDS and not self.fell_behind


SEEK_BOUND_SECONDS = TOO_BUSY_SECONDS


@dataclass(frozen=True)
class StorageLevel:
    at_once: int
    seconds: float
    bytes_read: int
    seeks: int = 0
    low: float | None = None
    high: float | None = None
    busy: bool = False
    rate: float | None = None

    @property
    def megabytes_per_second(self) -> float:
        if self.rate is not None:
            return self.rate
        if self.seconds <= 0:
            return 0.0
        return self.bytes_read / self.seconds / 1_000_000

    @property
    def files_per_second(self) -> float:
        return self.seeks / self.seconds if self.seconds > 0 else 0.0

    @property
    def seconds_per_seek(self) -> float:
        if self.seeks <= 0 or self.at_once <= 0:
            return 0.0
        return self.seconds * self.at_once / self.seeks

    @property
    def quick_enough(self) -> bool:
        return self.seconds_per_seek < SEEK_BOUND_SECONDS

    def as_dict(self) -> dict[str, object]:
        return {
            "at_once": self.at_once,
            "seconds": round(self.seconds, 2),
            "megabytes": round(self.bytes_read / 1_000_000, 1),
            "megabytes_per_second": round(self.megabytes_per_second, 1),
            "low": self.low,
            "high": self.high,
            "seconds_per_seek": round(self.seconds_per_seek, 4),
            "busy": self.busy,
        }


def _mbps(level: StorageLevel) -> float:
    return level.megabytes_per_second


def reads_worse(level: StorageLevel, top: StorageLevel) -> bool:
    high = _mbps(level) if level.high is None else level.high
    low = _mbps(top) if top.low is None else top.low
    return high < min(low, NEAR_BEST * _mbps(top)) or _mbps(level) < KEEPS_PACE * _mbps(top)


def storage_name(storage: str) -> str:
    bare = storage.rstrip("\\/")
    if len(bare) == 2 and bare[1] == ":":
        return f"drive {bare}"
    return bare or "the system disk"


@dataclass(frozen=True)
class StorageCurve:
    storage: str
    label: str
    remote: bool
    levels: tuple[StorageLevel, ...] = ()
    failed: str | None = None
    lasting: bool = False
    unmeasured: str | None = None
    small: StorageLevel | None = None
    listed_per_second: float | None = None
    archived_share: float | None = None
    archives_at: tuple[int, float, int, float] | None = None
    chosen: int | None = None
    why: str | None = None
    sure: bool = True
    rounds: int = 0
    searched: int | None = None

    @property
    def name(self) -> str:
        return storage_name(self.storage)

    def archives_said(self) -> list[str]:
        if self.archived_share is None:
            return []
        said = [
            (
                f"On {self.name}, about {self.archived_share:.0%} of the photos are inside .zip files. "
                "Photos opened per second includes those photos."
            )
        ]
        if self.archives_at is not None:
            wide, at_wide, half, at_half = self.archives_at
            holds = at_wide >= at_half * NEAR_BEST
            said.append(
                (
                    f"Sift opened {at_wide:.1f} photos inside .zip files a second with {wide} "
                    f"reads at the same time, and {at_half:.1f} with {half}. "
                )
                + (
                    f"Sift uses {wide} for those photos too."
                    if holds
                    else (
                        f"Fewer reads would be faster for those photos, but {wide} is faster for "
                        "your other files."
                    )
                )
            )
        return said

    @property
    def eligible(self) -> tuple[StorageLevel, ...]:
        return tuple(one for at, one in enumerate(self.levels) if at == 0 or one.quick_enough)

    @property
    def best(self) -> StorageLevel | None:
        if self.why is not None:
            return next((one for one in self.levels if one.at_once == self.chosen), None)
        return near_best(self.eligible, key=_mbps)

    @property
    def used(self) -> StorageLevel | None:
        if self.best is None:
            return None
        if self.searched is not None:
            return next((one for one in self.levels if one.at_once == self.searched), None)
        used = top = max(self.eligible, key=_mbps)
        for one in self.levels:
            if one.at_once <= top.at_once:
                continue
            if not one.quick_enough or reads_worse(one, top):
                break
            used = one
        return used

    @property
    def limit(self) -> int | None:
        used = self.used
        return used.at_once if used is not None and (self.remote or self.worse_wider) else None

    @property
    def ceiling(self) -> float | None:
        return max((_mbps(one) for one in self.levels), default=None)

    @property
    def too_slow(self) -> StorageLevel | None:
        used = self.used
        return next(
            (
                one
                for one in self.levels
                if used and one.at_once > used.at_once and not one.quick_enough
            ),
            None,
        )

    @property
    def worse_wider(self) -> bool:
        used = self.used
        if used is None:
            return False
        least = KEEPS_PACE * max(_mbps(one) for one in self.eligible)
        return any(
            not one.quick_enough or _mbps(one) < least
            for one in self.levels
            if one.at_once > used.at_once
        )


@dataclass(frozen=True)
class Measurement:
    cores: int
    levels: tuple[Level, ...] = ()
    failed: str | None = None
    storages: tuple[StorageCurve, ...] = ()
    decode: Decode | None = None
    chosen: int | None = None
    why: str | None = None
    sure: bool = True
    rounds: int = 0

    @property
    def best(self) -> Level | None:
        if self.why is not None:
            return next((one for one in self.levels if one.at_once == self.chosen), None)
        usable = [level for level in self.levels if level.responsive and level.finished]
        return near_best(usable, key=lambda level: level.throughput)

    @property
    def at_ceiling(self) -> bool:
        best = self.best
        return best is not None and bool(self.levels) and best.at_once == self.levels[-1].at_once

    def not_measured(self) -> list[str]:
        said = []
        last = self.levels[-1] if self.levels else None
        if last is not None and not last.responsive:
            said.append(
                f"Sift didn't test encoding more than {last.at_once} at the same time, "
                f"because {last.at_once} already slowed Sift down."
            )
        said += [f"On {one.name}, {one.unmeasured}" for one in self.storages if one.unmeasured]
        said += _busy("Encoding", self.levels)
        for one in self.storages:
            said += _busy(f"On {one.name}, reading", one.levels)
        return said


def _busy(what: str, levels: Sequence[Level] | Sequence[StorageLevel]) -> list[str]:
    widths = [str(one.at_once) for one in levels if one.busy]
    if not widths:
        return []
    return [f"{what} {', '.join(widths)} at the same time was {BUSY}."]
