# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from sift.kernel.db import Database, Row, in_clause
from sift.kernel.jobs.families import Family

TOOK = "took_us"
BEGAN, ENDED = "from", "to"

_RECENT = "SELECT * FROM work_runs ORDER BY started_at DESC LIMIT ?"
_ONE = "SELECT * FROM work_runs WHERE id = ?"
_RECORDED_AMONG = "SELECT id, ended_with FROM work_runs WHERE id IN (?*)"
_LAST_ENDED_OF_FAMILY = """
SELECT * FROM work_runs
 WHERE family = ? AND finished_at IS NOT NULL AND stopped != 2
 ORDER BY finished_at DESC, id DESC
 LIMIT 1
"""

LAST_RUN_FOR_PRODUCTS = """
SELECT * FROM work_runs
 WHERE finished_at IS NOT NULL AND stopped != 2
   AND (EXISTS (SELECT 1 FROM json_each(work_runs.made_for) made
                 WHERE made.value IN (SELECT value FROM json_each(?)))
        OR (made_for IS NULL AND family = ?))
 ORDER BY finished_at DESC, id DESC
 LIMIT 1
"""

LAST_RUNS_FOR_PRODUCTS = """
SELECT asked.key AS asked, r.* FROM json_each(?) AS asked
  JOIN work_runs r ON r.id = (
       SELECT w.id FROM work_runs w
        WHERE w.finished_at IS NOT NULL AND w.stopped != 2
          AND (EXISTS (SELECT 1 FROM json_each(w.made_for) made
                        WHERE made.value IN (SELECT value FROM json_each(asked.value, '$[0]')))
               OR (w.made_for IS NULL AND w.family = json_extract(asked.value, '$[1]')))
        ORDER BY w.finished_at DESC, w.id DESC
        LIMIT 1)
"""


@dataclass(frozen=True, slots=True)
class RunRecord:
    id: str
    family: str
    started_at: int
    finished_at: int | None
    stopped: bool
    jobs_done: int
    jobs_failed: int
    worker_ms: int
    files: dict[str, dict[str, int]]
    stages: dict[str, dict[str, int]]
    machine: str
    profile: str
    settings: dict[str, object]
    version: str
    products: dict[str, dict[str, int]] = field(default_factory=dict)
    accelerator: str = ""
    requested_by: str | None = None
    made_for: tuple[str, ...] | None = None
    ended_with: dict[str, int] = field(default_factory=dict)
    time_left: dict[str, object] | None = None
    updated_at: int | None = None
    spans: dict[str, tuple[int, int]] = field(default_factory=dict)
    interrupted: bool = False

    @property
    def seconds(self) -> int | None:
        if self.finished_at is None:
            return None
        return max(0, self.finished_at - self.started_at)

    @property
    def files_total(self) -> int:
        return sum(int(one.get("n", 0)) for one in self.files.values())

    @property
    def bytes_total(self) -> int:
        return sum(int(one.get("bytes", 0)) for one in self.files.values())

    @property
    def jobs_per_minute(self) -> float | None:
        took = self.seconds
        if took is None or took <= 0 or self.jobs_done <= 0:
            return None
        return self.jobs_done * 60 / took

    @property
    def files_per_minute(self) -> float | None:
        took = self.seconds
        if took is None or took <= 0 or self.files_total <= 0:
            return None
        return self.files_total * 60 / took


def own_part(
    spans: Mapping[str, tuple[int, int]], products: Iterable[str]
) -> tuple[int, int] | None:
    mine = [spans[one] for one in products if one in spans]
    return (min(one[0] for one in mine), max(one[1] for one in mine)) if mine else None


def run_record(row: Row) -> RunRecord:
    products = json.loads(str(row["products"]))
    return RunRecord(
        id=str(row["id"]),
        family=str(row["family"]),
        started_at=int(row["started_at"]),
        finished_at=None if row["finished_at"] is None else int(row["finished_at"]),
        stopped=int(row["stopped"]) == 1,
        updated_at=int(row["updated_at"]),
        spans={k: (one[BEGAN], one[ENDED]) for k, one in products.items() if ENDED in one},
        interrupted=int(row["stopped"]) == 2,
        jobs_done=int(row["jobs_done"]),
        jobs_failed=int(row["jobs_failed"]),
        worker_ms=int(row["worker_ms"]),
        files=json.loads(str(row["files"])),
        stages=json.loads(str(row["stages"])),
        machine=str(row["machine"]),
        profile=str(row["profile"]),
        settings=json.loads(str(row["settings"])),
        version=str(row["version"]),
        products={
            key: {k: n for k, n in one.items() if k not in (BEGAN, ENDED)}
            for key, one in products.items()
            if one.keys() - {BEGAN, ENDED}
        },
        accelerator=str(row["accelerator"]),
        requested_by=None if row["requested_by"] is None else str(row["requested_by"]),
        made_for=None if row["made_for"] is None else tuple(json.loads(str(row["made_for"]))),
        ended_with=json.loads(str(row["ended_with"] or "{}")),
        time_left=json.loads(str(row["time_left"])) if row["time_left"] else None,
    )


class RunReads:
    _db: Database

    async def last_run_for(self, products: Sequence[str], family: Family) -> RunRecord | None:
        row = await self._db.fetch_one(
            LAST_RUN_FOR_PRODUCTS, (json.dumps(list(products)), family.value)
        )
        return None if row is None else run_record(row)

    async def last_runs_for(
        self, asks: Sequence[tuple[Sequence[str], Family]]
    ) -> list[RunRecord | None]:
        if not asks:
            return []
        bound = json.dumps([[list(products), family.value] for products, family in asks])
        found = {
            int(row["asked"]): run_record(row)
            for row in await self._db.fetch_all(LAST_RUNS_FOR_PRODUCTS, (bound,))
        }
        return [found.get(index) for index in range(len(asks))]

    async def last_run(self, family: Family) -> RunRecord | None:
        row = await self._db.fetch_one(_LAST_ENDED_OF_FAMILY, (family.value,))
        return None if row is None else run_record(row)

    async def recent(self, *, limit: int = 30) -> list[RunRecord]:
        return [run_record(row) for row in await self._db.fetch_all(_RECENT, (limit,))]

    async def get(self, run_id: str) -> RunRecord | None:
        row = await self._db.fetch_one(_ONE, (run_id,))
        return None if row is None else run_record(row)

    async def recorded_among(self, run_ids: Sequence[str]) -> dict[str, dict[str, int]]:
        wanted = sorted(set(run_ids))
        if not wanted:
            return {}
        asked, values = in_clause(_RECORDED_AMONG, wanted)
        return {
            str(row["id"]): json.loads(str(row["ended_with"] or "{}"))
            for row in await self._db.fetch_all(asked, values)
        }
