# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import math
from collections.abc import Collection, Mapping
from dataclasses import dataclass

STEP_BACK_SHARE = 25

WHOLE_DEVICE = 100

OFF, CEILING, WORKERS, ROWS, PRIORITY = "off", "ceiling", "workers", "rows", "priority"
STORAGE, MODEL, WRITER = "storage", "model", "writer"
PACE, SHARE = "pace", "share"

MOSTLY_WAITING = 0.25


@dataclass(frozen=True, slots=True)
class Pace:
    cost: float
    each: float
    on: str


@dataclass(frozen=True, slots=True)
class Placed:
    places: int
    taken: int
    ceiling: int | None
    reason: str


def stepped_workers(full: int, percent: int) -> int:
    if full <= 1:
        return max(1, full)
    share = min(WHOLE_DEVICE, max(1, percent))
    return max(1, min(full, math.ceil(full * share / WHOLE_DEVICE)))


def turns(percent: int) -> int | None:
    return 1 if percent < WHOLE_DEVICE else None


def tool_threads(cores: int, *, running: int, percent: int) -> int:
    share = min(WHOLE_DEVICE, max(1, percent))
    usable = max(1, cores * share // WHOLE_DEVICE)
    return max(1, usable // max(1, running))


def processor_rate(threads: int, cores: int) -> int:
    return max(1, min(10_000, threads * 10_000 // max(1, cores)))


def together_rate(cores: int, *, percent: int, own: float) -> int | None:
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
    if workers <= 0:
        return dict.fromkeys(entitlements, Placed(0, 0, None, OFF))

    behind = {kind: count for kind, count in (background or {}).items() if count > 0}
    alone_behind = {kind for kind in behind if busy.get(kind, 0) <= 0 and entitlements.get(kind)}
    machine = _Machine(workers, entitlements, fixed, waited_on, ceilings or {}, paces or {})
    kept = 1 if paces and alone_behind and workers > 1 else 0
    first, taken = machine.class_caps(workers - kept, busy)
    room = workers - sum(taken.values())
    after, taken_behind = machine.class_caps(room, behind)

    placed: dict[str, Placed] = {}
    for kind, entitled in entitlements.items():
        if entitled <= 0:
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
        most = self.entitlements[kind] if kind in self.fixed else self.ceilings.get(kind)
        return None if most is None else min(most, self.workers)

    def _most(self, kind: str, count: int) -> int:
        ceiling = self.ceiling(kind)
        return count if ceiling is None else min(count, ceiling)

    def _worth(self, kind: str, share: int, places: int) -> float:
        pace = self.paces.get(kind)
        if pace is None:
            return share / places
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
        wants = {
            kind: self._most(
                kind, max(count, self.entitlements[kind]) if kind in self.waited_on else count
            )
            for kind, count in rows.items()
            if count > 0 and self.entitlements.get(kind, 0) > 0
        }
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
    return 1 / (1 + each * places)
