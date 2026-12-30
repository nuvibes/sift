# SPDX-License-Identifier: AGPL-3.0-or-later
"""Dividing the machine between the long passes, and stepping back while somebody is at it.

The places go one at a time, each to the kind whose next worker is worth the most:

    worth(n) = share * cost / n * useful(n)   n: its places, the next one with them
    useful(n) = 1 / (1 + each * n)            the part of a worker's time not spent waiting
    cost: a worker's time in one finished job of it, over the middle kind's
    each: what one more of its jobs adds to a job's time, over the time it takes without

A file is finished once every kind has done its part, so `cost` evens the jobs finished by kinds of
equal share: slow kinds have more workers, and none is far ahead of the rest. Both are measured
(`jobs.pace`); unmeasured they are 1 and 0, which leaves the shares.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping
from dataclasses import dataclass

#: A quarter leaves a person three quarters of the machine; the stored setting's default.
STEP_BACK_SHARE = 25

WHOLE_DEVICE = 100

#: Why a kind has the places it has (`Placed.reason`): switched off; at its ceiling; every worker
#: there is; room for every row it has; behind better work; its next worker mostly waiting; the
#: measured pace; its share, while nothing is measured.
OFF, CEILING, WORKERS, ROWS, PRIORITY = "off", "ceiling", "workers", "rows", "priority"
STORAGE, MODEL, WRITER = "storage", "model", "writer"
PACE, SHARE = "pace", "share"

#: A next worker that would wait this much of its time is what holds a kind where it is.
MOSTLY_WAITING = 0.25


@dataclass(frozen=True, slots=True)
class Pace:
    """What was measured of a kind: `cost` and `each` as in the formula above, and `on` what most
    of its waiting is for (`STORAGE`, `MODEL`, `WRITER`)."""

    cost: float
    each: float
    on: str


@dataclass(frozen=True, slots=True)
class Placed:
    """One kind in the division in force.

    `places`: how many of it may run at the same time. `taken`: how many of the workers its rows
    have, which never add up past the pool, while `places` may, since a kind with few rows or none
    keeps room it is not using. `ceiling`: the most it may ever have, or None. `reason`: one of
    the words above."""

    places: int
    taken: int
    ceiling: int | None
    reason: str


def stepped_workers(full: int, percent: int) -> int:
    """Workers out of `full` at `percent`, rounded up so a small pool keeps one."""
    if full <= 1:
        return max(1, full)
    share = min(WHOLE_DEVICE, max(1, percent))
    return max(1, min(full, math.ceil(full * share / WHOLE_DEVICE)))


def turns(percent: int) -> int | None:
    """How many background pieces may compute in this process at once: one while work keeps to a
    share of the device, and no limit on the whole of it (None)."""
    return 1 if percent < WHOLE_DEVICE else None


def tool_threads(cores: int, *, running: int, percent: int) -> int:
    """Threads one background tool may use when `running` tools share `percent` of `cores`."""
    share = min(WHOLE_DEVICE, max(1, percent))
    usable = max(1, cores * share // WHOLE_DEVICE)
    return max(1, usable // max(1, running))


def processor_rate(threads: int, cores: int) -> int:
    """`threads` of `cores` as the system's processor rate, for tools that ignore thread flags."""
    return max(1, min(10_000, threads * 10_000 // max(1, cores)))


def together_rate(cores: int, *, percent: int, own: float) -> int | None:
    """The system's processor rate for every background child together: `percent` of the device
    less the `own` cores Sift's process uses, and never under one core. None on the whole of it."""
    if percent >= WHOLE_DEVICE:
        return None
    left = max(1.0, cores * max(1, percent) / WHOLE_DEVICE - own)
    return min(10_000, round(left * 10_000 / max(1, cores)))


def divide(
    *,
    workers: int,
    entitlements: Mapping[str, int],
    busy: Mapping[str, int],
    background: Mapping[str, int] | None = None,
    fixed: Collection[str] = frozenset(),
    waited_on: Collection[str] = frozenset(),
    ceilings: Mapping[str, int] | None = None,
    paces: Mapping[str, Pace] | None = None,
) -> dict[str, Placed]:
    """How many of each kind may run together; a share is a cap, never a reservation.

    `busy` and `background` are the rows a worker could take now, and those running, by kind. The
    background's divide what the others' rows leave, and one place always. A kind with rows in both
    keeps the cap its better rows give it, since the claim takes those first. A `waited_on` kind is
    counted so the passes make room, and the caller never caps it. `paces` is what was measured;
    with none this is the shares alone.
    """
    if workers <= 0:
        return dict.fromkeys(entitlements, Placed(0, 0, None, OFF))

    behind = {kind: count for kind, count in (background or {}).items() if count > 0}
    alone_behind = {kind for kind in behind if busy.get(kind, 0) <= 0 and entitlements.get(kind)}
    machine = _Machine(workers, entitlements, fixed, waited_on, ceilings or {}, paces or {})
    # The claim is strict by priority, so a cap alone would never be reached behind better rows
    # that fill the pool: once the division is measured, one worker is left for the background.
    kept = 1 if paces and alone_behind and workers > 1 else 0
    first, taken = machine.class_caps(workers - kept, busy)
    room = workers - sum(taken.values())
    after, taken_behind = machine.class_caps(room, behind)

    placed: dict[str, Placed] = {}
    for kind, entitled in entitlements.items():
        if entitled <= 0:
            # Zero means stop, never "a little bit".
            placed[kind] = Placed(0, 0, None, OFF)
            continue
        is_behind = kind in alone_behind
        rows = behind[kind] if is_behind else busy.get(kind, 0)
        has = taken.get(kind, 0) + taken_behind.get(kind, 0)
        places = has if kind in waited_on else (after if is_behind else first)[kind]
        placed[kind] = Placed(
            places=places,
            taken=min(has, places),
            ceiling=machine.ceiling(kind),
            reason=machine.reason(kind, places, rows, outranked=is_behind and room < workers),
        )
    return placed


@dataclass(frozen=True, slots=True)
class _Machine:
    workers: int
    entitlements: Mapping[str, int]
    fixed: Collection[str]
    waited_on: Collection[str]
    ceilings: Mapping[str, int]
    paces: Mapping[str, Pace]

    def ceiling(self, kind: str) -> int | None:
        # A typed limit is never raised or cut: the label says the number.
        most = self.entitlements[kind] if kind in self.fixed else self.ceilings.get(kind)
        return None if most is None else min(most, self.workers)

    def _most(self, kind: str, count: int) -> int:
        ceiling = self.ceiling(kind)
        return count if ceiling is None else min(count, ceiling)

    def _worth(self, kind: str, share: int, places: int) -> float:
        """What the last of `places` workers is worth to a kind."""
        pace = self.paces.get(kind)
        if pace is None:
            return share / places
        # Somebody looks at what a waited-on kind makes before the file is finished: it is never
        # held back to the others' pace.
        cost = max(1.0, pace.cost) if kind in self.waited_on else pace.cost
        return share * cost / places * _useful(pace.each, places)

    def reason(self, kind: str, places: int, rows: int, *, outranked: bool) -> str:
        ceiling = self.ceiling(kind)
        if ceiling is not None and places >= ceiling:
            return CEILING
        if places >= self.workers:
            return WORKERS
        if rows <= places:
            return ROWS
        if outranked:
            return PRIORITY
        pace = self.paces.get(kind)
        if pace is not None and 1 - _useful(pace.each, places + 1) >= MOSTLY_WAITING:
            return pace.on
        return PACE if self.paces else SHARE

    def class_caps(
        self, room: int, rows: Mapping[str, int]
    ) -> tuple[dict[str, int], dict[str, int]]:
        """The caps of the kinds that share `room`, and how many of its places their rows take."""
        # A waited-on kind's next rows come from the passes it holds back, so it asks for its whole
        # share while any wait.
        wants = {
            kind: self._most(
                kind, max(count, self.entitlements[kind]) if kind in self.waited_on else count
            )
            for kind, count in rows.items()
            if count > 0 and self.entitlements.get(kind, 0) > 0
        }
        # A fixed kind takes no more than it has rows for: it is not a reservation.
        taken: dict[str, int] = {}
        left = room
        for kind in wants:
            if kind in self.fixed:
                taken[kind] = min(wants[kind], left)
                left -= taken[kind]
        shares = {
            kind: entitled
            for kind, entitled in self.entitlements.items()
            if entitled > 0 and kind not in self.fixed
        }
        # Each kind's cap is its part were it to have all the rows it could run: more may be queued
        # before the next division, and a cap holds nothing back from the others. Never under one,
        # or a class with no room left could not start at all.
        caps = {
            kind: max(
                1,
                self._handed_out(left, shares, {**wants, kind: self._most(kind, left)}, wants)[
                    kind
                ],
            )
            for kind in shares
        }
        for kind in self.fixed:
            if self.entitlements.get(kind, 0) > 0:
                caps[kind] = min(self.entitlements[kind], self.workers)
        taken.update(self._handed_out(left, shares, wants, wants))
        return caps, taken

    def _handed_out(
        self,
        room: int,
        shares: Mapping[str, int],
        wants: Mapping[str, int],
        rows: Mapping[str, int],
    ) -> dict[str, int]:
        """`room` handed out a place at a time, each to the kind whose next worker is worth the
        most and that wants one more, the longer queue first on a tie. No place is lost to
        rounding, and measured, no kind has a second place before every kind has its first."""
        given = dict.fromkeys(shares, 0)
        worth = {kind: self._worth(kind, share, 1) for kind, share in shares.items()}
        for _ in range(room):
            short = [kind for kind in shares if given[kind] < wants.get(kind, 0)]
            if not short:
                break
            chosen = max(
                short,
                key=lambda kind: (
                    bool(self.paces) and not given[kind],
                    worth[kind],
                    rows.get(kind, 0),
                ),
            )
            given[chosen] += 1
            worth[chosen] = self._worth(chosen, shares[chosen], given[chosen] + 1)
        return given


def _useful(each: float, places: int) -> float:
    """The part of a worker's time not spent waiting with `places` of its kind running."""
    return 1 / (1 + each * places)
