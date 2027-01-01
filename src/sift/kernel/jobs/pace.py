# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from statistics import median

from sift.kernel.budget import MODEL, STORAGE, WRITER, Pace, Placed
from sift.kernel.jobs.rollup import KindSoFar, SoFar
from sift.kernel.log import get_logger

log = get_logger(__name__)

WINDOW_MINUTES = 5

MEASURED_MINUTES = 3

MARGIN = 1.25

PLACES_A_READ = 2

MOST_WAITING = 0.9

COST_SPREAD = 4.0


class Paces:
    def __init__(self) -> None:
        self._open: SoFar | None = None
        self._minutes: deque[SoFar] = deque(maxlen=WINDOW_MINUTES)
        self._in_use: dict[str, Pace] = {}

    def heard(self, so_far: SoFar, workers: int) -> dict[str, Pace]:
        if self._open is not None and so_far.began != self._open.began:
            self._minutes.append(self._open)
        self._open = so_far
        now = so_far.began + so_far.seconds
        while self._minutes and now - _over_at(self._minutes[0]) > WINDOW_MINUTES * 60:
            self._minutes.popleft()

        measured = _measured(self._minutes)
        for kind in {*measured, *self._in_use}:
            figure = _followed(self._in_use.get(kind), measured.get(kind), workers)
            if figure is None:
                del self._in_use[kind]
            else:
                self._in_use[kind] = figure
        return dict(self._in_use)


def _over_at(minute: SoFar) -> float:
    return minute.began + minute.seconds


def _measured(minutes: Sequence[SoFar]) -> dict[str, Pace]:
    seconds = sum(minute.seconds for minute in minutes)
    walls = sum(figures.wall_ms for minute in minutes for figures in minute.kinds.values())
    if seconds <= 0 or walls <= 0:
        return {}
    everything = walls / 1000 / seconds
    seen: dict[str, list[tuple[float, KindSoFar]]] = {}
    for minute in minutes:
        for kind, figures in minute.kinds.items():
            seen.setdefault(kind, []).append((minute.seconds, figures))
    found = {
        kind: _figured(ran, everything)
        for kind, ran in seen.items()
        if len(ran) >= MEASURED_MINUTES
    }
    costs = [one.cost for one in found.values() if one.cost > 0]
    middle = median(costs) if costs else 1.0
    return {
        kind: Pace(
            min(COST_SPREAD, max(1 / COST_SPREAD, one.cost / middle)) if one.cost > 0 else 1.0,
            one.each,
            one.on,
        )
        for kind, one in found.items()
    }


def _figured(ran: Sequence[tuple[float, KindSoFar]], everything: float) -> Pace:
    wall = max(1, sum(figures.wall_ms for _, figures in ran))
    running = min(
        wall / 1000 / max(1.0, sum(seconds for seconds, _ in ran)),
        max(figures.peak_running for _, figures in ran),
    )
    waits = {
        STORAGE: sum(figures.storage_wait_ms for _, figures in ran),
        MODEL: sum(figures.step_wait_ms + figures.model_wait_ms for _, figures in ran),
        WRITER: sum(figures.writer_wait_ms for _, figures in ran)
        * min(1.0, running / max(everything, 0.001)),
    }
    grows = min(MOST_WAITING, sum(waits.values()) / wall)
    finished = sum(figures.finished for _, figures in ran)
    return Pace(
        cost=wall * (1 - grows) / finished if finished else 0.0,
        each=grows / (1 - grows) / max(1.0, running),
        on=max(waits, key=lambda on: waits[on]),
    )


def _followed(used: Pace | None, measured: Pace | None, workers: int) -> Pace | None:
    every = workers + 1
    step = (1 + PLACES_A_READ / every) ** 0.25
    before = used or Pace(1.0, 0.0, WRITER)
    if measured is None:
        if before.each <= 0 and before.cost == 1:
            return None
        return Pace(
            _stepped(before.cost, 1.0, step),
            (_stepped(1 + before.each * every, 1.0, step) - 1) / every,
            before.on,
        )
    load, target = 1 + before.each * every, 1 + measured.each * every
    return Pace(
        before.cost
        if _near(before.cost, measured.cost)
        else _stepped(before.cost, measured.cost, step),
        before.each if _near(load, target) else (_stepped(load, target, step) - 1) / every,
        measured.on,
    )


def _near(used: float, measured: float) -> bool:
    return 1 / MARGIN <= measured / used <= MARGIN


def _stepped(used: float, target: float, step: float) -> float:
    return min(used * step, max(used / step, target))


_in_force: dict[str, Placed] = {}


def in_force() -> dict[str, Placed]:
    return dict(_in_force)


def put_in_force(placed: Mapping[str, Placed], *, workers: int) -> None:
    changed = {
        kind: {"places": one.places, "was": was.places if was else None, "reason": one.reason}
        for kind, one in sorted(placed.items())
        if one.taken and ((was := _in_force.get(kind)) is None or was.places != one.places)
    }
    _in_force.clear()
    _in_force.update(placed)
    if changed:
        log.info("jobs.division", workers=workers, changed=changed)
