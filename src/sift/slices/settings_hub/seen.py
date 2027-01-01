# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from collections.abc import Callable

TIPS = (
    "tour.first_run",
    "tour.guest",
    "tour.first_swap",
    "tour.theater",
    "notice.updated",
    "notice.signing_off",
    "notice.models_changed",
    "notice.cookies_waiting",
    "notice.new_version",
    "notice.swap_no_tunnel",
)

_OCCASION = re.compile(r"[A-Za-z0-9._-]{1,64}")


def _occasion(value: str) -> bool:
    return _OCCASION.fullmatch(value) is not None


SEEN_KEYS: dict[str, Callable[[str], bool]] = {f"seen.{tip}": _occasion for tip in TIPS}
