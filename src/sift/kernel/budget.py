# SPDX-License-Identifier: AGPL-3.0-or-later
"""Dividing the machine between the long passes, and stepping back while somebody is at it."""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping

#: A quarter leaves a person three quarters of the machine; the stored setting's default.
STEP_BACK_SHARE = 25

WHOLE_DEVICE = 100


def stepped_workers(full: int, percent: int) -> int:
    """Workers out of `full` at `percent`, rounded up so a small pool keeps one."""
    if full <= 1:
        return max(1, full)
    share = min(WHOLE_DEVICE, max(1, percent))
    return max(1, min(full, math.ceil(full * share / WHOLE_DEVICE)))


def tool_threads(cores: int, *, running: int, percent: int) -> int:
    """Threads one background tool may use when `running` tools share `percent` of `cores`."""
    share = min(WHOLE_DEVICE, max(1, percent))
    usable = max(1, cores * share // WHOLE_DEVICE)
    return max(1, usable // max(1, running))


def processor_rate(threads: int, cores: int) -> int:
    """`threads` of `cores` as the system's processor rate, for tools that ignore thread flags."""
    return max(1, min(10_000, threads * 10_000 // max(1, cores)))


def divide(
    *,
    workers: int,
    entitlements: Mapping[str, int],
    busy: Mapping[str, int],
    background: Mapping[str, int] | None = None,
    fixed: Collection[str] = frozenset(),
    waited_on: Collection[str] = frozenset(),
) -> dict[str, int]:
    """How many of each kind may run together; a share is a cap, never a reservation.

    `busy` and `background` are the rows a worker could take now, and those running, by kind. The
    background's divide what the others' rows leave, and one place always. A kind with rows in both
    keeps the cap its better rows give it, since the claim takes those first.
    """
    if workers <= 0:
        return dict.fromkeys(entitlements, 0)

    behind = background or {}
    first, taken = _class_caps(workers, workers, entitlements, busy, fixed, waited_on)
    after, _ = _class_caps(workers - taken, workers, entitlements, behind, fixed, waited_on)
    allowances: dict[str, int] = {}
    for kind, entitled in entitlements.items():
        if kind in waited_on:
            # Counted so the passes make room; never capped.
            continue
        if entitled <= 0:
            # Zero means stop, never "a little bit".
            allowances[kind] = 0
        elif kind in fixed:
            # A typed limit is never raised or cut: the label says the number.
            allowances[kind] = min(entitled, workers)
        elif behind.get(kind, 0) > 0 and busy.get(kind, 0) <= 0:
            allowances[kind] = after[kind]
        else:
            allowances[kind] = first[kind]
    return allowances


def _class_caps(
    room: int,
    workers: int,
    entitlements: Mapping[str, int],
    rows: Mapping[str, int],
    fixed: Collection[str],
    waited_on: Collection[str],
) -> tuple[dict[str, int], int]:
    """The caps of the kinds that share `room`, and how many of its places their rows take."""
    # A waited-on kind's next rows come from the passes it holds back, so it asks for its whole
    # share while any wait.
    wants = {
        kind: max(count, entitlements[kind]) if kind in waited_on else count
        for kind, count in rows.items()
        if count > 0 and entitlements.get(kind, 0) > 0
    }
    # A fixed kind takes no more than it has rows for: it is not a reservation.
    typed = sum(min(wants[kind], entitlements[kind], workers) for kind in wants if kind in fixed)
    left = room - typed
    shares = {
        kind: entitled
        for kind, entitled in entitlements.items()
        if entitled > 0 and kind not in fixed
    }
    # Each kind's cap is its part were it to have all the rows it could run: more may be queued
    # before the next division, and a cap holds nothing back from the others. Never under one, or
    # a class with no room left could not start at all.
    caps = {
        kind: max(1, _handed_out(left, shares, {**wants, kind: left}, wants)[kind])
        for kind in shares
    }
    return caps, min(room, typed + sum(_handed_out(left, shares, wants, wants).values()))


def _handed_out(
    room: int, shares: Mapping[str, int], wants: Mapping[str, int], rows: Mapping[str, int]
) -> dict[str, int]:
    """`room` handed out a place at a time, each to the kind furthest below its share that wants
    one more, the longer queue first on a tie. No place is lost to rounding, and no kind that
    wants its share gets less than that share rounded down."""
    given = dict.fromkeys(shares, 0)
    for _ in range(room):
        short = [kind for kind in shares if given[kind] < wants.get(kind, 0)]
        if not short:
            break
        given[
            max(short, key=lambda kind: (shares[kind] / (given[kind] + 1), rows.get(kind, 0)))
        ] += 1
    return given
