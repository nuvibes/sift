# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import dataclass

from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.queue_switchboard import SwitchboardReads
from sift.kernel.jobs.tuning import BACKGROUND_PRIORITY
from sift.kernel.lanes import full_storages

FREE_AT_ONCE = 200
FREE_FRESH_FOR_SECONDS = 5

_FREE_OF_THE_PAUSE = """
SELECT id, type, priority FROM jobs INDEXED BY ix_jobs_by_type
 WHERE type IN (SELECT value FROM json_each(:types)) AND state = 'queued'
   AND (run_after IS NULL OR run_after <= :now)
   AND (:open OR NOT (COALESCE(timing, '') = 'quiet'
                      OR (timing IS NULL AND type IN (SELECT value FROM json_each(:quiet)))))
   AND (storage IS NULL OR storage NOT IN (SELECT value FROM json_each(:full))
        OR type NOT IN (SELECT value FROM json_each(:reads)))
   AND (EXISTS (SELECT 1 FROM json_each(jobs.payload, '$.products') AS made
                 WHERE made.value NOT IN (SELECT value FROM json_each(:products)))
        OR (type NOT IN (SELECT value FROM json_each(:unnamed))
            AND NOT EXISTS (SELECT 1 FROM json_each(jobs.payload, '$.products'))))
 ORDER BY priority, id
 LIMIT :most
"""


@dataclass(frozen=True, slots=True)
class HeldByProduct:
    products: str | None = None
    types: frozenset[str] = frozenset()
    unnamed: tuple[str, ...] = ()
    free: tuple[tuple[str, str, int], ...] = ()


NOTHING_BY_PRODUCT = HeldByProduct()


class ByProduct(SwitchboardReads):
    async def held_by_product(self, pause: Pause, not_ready: Collection[str] = ()) -> HeldByProduct:
        if not pause.products:
            return NOTHING_BY_PRODUCT
        from sift.kernel.jobs.registry import made_by, registered_product_carriers

        unnamed = tuple(
            [
                kind
                for kind in sorted(registered_product_carriers())
                if pause.holds(kind, await made_by(kind, ()))
            ]
        )
        types = pause.by_products()
        asked = HeldByProduct(json.dumps(sorted(pause.products)), types, unnamed)
        looked_in = types - set(not_ready)
        if not looked_in:
            return asked
        return HeldByProduct(asked.products, types, unnamed, await self._free(asked, looked_in))

    async def demand_by_type(
        self, kinds: Collection[str], *, most: int, pause: Pause, unnamed: Collection[str] = ()
    ) -> tuple[dict[str, int], dict[str, int]]:
        held = await self.held_by_product(pause, await self._not_ready_types())
        first, behind = await super().demand_by_type(
            kinds, most=most, pause=pause, unnamed={*unnamed, *held.unnamed}
        )
        for _, kind, priority in held.free:
            wanted = behind if priority >= BACKGROUND_PRIORITY else first
            if kind in kinds:
                wanted[kind] = wanted.get(kind, 0) + 1
        return first, behind

    async def _free(
        self, asked: HeldByProduct, types: frozenset[str]
    ) -> tuple[tuple[str, str, int], ...]:
        now, key = self._now(), (asked.products, asked.unnamed, types)
        seen = self._free_seen
        if seen is not None and seen[1] == key and now - seen[0] < FREE_FRESH_FOR_SECONDS:
            return seen[2]
        quiet = await self._held()
        rows = await self._db.fetch_all(
            _FREE_OF_THE_PAUSE,
            {
                "types": json.dumps(sorted(types)),
                "now": now,
                "open": quiet.open,
                "quiet": json.dumps(sorted(quiet.types)),
                "full": json.dumps(sorted(full_storages())),
                "reads": json.dumps(sorted(self.reads_its_file)),
                "products": asked.products,
                "unnamed": json.dumps(asked.unnamed),
                "most": FREE_AT_ONCE,
            },
        )
        found = tuple((str(row["id"]), str(row["type"]), int(row["priority"])) for row in rows)
        self._free_seen = (now, key, found)
        return found

    def _took_a_free_one(self, job_id: str) -> None:
        if self._free_seen is not None:
            at, key, found = self._free_seen
            left = tuple(one for one in found if one[0] != job_id)
            if len(left) < len(found):
                self._free_seen = (at, key, left) if left else None
