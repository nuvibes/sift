# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a self-test reading is: the encode and storage levels, a storage's curve, the measurement
they make up, and how sure each chosen number is."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from sift.slices.performance import choosing
from sift.slices.performance.clip import Decode

#: The answer is the smallest level within this share of the best: wider buys only noise.
NEAR_BEST = 0.95

#: Above this the application was not keeping up: the quarter second the server warns at.
TOO_BUSY_SECONDS = 0.25

BUSY = "measured while other programs were busy"


async def steady[T](
    take: Callable[[], Awaitable[T]], mark: Callable[[T], T], busy: Callable[[], bool]
) -> T:
    """A level, marked where other programs were busy: once, as the run's time is kept to."""
    level = await take()
    return mark(level) if busy() else level


def _marked[T: (Level, StorageLevel)](level: T) -> T:
    return replace(level, busy=True)


def middle_by[T](runs: Sequence[T], *, key: Callable[[T], float]) -> T:
    """The whole run in the middle by `key`, so its other readings stay with the number."""
    ordered = sorted(runs, key=key)
    return ordered[(len(ordered) - 1) // 2]


class _Rung(Protocol):
    @property
    def at_once(self) -> int: ...


def near_best[T: _Rung](levels: Sequence[T], *, key: Callable[[T], float]) -> T | None:
    """The smallest level within `NEAR_BEST` of the best one; `levels` are in order of width."""
    if not levels:
        return None
    top = max(key(one) for one in levels)
    return next(one for one in levels if key(one) >= top * NEAR_BEST)


def midpoint[T: _Rung](levels: Sequence[T], *, key: Callable[[T], float]) -> int | None:
    """The whole width halfway between the best level and its better neighbour, if not yet tried."""
    if len(levels) < 2:
        return None
    best = max(range(len(levels)), key=lambda at: key(levels[at]))
    other = max((levels[at] for at in (best - 1, best + 1) if 0 <= at < len(levels)), key=key)
    total = levels[best].at_once + other.at_once
    if total % 2 or total // 2 in {one.at_once for one in levels}:
        return None
    return total // 2


def sureness(low: float | None, high: float | None, figure: float, unit: str) -> str:
    """How far apart a level's runs were, as how sure its number is; empty for one take."""
    if low is None or high is None or figure <= 0 or low == high:
        return ""
    apart = round((high - low) / figure * 100)
    margin = round((1 - NEAR_BEST) * 100)
    said = f" Its runs ranged from {low:.3g} to {high:.3g} {unit}, {apart}% apart"
    if apart > margin:
        return f"{said}: wider than the {margin}% the choice rests on, so another run may differ."
    return f"{said}, inside the {margin}% the choice rests on."


#: Why a choice could not be made, said after "Sift couldn't tell".
CANT_TELL = {
    choosing.BUSY: "other programs were busy for most of the time it had",
    choosing.OUT_OF_TIME: "its time ran out before it had read each number often enough",
    choosing.TOO_CLOSE: "the readings were too close together for the spread between them",
    choosing.NONE_FIT: "none of the numbers it tried finished without Sift falling behind",
}


def how_sure(
    why: str | None, *, sure: bool, rounds: int, low: float | None, high: float | None, unit: str
) -> str:
    """How sure a chosen number is, in a sentence to follow what was measured; empty for a result
    measured the earlier way, which says it with `sureness`."""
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
                f" Sift is sure of this, because each number was read {rounds} times in turn{between}. "
                f"The numbers still in the running did the same work within {margin}%, so the "
                f"smallest of them runs."
            )
        if why == choosing.SMALLER:
            return (
                f" Sift is sure of this, because each number was read {rounds} times in turn{between}. "
                f"No larger number did better by more than the readings spread. So the "
                f"smaller one runs, because more at the same time would cost more for nothing."
            )
        return (
            f" Sift is sure of this, because each number was read {rounds} times in turn{between}. "
            f"Nothing wider did better by more than the readings spread."
        )
    return (
        f" Sift couldn't tell for sure: {CANT_TELL.get(why, why)}. It keeps this until the "
        f"benchmark runs again."
    )


@dataclass(frozen=True)
class Level:
    """One run: how many encodes at the same time, and what came of it."""

    at_once: int
    seconds: float
    """Wall clock for the whole run."""
    finished: int
    """Encodes that actually completed. A failure here is not counted as work done."""
    worst_lag_seconds: float
    """The worst the event loop was held while this level ran."""
    worst_wait_seconds: float
    """The longest anything waited for a free thread while this level ran."""
    low: float | None = None
    high: float | None = None
    """The slowest and quickest of the level's runs, in encodes a second; None on an older reading."""
    busy: bool = False
    fell_behind: int = 0
    per_second: float | None = None
    """The middle of the level's readings, where it was read in turns; None on an older reading."""

    @property
    def throughput(self) -> float:
        """Encodes per second: what levels are compared on."""
        if self.per_second is not None:
            return self.per_second
        if self.seconds <= 0:
            return 0.0
        return self.finished / self.seconds

    @property
    def responsive(self) -> bool:
        """Whether the application stayed usable at this level."""
        worst = max(self.worst_lag_seconds, self.worst_wait_seconds)
        return worst < TOO_BUSY_SECONDS and not self.fell_behind

    def as_dict(self) -> dict[str, object]:
        return {
            "at_once": self.at_once,
            "seconds": round(self.seconds, 2),
            "finished": self.finished,
            "per_second": round(self.throughput, 3),
            "low": self.low,
            "high": self.high,
            "responsive": self.responsive,
            "fell_behind": self.fell_behind,
            "busy": self.busy,
        }


#: A level where one reader waits this long a seek is not advised: every other reader waits as long.
SEEK_BOUND_SECONDS = TOO_BUSY_SECONDS


@dataclass(frozen=True)
class StorageLevel:
    """One run against one storage: how many files were read at the same time, and what came back."""

    at_once: int
    seconds: float
    bytes_read: int
    seeks: int = 0
    """How many seeks the readers made between them, so the cost of one can be read off."""
    low: float | None = None
    high: float | None = None
    """The slowest and quickest of the level's runs, in MB/s; None on an older reading."""
    busy: bool = False
    rate: float | None = None
    """The middle of the level's readings in MB/s, where it was read in turns; None on an older one."""

    @property
    def megabytes_per_second(self) -> float:
        if self.rate is not None:
            return self.rate
        if self.seconds <= 0:
            return 0.0
        return self.bytes_read / self.seconds / 1_000_000

    @property
    def files_per_second(self) -> float:
        """Files a second where each was read whole (a seek each)."""
        return self.seeks / self.seconds if self.seconds > 0 else 0.0

    @property
    def seconds_per_seek(self) -> float:
        """What one reader paid per seek: the readers ran side by side, each with a share."""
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


def storage_name(storage: str) -> str:
    """A storage named once and shortly: a share by its path, a drive by its letter."""
    bare = storage.rstrip("\\/")
    if len(bare) == 2 and bare[1] == ":":
        return f"drive {bare}"
    return bare or "the system disk"


@dataclass(frozen=True)
class StorageCurve:
    """How one storage behaved as more files were read from it together."""

    storage: str
    """The storage as the operating system names it: `\\\\server\\share\\` or `C:\\`."""
    label: str
    """The library folders on it, listed where a person asks which they are."""
    remote: bool
    levels: tuple[StorageLevel, ...] = ()
    failed: str | None = None
    """Why nothing was measured here, so a storage that could not be measured is not a slow one."""
    unmeasured: str | None = None
    """What the ladder did not try and why, where it stopped short of the widest level."""
    small: StorageLevel | None = None
    """Small files read whole at the answer's width, as a scan reads pictures; None where none."""
    listed_per_second: float | None = None
    """Entries the sample's walk listed a second, as a scan's walk lists them."""
    archived_share: float | None = None
    """About what share of the photos here are inside archives, and so of `small`'s photos; None
    where the walk found no archive."""
    archives_at: tuple[int, float, int, float] | None = None
    """Photos inside archives a second at the chosen readers and at half as many: (readers,
    photos a second, half, photos a second); None where too few were found or no time was left."""
    chosen: int | None = None
    """The readers the measuring chose, or kept where it couldn't tell; None where neither."""
    why: str | None = None
    """The measuring's answer (`choosing`), None on a curve measured the earlier way."""
    sure: bool = True
    rounds: int = 0

    @property
    def name(self) -> str:
        return storage_name(self.storage)

    def archives_said(self) -> list[str]:
        """What was measured of the photos inside archives here, and whether the chosen readers
        serve them too."""
        if self.archived_share is None:
            return []
        said = [
            f"On {self.name}, about {self.archived_share:.0%} of the photos are inside archives. "
            "Photos opened a second counts them in that share, each pulled out of its archive "
            "as it's read."
        ]
        if self.archives_at is not None:
            wide, at_wide, half, at_half = self.archives_at
            holds = at_wide >= at_half * NEAR_BEST
            said.append(
                f"Photos inside archives opened {at_wide:.1f} a second with {wide} reading at the "
                f"same time and {at_half:.1f} with {half}, so "
                + (
                    f"{wide} serves them too."
                    if holds
                    else f"they would do better with fewer; {wide} was kept for the files around them."
                )
            )
        return said

    @property
    def eligible(self) -> tuple[StorageLevel, ...]:
        """The levels that may be the answer: the first, and each whose seeks stayed quick."""
        return tuple(one for at, one in enumerate(self.levels) if at == 0 or one.quick_enough)

    @property
    def best(self) -> StorageLevel | None:
        if self.why is not None:
            return next((one for one in self.levels if one.at_once == self.chosen), None)
        return near_best(self.eligible, key=_mbps)

    @property
    def ceiling(self) -> float | None:
        """The most MB/s any level gave: what the storage can give, against what Sift achieves."""
        return max((_mbps(one) for one in self.levels), default=None)

    @property
    def too_slow(self) -> StorageLevel | None:
        """The first level wider than the answer whose seeks passed the bound, if one did."""
        best = self.best
        return next(
            (
                one
                for one in self.levels
                if best and one.at_once > best.at_once and not one.quick_enough
            ),
            None,
        )

    @property
    def collapsed(self) -> bool:
        """Whether the level after the answer delivered less, rather than merely not enough more."""
        best = self.best
        if best is None:
            return False
        after = [one for one in self.levels if one.at_once > best.at_once]
        return bool(after) and after[0].megabytes_per_second < best.megabytes_per_second

    @property
    def worse_wider(self) -> bool:
        """Whether reading wider than the answer was measured worse: a wider level read less past
        the spread of both, or its seeks passed the bound. What caps a local drive's readers."""
        best = self.best
        if best is None:
            return False
        if self.too_slow is not None:
            return True
        floor = best.low if best.low is not None else best.megabytes_per_second
        return any(
            (one.high if one.high is not None else one.megabytes_per_second) < floor
            for one in self.levels
            if one.at_once > best.at_once
        )


@dataclass(frozen=True)
class Measurement:
    """Everything the test found out. Passed to `recommend`, which decides what it means."""

    cores: int
    levels: tuple[Level, ...] = ()
    failed: str | None = None
    """Why nothing was measured, so a test that could not run does not read as a slow machine."""
    storages: tuple[StorageCurve, ...] = ()
    """Every storage the library sits on, local disks too, each read for how many it serves."""
    decode: Decode | None = None
    """How fast this machine decodes and seeks, or None where the decoder could not be run."""
    chosen: int | None = None
    """The encodes the measuring chose, or kept where it couldn't tell; None where neither."""
    why: str | None = None
    """The measuring's answer (`choosing`), None on a measurement taken the earlier way."""
    sure: bool = True
    rounds: int = 0

    @property
    def best(self) -> Level | None:
        """The chosen level; measured the earlier way, the smallest responsive level within
        `NEAR_BEST` of the most work done."""
        if self.why is not None:
            return next((one for one in self.levels if one.at_once == self.chosen), None)
        usable = [level for level in self.levels if level.responsive and level.finished]
        return near_best(usable, key=lambda level: level.throughput)

    @property
    def at_ceiling(self) -> bool:
        """Whether the level chosen is the widest one tried, so nothing above it was measured."""
        best = self.best
        return best is not None and bool(self.levels) and best.at_once == self.levels[-1].at_once

    def not_measured(self) -> list[str]:
        """What each curve did not try and why, in sentences for under the result."""
        said = []
        last = self.levels[-1] if self.levels else None
        if last is not None and not last.responsive:
            said.append(
                f"Encoding more than {last.at_once} at the same time wasn't tried, because at "
                f"{last.at_once} Sift stopped keeping up."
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
