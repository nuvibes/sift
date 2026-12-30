# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the last minutes measured of each kind of work, for `kernel.budget` to divide the workers by.

Of the time a kind's jobs took, a part grows with how many of them run: the wait for a storage's
lane, for a model and its preparation processes, and its own part of the wait for the writer, which
every kind shares. A wait for the screens is not in it: it is the same however many run (`foreground`).

    grows = (storage + model + writer * its running / all running) / the jobs' whole time
    each  = grows / (1 - grows) / its running
    cost  = the jobs' whole time * (1 - grows) / its finished jobs, over the middle kind's
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from statistics import median

from sift.kernel.budget import MODEL, STORAGE, WRITER, Pace, Placed
from sift.kernel.jobs.rollup import KindSoFar, SoFar
from sift.kernel.log import get_logger

log = get_logger(__name__)

#: Whole minutes read together: long enough that one busy minute is a fifth of the answer, short
#: enough that a change in the work is followed within them.
WINDOW_MINUTES = 5

#: Minutes a kind must have ended jobs in before it is measured: with three, one odd minute is
#: outweighed by the other two.
MEASURED_MINUTES = 3

#: How far a kind's next worker's worth must move before the division follows it: figures within a
#: quarter of the one in use are noise.
MARGIN = 1.25

#: The most places a kind gains or loses in one re-read because its figures moved: a wrong figure
#: is corrected before it costs much. Rows, ceilings and the worker count are followed immediately.
PLACES_A_READ = 2

#: The most of a job's time read as waiting, so a kind that only waited still has a finite worth.
MOST_WAITING = 0.9

#: How far a kind's cost counts from the middle one, either way: a kind of very long jobs, as the
#: walk of a whole folder, takes no more than this of the pool from kinds of short ones.
COST_SPREAD = 4.0


class Paces:
    """The last minutes' figures, and those in use, which move toward them a step a re-read."""

    def __init__(self) -> None:
        self._open: SoFar | None = None
        self._minutes: deque[SoFar] = deque(maxlen=WINDOW_MINUTES)
        self._in_use: dict[str, Pace] = {}

    def heard(self, so_far: SoFar, workers: int) -> dict[str, Pace]:
        """The minute as it stands at this re-read; the figures to divide by, empty while nothing
        is measured. A minute counts once it is over, as it last stood."""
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
        # A kind that finished nothing has no cost to read: the middle one's.
        kind: Pace(
            min(COST_SPREAD, max(1 / COST_SPREAD, one.cost / middle)) if one.cost > 0 else 1.0,
            one.each,
            one.on,
        )
        for kind, one in found.items()
    }


def _figured(ran: Sequence[tuple[float, KindSoFar]], everything: float) -> Pace:
    """One kind's figures from the minutes it ran in, its cost in milliseconds, or 0 with nothing
    finished; `everything` is the jobs of every kind running on average."""
    wall = max(1, sum(figures.wall_ms for _, figures in ran))
    # A job's time is filed in the minute it ends, so a long one can read as many: never more than
    # were seen running. Under one, nothing it waited for was its own kind's.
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
    """The figures in use moved a step toward the measured ones, each left where it is within
    `MARGIN`. A kind no longer measured goes back to its share by the same steps, then is forgotten.

    The step keeps to `PLACES_A_READ`. With both figures moved by at most `step`, every worth moves
    by at most `step` squared either way, and so does the worth of the last place handed out; as a
    kind's worth falls at least as 1/n, its places move by at most `step` to the fourth."""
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
    """The division the pool runs by now, by job type; empty before the first. See `Placed`."""
    return dict(_in_force)


def put_in_force(placed: Mapping[str, Placed], *, workers: int) -> None:
    """Keep the division for `in_force`, and say the kinds with rows whose places changed."""
    changed = {
        kind: {"places": one.places, "was": was.places if was else None, "reason": one.reason}
        for kind, one in sorted(placed.items())
        if one.taken and ((was := _in_force.get(kind)) is None or was.places != one.places)
    }
    _in_force.clear()
    _in_force.update(placed)
    if changed:
        log.info("jobs.division", workers=workers, changed=changed)
