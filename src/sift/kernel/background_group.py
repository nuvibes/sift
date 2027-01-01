# SPDX-License-Identifier: AGPL-3.0-or-later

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

SMOOTH_SECONDS = 15.0

STEADY = 100

QUIET = 0.005


class BackgroundGroup:
    def __init__(self) -> None:
        self._lock = Lock()
        self._job: int | None = None
        self._refusal_said = False
        self._rate: int | None = None
        self._among = 1
        self._answering = 0

    @property
    def holding(self) -> bool:
        return self._rate is not None

    @property
    def rate(self) -> int | None:
        return self._rate

    @property
    def among(self) -> int:
        return self._among if self.holding else 1

    def take(self, handle: int) -> bool:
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
            from sift.kernel.log import get_logger

            get_logger(__name__).warning("background.group_refused")
        return taken

    def hold(self, rate: int | None, *, among: int) -> bool:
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


GROUP = BackgroundGroup()


class OwnUse:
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
        self._given = min(self._limit, by_the_clock)
        return self._given
