# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tips each user has seen: a Guide's tour or a Notice, kept so it is shown once."""

from __future__ import annotations

import re
from collections.abc import Callable

#: Every tip shown once per user, by the id the client knows it by.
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
    """What it was seen for: `seen`, or the version or change, so a new one is shown again."""
    return _OCCASION.fullmatch(value) is not None


#: One interface key per tip, so two windows marking two tips never write over each other.
SEEN_KEYS: dict[str, Callable[[str], bool]] = {f"seen.{tip}": _occasion for tip in TIPS}
