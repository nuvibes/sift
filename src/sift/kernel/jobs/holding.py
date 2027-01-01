# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from sift.kernel.jobs.queue_rows import Job, JobState
from sift.kernel.log import get_logger

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Pause:
    everything: bool = False
    types: frozenset[str] = frozenset()
    products: frozenset[str] = frozenset()

    def holds(self, job_type: str, products: Collection[str] = ()) -> bool:
        from sift.kernel.jobs.registry import watched_job_types

        if self.everything and job_type not in watched_job_types():
            return True
        if products and (set(products) <= self.products or job_type in self.by_products()):
            return set(products) <= self.products
        return job_type in self.types

    def by_products(self) -> frozenset[str]:
        from sift.kernel.jobs.registry import registered_product_carriers

        return self.types & registered_product_carriers() if self.products else frozenset()

    def covers(
        self,
        types: Collection[str],
        live: Sequence[tuple[str, Collection[str]]],
        own: Collection[str] = (),
    ) -> bool:
        if types and all(self.holds(one) for one in types):
            return True
        ours = {*types, *own}
        return bool(live) and all(
            self.holds(one, products) and (one in ours or one not in self.types)
            for one, products in live
        )


class Holding:
    def __init__(
        self, on_release: Callable[[], None], keep: Callable[[Pause], Awaitable[None]]
    ) -> None:
        self.held: frozenset[str] = frozenset()
        self.products: frozenset[str] = frozenset()
        self.held_all = False
        self._on_release = on_release
        self._keep = keep
        self._writing: asyncio.Task[None] | None = None

    @property
    def pause(self) -> Pause:
        return Pause(self.held_all, self.held, self.products)

    def restore(self, pause: Pause) -> None:
        self.held_all = pause.everything
        self.held = pause.types
        self.products = pause.products

    def hold(
        self, job_types: Collection[str] | None = None, products: Collection[str] = ()
    ) -> None:
        if job_types is None:
            self.held_all = True
        else:
            self.held = self.held | frozenset(job_types)
            self.products = self.products | frozenset(products)
        self._changed()

    def release(
        self, job_types: Collection[str] | None = None, products: Collection[str] = ()
    ) -> None:
        if job_types is None:
            self.held_all = False
        else:
            self.held = self.held - frozenset(job_types)
            self.products = self.products - frozenset(products)
        self._changed()
        self._on_release()

    def caps(self, limits: Mapping[str, int]) -> Mapping[str, int]:
        whole = self.held - self.pause.by_products()
        return {**limits, **dict.fromkeys(whole, 0)} if whole else limits

    def _changed(self) -> None:
        self._writing = asyncio.get_running_loop().create_task(self._write(self._writing))

    async def _write(self, before: asyncio.Task[None] | None) -> None:
        if before is not None:
            await before
        try:
            await self._keep(self.pause)
        except Exception:
            log.exception("jobs.pause_not_kept", everything=self.held_all)

    async def state_of(self, job: Job) -> JobState:
        from sift.kernel.jobs.registry import made_by

        if job.state is not JobState.QUEUED:
            return job.state
        named = job.payload.get("products")
        made = await made_by(job.type, [str(one) for one in named] if named else ())
        return JobState.PAUSED if self.pause.holds(job.type, made) else job.state

    async def kept(self) -> None:
        if self._writing is not None:
            await self._writing
