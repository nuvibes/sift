# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every background child held to one share of the processor, together, while Sift steps back.

On Windows a job object goes around the children's own jobs. Its limit is the share less what
Sift's own process uses, so the screens and the children come out of one budget.
"""

from __future__ import annotations

import contextlib
import math
import time
from collections.abc import Callable, Iterator
from threading import Lock
from typing import Any

from sift.kernel.subprocess_jobs import (
    _EXTENDED_LIMIT_INFORMATION,
    _job_api,
    _kill_on_close_limits,
    _set_rate,
)

#: Sift's own use is averaged over about this long, so one busy moment moves the limit little.
SMOOTH_SECONDS = 15.0

#: A limit within this of the one in force is left: hundredths of a percent of the machine.
STEADY = 100

#: A child that used less than this part of the time it was given is stuck, not slowed.
QUIET = 0.005


class BackgroundGroup:
    """The job around the background children's jobs, made with the first of them."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._job: int | None = None
        self._refusal_said = False
        self._rate: int | None = None
        self._among = 1
        #: Asks a person waits on in the children now: no limit holds while there are any.
        self._answering = 0

    @property
    def holding(self) -> bool:
        """Whether the background is held to a limit now."""
        return self._rate is not None

    @property
    def rate(self) -> int | None:
        """The limit in force, in hundredths of a percent of the machine, or None."""
        return self._rate

    @property
    def among(self) -> int:
        """How many workers' children share the limit in force; one while there is none. A child
        may take this many times its limit by the clock (`Patience`)."""
        return self._among if self.holding else 1

    def take(self, handle: int) -> bool:
        """Put a child in, before the job of its own. False where Windows refuses: its caller then
        holds it alone."""
        api = _job_api()
        if api is None:
            return False
        with self._lock:
            if self._job is None:
                self._job = _made(api)
                if self._job is not None:
                    self._apply(api)
            taken = self._job is not None and bool(api.AssignProcessToJobObject(self._job, handle))
            said, self._refusal_said = self._refusal_said, self._refusal_said or not taken
        if not taken and not said:
            # Here, not at the top: a bare interpreter with no logging installed loads this.
            from sift.kernel.log import get_logger

            get_logger(__name__).warning("background.group_refused")
        return taken

    def hold(self, rate: int | None, *, among: int) -> bool:
        """Hold everything inside, the children of `among` workers, to `rate`, running ones too,
        or lift the limit (None). True when it moved."""
        with self._lock:
            self._among = max(1, among)
            now = self._rate
            if rate == now or (rate is not None and now is not None and abs(rate - now) < STEADY):
                return False
            self._rate = rate
            self._apply(_job_api())
        return True

    @contextlib.contextmanager
    def let_through(self, person: bool) -> Iterator[None]:
        """Around an ask of a child: with `person`, somebody waits on it, and no limit holds."""
        if not person:
            yield
            return
        self._answered(1)
        try:
            yield
        finally:
            self._answered(-1)

    def _answered(self, more: int) -> None:
        with self._lock:
            before, self._answering = self._answering, self._answering + more
            if self._rate is not None and (before == 0 or self._answering == 0):
                self._apply(_job_api())

    def _apply(self, api: Any) -> None:
        if api is not None and self._job is not None:
            _set_rate(api, self._job, None if self._answering else self._rate)


def _made(api: Any) -> int | None:
    import ctypes

    job = api.CreateJobObjectW(None, None)
    if not job:
        return None
    limits = _kill_on_close_limits()
    if api.SetInformationJobObject(
        job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
    ):
        return int(job)
    api.CloseHandle(job)
    return None


#: The one group.
GROUP = BackgroundGroup()


class OwnUse:
    """How many cores Sift's own process uses, averaged over `SMOOTH_SECONDS`."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        used: Callable[[], float] = time.process_time,
    ) -> None:
        self._clock = clock
        self._used = used
        self._last = (clock(), used())
        self.cores = 0.0

    def read(self) -> float:
        now, used = self._clock(), self._used()
        (then, before), self._last = self._last, (now, used)
        past = now - then
        if past > 0:
            weight = 1 - math.exp(-past / SMOOTH_SECONDS)
            self.cores += ((used - before) / past - self.cores) * weight
        return self.cores


class Patience:
    """A child's time limit. While the group is held it counts the child's processor time, as a
    child given a part of a core takes many times as long; one that used next to none is stuck.

    The clock ends it too: the group has a core at least, so a child has one worker's part of a
    core, and past its limit times the workers it is no longer the share that slows it."""

    def __init__(
        self,
        seconds: float,
        used: Callable[[], float | None],
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = seconds
        self._used = used
        self._clock = clock
        self._started = clock()
        self._held = GROUP.holding
        self._among = GROUP.among
        self._begun = self._seen = used() or 0.0
        self._given = seconds

    def longer(self) -> float | None:
        """The time given has passed: how many seconds more to give, or None for no more."""
        self._held = self._held or GROUP.holding
        self._among = max(self._among, GROUP.among)
        now = self._used()
        if not self._held or now is None or now - self._seen < QUIET * self._given:
            return None
        self._seen = now
        left = self._limit - (now - self._begun)
        by_the_clock = self._started + self._limit * self._among - self._clock()
        if left <= 0 or by_the_clock <= 0:
            return None
        # The whole limit each time: on a full machine a working child can go a second with nothing.
        self._given = min(self._limit, by_the_clock)
        return self._given
