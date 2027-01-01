# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

_TABLES = "SELECT name FROM sqlite_master WHERE type = 'table'"


_MS_PER_SECOND = 1000


def _seconds(value: object) -> int | None:
    return None if value is None else int(str(value)) // _MS_PER_SECOND


def _count_or_none(value: object) -> int | None:
    return None if value is None else int(str(value))


def _text_or_none(value: object) -> str | None:
    return None if value is None else str(value)
