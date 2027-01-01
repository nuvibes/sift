# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable


def waits_on_storage[**P, T](work: Callable[P, T]) -> Callable[P, T]:
    return work
