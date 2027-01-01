# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

MAX_PAGE_SIZE = 200


def resume_at(found: int | None, near: int | None) -> int:
    if found is not None:
        return found
    if near is not None:
        return max(0, near)
    return 0
