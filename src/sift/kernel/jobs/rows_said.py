# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ledger's line for a row the screen shows that no `ledger.said` line carries."""

from __future__ import annotations

import time

from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger


class RowsSaid:
    """What each row last said, and when it was written down."""

    _rows: dict[Family, tuple[tuple[object, ...], float]]

    def row(
        self,
        family: Family,
        *,
        reason: str | None,
        unknown: str | None,
        quick: int | None,
        slow: int | None,
        outstanding: int,
        running: int,
        waiting: int,
        done: int,
        total: int,
    ) -> None:
        """A row's words where no `ledger.said` line carries them (a pass waiting, put off or held,
        with no run of its own): a `ledger.row` line on each change of what it says, and once a
        minute while it has work, so the log reads as the screen did."""
        words = (reason, unknown, quick, slow, outstanding > 0, running > 0)
        now = time.monotonic()
        was = self._rows.get(family)
        if was is not None and was[0] == words and (outstanding <= 0 or now - was[1] < 60):
            return
        if was is None and outstanding <= 0 and reason is None:
            return
        self._rows[family] = (words, now)
        # Asked for here, not kept: a logger kept from before the log was set up writes past a
        # test's capture.
        get_logger(__name__).info(
            "ledger.row",
            family=family.value,
            reason=reason,
            unknown=unknown,
            quick=quick,
            slow=slow,
            outstanding=outstanding,
            running=running,
            waiting=waiting,
            done=done,
            total=total,
        )
