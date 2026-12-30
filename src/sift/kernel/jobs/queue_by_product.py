# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a pause of a pass leaves free among the tasks that carry several passes' products.

One task a file makes what several passes want, so a paused pass holds such a task by its products:
only where every one of them is paused. The rest are looked up off the write lock and handed to the
claim by id, as the held ones before them may be a whole library's."""

from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import dataclass

from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.queue_switchboard import SwitchboardReads
from sift.kernel.jobs.tuning import BACKGROUND_PRIORITY
from sift.kernel.lanes import full_storages

#: How many free tasks one look finds: a look walks the held ones before them.
FREE_AT_ONCE = 200
#: How old, in seconds, the last look may be: a task canceled since is still among what it found.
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
    """A pause of products, as a claim takes it."""

    #: The products held, or None where none is.
    products: str | None = None
    #: The paused types whose tasks are held by their products alone.
    types: frozenset[str] = frozenset()
    #: The types whose tasks that name no product are held: what they would make is paused.
    unnamed: tuple[str, ...] = ()
    #: The tasks of `types` that are free, the first to be claimed first: id, type, urgency.
    free: tuple[tuple[str, str, int], ...] = ()


NOTHING_BY_PRODUCT = HeldByProduct()


class ByProduct(SwitchboardReads):
    """The queue's look at what a pause of products holds and leaves."""

    async def held_by_product(self, pause: Pause, not_ready: Collection[str] = ()) -> HeldByProduct:
        """What this pause holds by products, and the tasks of a paused type it leaves free."""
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
        """The demand by type, with the tasks of a paused pass its pause leaves free."""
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
        """A task the last look found was claimed: the last of them asks for another look."""
        if self._free_seen is not None:
            at, key, found = self._free_seen
            left = tuple(one for one in found if one[0] != job_id)
            if len(left) < len(found):
                self._free_seen = (at, key, left) if left else None
