# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import re
import sys
import time
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta, timezone
from datetime import time as clock_time
from functools import cache
from pathlib import Path
from typing import Any

SECONDS_A_DAY = 86_400

LOCAL_DAY_SQL = "unixepoch({column}, 'unixepoch', 'localtime') / 86400"

_FRESH_FOR = 60.0

_WINDOWS = sys.platform == "win32"

_EPOCH = date(1970, 1, 1)

# quirk: Windows reads no moment before 1970 as a local time
_FIRST_READ = datetime(1970, 1, 3)

_asked_at: float | None = None

_ZONE_NAME = re.compile(r"[A-Za-z_]+(?:/[A-Za-z0-9_+-]+)+|UTC")
_NOT_A_ZONE = frozenset({"Etc/Unknown"})


@cache
def _runtime() -> Any:
    import ctypes

    try:
        return ctypes.CDLL("ucrtbase")
    except OSError:
        return None


def refresh(*, windows: bool = _WINDOWS) -> None:
    global _asked_at
    _asked_at = time.monotonic()
    if windows:
        runtime = _runtime()
        if runtime is not None:
            runtime._tzset()
        return
    reset: Callable[[], None] | None = getattr(time, "tzset", None)
    if reset is not None:
        reset()


def _fresh() -> None:
    if _asked_at is None or time.monotonic() - _asked_at >= _FRESH_FOR:
        refresh()


def wall(at: float) -> datetime:
    _fresh()
    return datetime.fromtimestamp(at)


def moment_of(when: datetime) -> int:
    if when < _FIRST_READ:
        return moment_of(_FIRST_READ) - int((_FIRST_READ - when).total_seconds())
    _fresh()
    return int(when.timestamp())


def day_of(at: float) -> date:
    return wall(at).date()


def today(now: float | None = None) -> date:
    return day_of(time.time() if now is None else now)


def week_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def day_number(at: float) -> int:
    return (day_of(at) - _EPOCH).days


def day_from_number(number: int) -> date:
    return _EPOCH + timedelta(days=number)


def day_start(day: date) -> int:
    return moment_of(datetime.combine(day, clock_time()))


def day_bounds(day: date) -> tuple[int, int]:
    return day_start(day), day_start(day + timedelta(days=1))


def offset(at: float) -> int:
    _fresh()
    return int(time.localtime(at).tm_gmtoff)


def local(at: float) -> datetime:
    return datetime.fromtimestamp(at, timezone(timedelta(seconds=offset(at))))


def stamp(at: float, shape: str) -> str:
    return local(at).strftime(shape)


def zone_name(
    *,
    windows: bool = _WINDOWS,
    environ: Mapping[str, str] = os.environ,
    link: Path = Path("/etc/localtime"),
) -> str | None:
    _fresh()
    named = _windows_zone() if windows else _posix_zone(environ.get("TZ"), link)
    if named is None or named in _NOT_A_ZONE or not _ZONE_NAME.fullmatch(named):
        return None
    return named


@cache
def _icu_zone_call() -> Any:
    import ctypes

    try:
        library = ctypes.WinDLL("icu")  # type: ignore[attr-defined, unused-ignore]
    except (OSError, AttributeError):
        return None
    for name in ("ucal_getHostTimeZone", "ucal_getDefaultTimeZone"):
        call = getattr(library, name, None)
        if call is not None:
            call.restype = ctypes.c_int32
            call.argtypes = [ctypes.c_wchar_p, ctypes.c_int32, ctypes.POINTER(ctypes.c_int)]
            return call
    return None  # pragma: no cover


def _windows_zone() -> str | None:
    call = _icu_zone_call()
    if call is None:
        return None
    import ctypes

    written = ctypes.create_unicode_buffer(128)
    status = ctypes.c_int(0)
    length = call(written, len(written), ctypes.byref(status))
    if status.value > 0 or length <= 0:
        return None
    return str(written.value)


def _posix_zone(tz: str | None, link: Path) -> str | None:
    if tz:
        return tz.removeprefix(":")
    target = Path(os.path.realpath(link))
    if not target.exists():
        return "UTC"
    _before, found, after = target.as_posix().partition("zoneinfo/")
    return after if found else None
