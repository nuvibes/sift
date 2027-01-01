# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

_MB = 1_000_000


def megabytes_of(got: int, total: int) -> str:
    return f"{got // _MB} MB of {(total + _MB // 2) // _MB} MB"
