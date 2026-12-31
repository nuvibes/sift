# SPDX-License-Identifier: AGPL-3.0-or-later
"""What somebody paused: some job types, or the whole queue.

Held by the worker pool and kept in the queue's `job_holds`, so a restart starts as paused as it
stopped. A paused type is claimed under a cap of zero, so no waiting row changes and Resume is exact.
What runs is asked to stop where it can (`JobQueue.follow_the_pause`) and waits like the rest.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from sift.kernel.jobs.queue_rows import Job, JobState
from sift.kernel.log import get_logger

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Pause:
    """What is held: the whole queue, and the types and products held one by one."""

    everything: bool = False
    types: frozenset[str] = frozenset()
    products: frozenset[str] = frozenset()

    def holds(self, job_type: str, products: Collection[str] = ()) -> bool:
        """Whether a job of this type, making these products, is held: by a pause of everything (but
        work a person is watching), of its type, or of every product it makes (`by_products`)."""
        from sift.kernel.jobs.registry import watched_job_types

        if self.everything and job_type not in watched_job_types():
            return True
        if products and (set(products) <= self.products or job_type in self.by_products()):
            return set(products) <= self.products
        return job_type in self.types

    def by_products(self) -> frozenset[str]:
        """The paused types whose tasks carry several passes' products, and are held by those."""
        from sift.kernel.jobs.registry import registered_product_carriers

        return self.types & registered_product_carriers() if self.products else frozenset()

    def covers(
        self,
        types: Collection[str],
        live: Sequence[tuple[str, Collection[str]]],
        own: Collection[str] = (),
    ) -> bool:
        """Whether work of these types reads Paused, on Activity and on Tasks alike: every type of
        it is held, or every row of it queued or running is (`live`, by type and products). A row
        held by a type of neither `types` nor `own` is another pass's to resume, and not this
        work's pause."""
        if types and all(self.holds(one) for one in types):
            return True
        ours = {*types, *own}
        return bool(live) and all(
            self.holds(one, products) and (one in ours or one not in self.types)
            for one, products in live
        )


class Holding:
    """The pool's pause: which types are held, whether everything is, and the caps that follow.

    `keep` writes each change through, in the order they were pressed; `kept` waits for them."""

    def __init__(
        self, on_release: Callable[[], None], keep: Callable[[Pause], Awaitable[None]]
    ) -> None:
        self.held: frozenset[str] = frozenset()
        #: Products held: a step that makes only these is passed over, whatever its type, so a
        #: pass whose files run as another pass's steps pauses and that pass runs on.
        self.products: frozenset[str] = frozenset()
        self.held_all = False
        self._on_release = on_release
        self._keep = keep
        self._writing: asyncio.Task[None] | None = None

    @property
    def pause(self) -> Pause:
        return Pause(self.held_all, self.held, self.products)

    def restore(self, pause: Pause) -> None:
        """Hold what was kept, before any worker claims."""
        self.held_all = pause.everything
        self.held = pause.types
        self.products = pause.products

    def hold(
        self, job_types: Collection[str] | None = None, products: Collection[str] = ()
    ) -> None:
        """Pause these types and products, or every type with none named."""
        if job_types is None:
            self.held_all = True
        else:
            self.held = self.held | frozenset(job_types)
            self.products = self.products | frozenset(products)
        self._changed()

    def release(
        self, job_types: Collection[str] | None = None, products: Collection[str] = ()
    ) -> None:
        """Resume these types and products, or the whole queue with none named, and wake the
        idle workers."""
        if job_types is None:
            self.held_all = False
        else:
            self.held = self.held - frozenset(job_types)
            self.products = self.products - frozenset(products)
        self._changed()
        self._on_release()

    def caps(self, limits: Mapping[str, int]) -> Mapping[str, int]:
        """The caps a claim is handed: `limits`, with every type held whole at zero."""
        whole = self.held - self.pause.by_products()
        return {**limits, **dict.fromkeys(whole, 0)} if whole else limits

    def _changed(self) -> None:
        self._writing = asyncio.get_running_loop().create_task(self._write(self._writing))

    async def _write(self, before: asyncio.Task[None] | None) -> None:
        # After the write before it, and of the pause as it is by then: the last press lands last.
        if before is not None:
            await before
        try:
            await self._keep(self.pause)
        except Exception:
            log.exception("jobs.pause_not_kept", everything=self.held_all)

    async def state_of(self, job: Job) -> JobState:
        """The job's state as every screen says it: one that waits while a pause holds it is
        paused, though its row only waits."""
        from sift.kernel.jobs.registry import made_by

        if job.state is not JobState.QUEUED:
            return job.state
        named = job.payload.get("products")
        made = await made_by(job.type, [str(one) for one in named] if named else ())
        return JobState.PAUSED if self.pause.holds(job.type, made) else job.state

    async def kept(self) -> None:
        """Wait until every change so far is written."""
        if self._writing is not None:
            await self._writing
