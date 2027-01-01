# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable

from sift.kernel.ids import new_id

BOOT_ID = new_id()

RESTART_EXIT_CODE = 86

_stop: Callable[[], None] | None = None
_asked = False


def stops_with(stop: Callable[[], None]) -> None:
    global _stop
    _stop = stop


def can_restart() -> bool:
    return _stop is not None


def ask_to_restart() -> bool:
    global _asked
    if _stop is None:
        return False
    _asked = True
    _stop()
    return True


def was_asked_to_restart() -> bool:
    return _asked


def forget() -> None:
    global _stop, _asked
    _stop = None
    _asked = False
