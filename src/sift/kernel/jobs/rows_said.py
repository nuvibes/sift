# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time

from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger


class RowsSaid:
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
        words = (reason, unknown, quick, slow, outstanding > 0, running > 0)
        now = time.monotonic()
        was = self._rows.get(family)
        if was is not None and was[0] == words and (outstanding <= 0 or now - was[1] < 60):
            return
        if was is None and outstanding <= 0 and reason is None:
            return
        self._rows[family] = (words, now)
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
