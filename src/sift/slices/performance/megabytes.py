# SPDX-License-Identifier: AGPL-3.0-or-later
"""How far a download is, in megabytes, the total said as the screen that offered it says it."""

from __future__ import annotations

_MB = 1_000_000


def megabytes_of(got: int, total: int) -> str:
    """ "300 MB of 1200 MB": what is here cut down, so it never reads whole early; the total to the
    nearest megabyte, as the offer rounds it."""
    return f"{got // _MB} MB of {(total + _MB // 2) // _MB} MB"
