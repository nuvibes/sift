# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from functools import cache
from typing import Any, Literal

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.budget import STEP_BACK_SHARE, WHOLE_DEVICE, stepped_workers
from sift.kernel.changes import About, announce_now
from sift.kernel.config import get_settings
from sift.kernel.log import get_logger

log = get_logger(__name__)

Cause = Literal["input", "using", "playing", "others"]

ATTENTION_SECONDS = 60.0

# quirk: Windows' tick counter is 32 bits of milliseconds and wraps after about 49.7 days
_TICK_WRAP = 1 << 32


def elapsed_seconds(now_ticks: int, last_input_ticks: int) -> float:
    return ((now_ticks - last_input_ticks) % _TICK_WRAP) / 1000.0


@cache
def _input_api() -> Any:
    if sys.platform != "win32":
        return None  # pragma: no cover
    import ctypes
    from ctypes import wintypes

    class LastInputInfo(ctypes.Structure):
        _fields_ = (("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD))

    try:
        user32 = ctypes.WinDLL("user32")  # type: ignore[attr-defined, unused-ignore]
        kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined, unused-ignore]
    except (OSError, AttributeError):
        return None
    user32.GetLastInputInfo.restype = wintypes.BOOL
    user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LastInputInfo)]
    kernel32.GetTickCount.restype = wintypes.DWORD
    kernel32.GetTickCount.argtypes = []
    return user32, kernel32, LastInputInfo


@cache
def _warn_stand_in(milliseconds: int) -> None:
    log.warning("attention.stand_in", since_input_ms=milliseconds)


def stand_in_seconds() -> float | None:
    milliseconds = get_settings().attention_fake_input_ms
    if milliseconds is None:
        return None
    _warn_stand_in(milliseconds)
    return milliseconds / 1000.0


@cache
def _warn_stand_in_file(path: str) -> None:
    log.warning("attention.stand_in_file", path=path)


def stand_in_file_seconds() -> float | None:
    path = get_settings().attention_fake_input_file
    if path is None:
        return None
    _warn_stand_in_file(str(path))
    try:
        milliseconds = int(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return max(0, milliseconds) / 1000.0


def seconds_since_input() -> float | None:
    stand_in = stand_in_seconds()
    if stand_in is not None:
        return stand_in
    if get_settings().attention_fake_input_file is not None:
        return stand_in_file_seconds()
    api = _input_api()
    if api is None:
        return None
    import ctypes

    user32, kernel32, last_input_info = api
    info = last_input_info()
    info.cbSize = ctypes.sizeof(info)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return None
    return elapsed_seconds(int(kernel32.GetTickCount()), int(info.dwTime))


class Moment:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._at: float | None = None

    def now(self) -> None:
        self._at = self._clock()

    def seconds_since(self) -> float | None:
        return None if self._at is None else self._clock() - self._at


class Played(Moment):
    pass


class Used(Moment):
    pass


PLAYED = Played()
USED = Used()


@cache
def _warn_used_stand_in(milliseconds: int) -> None:
    log.warning("attention.used_stand_in", since_used_ms=milliseconds)


def seconds_since_used() -> float | None:
    milliseconds = get_settings().attention_fake_used_ms
    if milliseconds is not None:
        _warn_used_stand_in(milliseconds)
        return milliseconds / 1000.0
    return USED.seconds_since()


class Attention:
    def __init__(
        self,
        since_input: Callable[[], float | None] = seconds_since_input,
        since_played: Callable[[], float | None] = lambda: None,
        since_used: Callable[[], float | None] = lambda: None,
    ) -> None:
        self._since_input = since_input
        self._since_played = since_played
        self._since_used = since_used
        self._cause: Cause | None = None
        self._event = "attention.full_count"
        self._full_by_hand = False
        self._share = STEP_BACK_SHARE
        self._listeners: list[Callable[[], None]] = []

    @property
    def holding(self) -> bool:
        return self._cause is not None and not self._full_by_hand

    @property
    def cause(self) -> Cause | None:
        return self._cause

    @property
    def share(self) -> int:
        return self._share

    @property
    def share_now(self) -> int:
        return self._share if self.holding else WHOLE_DEVICE

    @property
    def turbo_mode(self) -> bool:
        return self._cause is not None and self._full_by_hand

    @property
    def pressed(self) -> bool:
        return self._full_by_hand

    def listen(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)

        def unlisten() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unlisten

    def press(self, *, full: bool) -> None:
        if full == self._full_by_hand:
            return
        self._full_by_hand = full
        log.info(
            "attention.turbo_mode_pressed" if full else "attention.step_back_pressed",
            in_use=self._cause is not None,
        )
        announce_now(EVERY_ADMIN, About.JOBS)
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:
                log.exception("attention.listener_failed")

    def workers(
        self,
        full: int,
        *,
        step_back: bool,
        share: int = STEP_BACK_SHARE,
        others_busy: bool = False,
        measuring: bool = False,
    ) -> int:
        self._share = min(WHOLE_DEVICE, max(1, share))
        reading = step_back and not measuring
        since = self._since_input() if reading else None
        used = self._since_used() if reading else None
        played = self._since_played() if reading else None
        stepped = stepped_workers(full, self._share)
        cause: Cause | None = None
        if stepped < full and not measuring:
            if since is not None and since < ATTENTION_SECONDS:
                cause = "input"
            elif used is not None and used < ATTENTION_SECONDS:
                cause = "using"
            elif played is not None and played < ATTENTION_SECONDS:
                cause = "playing"
            elif others_busy:
                cause = "others"
        effective = stepped if cause is not None and not self._full_by_hand else full
        if cause is None:
            event = "attention.full_count"
        elif effective < full:
            event = "attention.stepping_back"
        else:
            event = "attention.turbo_mode"
        if cause != self._cause or event != self._event:
            log.info(event, workers=effective, full=full, share=self._share, cause=cause)
            self._cause, self._event = cause, event
            announce_now(EVERY_ADMIN, About.JOBS)
        return effective


ATTENTION = Attention(since_played=PLAYED.seconds_since, since_used=seconds_since_used)


def stepping_back() -> bool:
    return ATTENTION.holding


def turbo_mode() -> bool:
    return ATTENTION.turbo_mode


__all__ = [
    "ATTENTION",
    "ATTENTION_SECONDS",
    "PLAYED",
    "USED",
    "Attention",
    "Cause",
    "Moment",
    "Played",
    "Used",
    "elapsed_seconds",
    "seconds_since_input",
    "seconds_since_used",
    "stand_in_file_seconds",
    "stand_in_seconds",
    "stepping_back",
    "turbo_mode",
]
