# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which files a run gave up on and why, as its History line keeps them.

They are written into the run's own `ran` event as it ends, so "6 failed" opens to the six for as
long as the line is there; the jobs themselves are cleared away long before.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from sift.kernel.db import Connection, in_clause
from sift.kernel.ledger import NAME_NOW

#: The most files, and the most reasons without a file, one line keeps by name.
FAILED_KEPT = 100


@dataclass
class RunFailures:
    """What a run's jobs gave up on, as it goes. A try that is tried again is not one."""

    #: Each file by id, with why, the newest last.
    files: dict[str, str] = field(default_factory=dict)
    #: Why the jobs that were about no one file ended, with how many of each.
    others: Counter[str] = field(default_factory=Counter)

    def add(self, asset_id: str | None, why: str) -> None:
        if asset_id is None:
            self.others[why] += 1
            return
        self.files.pop(asset_id, None)
        self.files[asset_id] = why

    async def kept(self, connection: Connection) -> dict[str, object]:
        """What the line keeps: how many in all, the newest files by name under each reason, and
        the reasons no file was behind."""
        newest = list(self.files.items())[: -FAILED_KEPT - 1 : -1]
        names: dict[str, str | None] = {}
        if newest:
            asked, values = in_clause(NAME_NOW["asset"], [one for one, _why in newest])
            for row in await connection.execute_fetchall(asked, values):
                names[str(row["id"])] = None if row["name"] is None else str(row["name"])
        of_each = Counter(self.files.values())
        listed: dict[str, list[list[str | None]]] = {}
        for asset_id, why in newest:
            listed.setdefault(why, []).append([asset_id, names.get(asset_id)])
        return {
            "total": len(self.files) + self.others.total(),
            "files": [
                {"why": why, "n": of_each[why], "files": files} for why, files in listed.items()
            ],
            "others": [{"why": why, "n": n} for why, n in self.others.most_common(FAILED_KEPT)],
        }
