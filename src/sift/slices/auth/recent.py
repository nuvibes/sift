# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

MAX_REMEMBERED = 1024


class Recent:
    def __init__(self, cap: int = MAX_REMEMBERED) -> None:
        self._kept: dict[str, str] = {}
        self._cap = cap

    def keep(self, key: str, value: str) -> None:
        self._kept.pop(key, None)
        self._kept[key] = value
        while len(self._kept) > self._cap:
            self._kept.pop(next(iter(self._kept)))

    def get(self, key: str) -> str | None:
        return self._kept.get(key)

    def __contains__(self, key: str) -> bool:
        return key in self._kept

    def clear(self) -> None:
        self._kept.clear()
