# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass
from functools import partial

from sift.kernel.content import ContentStore
from sift.kernel.jobs import BACKGROUND_PRIORITY, JobContext, JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.slices.importing import coming
from sift.slices.importing.jobs import (
    MEASURED_FIRST,
    OLDER,
    RUNS,
    ask_next,
    hand_out,
    handed_out,
)
from sift.slices.importing.products import (
    Lacking,
    Product,
    ProductRegistry,
    Wanted,
    lacking_files_page,
    lacking_on_page,
)
from sift.slices.importing.store import CalledOff

log = get_logger(__name__)

OLDER_FILES = "older_files"


@dataclass(frozen=True, slots=True)
class OlderFiles:
    products: ProductRegistry
    policy: Wanted
    content: ContentStore
    queue: JobQueue
    begins: Callable[[str], Awaitable[bool]]
    folders: Callable[[], Awaitable[Sequence[str]]]
    called_off: CalledOff
    set_by: Callable[[str], Collection[str]]

    async def take_up(self) -> list[str]:
        started = []
        folders = sorted(await self.folders())
        off, _again = await self.called_off.standing()
        for family, (run_type, _file_type) in RUNS.items():
            going = await self.queue.live_payloads(run_type)
            under_way = {key for one in going if one.get(OLDER) for key in one["products"]}
            keys = [key for key in await self._starting(family) if key not in under_way | off]
            if not keys:
                continue
            each, files = await self._count(keys)
            if not files:
                continue
            payload = {"products": keys, "files": files, "roots": folders, "each": each}
            payload |= {MEASURED_FIRST: True, OLDER: True}
            started.append(
                await self.queue.enqueue(
                    run_type, payload, dedupe=True, priority=BACKGROUND_PRIORITY
                )
            )
            log.info("importing.older.started", products=keys, files=files)
        return started

    async def page(self, context: JobContext, run_type: str, file_type: str) -> None:
        await context.set_units(0)
        keys = [key for key in context.payload["products"] if await self._still_starts(str(key))]
        folders = [str(one) for one in context.payload["roots"]]
        after = context.payload.get("after")
        queued = int(context.payload.get("queued") or 0)
        done = True
        if after is None:
            for key in keys:
                product = self.products.get(key)
                if product is not None and product.before_run is not None:
                    await product.before_run()
        if keys:
            walked = await lacking_files_page(self.products, keys, self.content, after=after)
            owed = await self._owed(keys, walked.ids)
            handed, _added = await hand_out(context, owed, file_type, mark=OLDER)
            queued, done = queued + handed, walked.done
            if not done:
                await ask_next(context, run_type, keys, folders, walked.last, queued, fresh=0)
        await context.set_progress(1.0)
        files = int(context.payload.get("files") or 0)
        await context.set_note(handed_out(queued=queued, files=files, done=done))

    async def still_wanted(self, asset_id: str, keys: Sequence[str]) -> list[str]:
        wanted = []
        for key in keys:
            product = self.products.get(key)
            if (
                product is not None
                and product.governed_by is not None
                and await self._still_starts(key)
                and await self.policy.allowed_among(product.governed_by, [asset_id])
            ):
                wanted.append(key)
        return wanted

    async def call_off(self, job_types: set[str], products: set[str]) -> None:
        taken = {
            one.key for one in self.products if one.key in products or one.governed_by in job_types
        }
        if taken:
            await self.called_off.call_off(taken)
            log.info("importing.older.called_off", products=sorted(taken))

    async def pressed(self, keys: Collection[str]) -> None:
        await self.called_off.ask_again(keys)

    async def settings_saved(self, keys: Collection[str]) -> None:
        await self.called_off.ask_again(
            [one.key for one in self.products if set(self.set_by(one.key)) & set(keys)]
        )

    async def _starting(self, family: Family) -> list[str]:
        return [
            one.key
            for one in self.products
            if one.family is family
            and await self._still_starts(one.key)
            and (one.cannot_run is None or await one.cannot_run() is None)
        ]

    async def _still_starts(self, key: str) -> bool:
        product = self.products.get(key)
        return product is not None and product.never_made is not None and await self.begins(key)

    async def _count(self, keys: list[str]) -> tuple[dict[str, int], int]:
        each = dict.fromkeys(keys, 0)
        files, after = 0, None
        while True:
            walked = await lacking_files_page(self.products, keys, self.content, after=after)
            owed = await self._owed(keys, walked.ids)
            for wanted in owed.by_file.values():
                files += 1
                for key in wanted:
                    each[key] += 1
            if walked.done:
                return each, files
            after = walked.last

    async def _owed(self, keys: Sequence[str], asset_ids: Sequence[str]) -> Lacking:
        owed = Lacking()
        lacking = await lacking_on_page(self.products, keys, asset_ids, self.content)
        for key in keys:
            files = [one for one, wanted in lacking.by_file.items() if key in wanted]
            product = self.products.get(key)
            if product is None or not files:
                continue
            for asset_id in sorted(await self._never_given(product, files)):
                owed.add(asset_id, key)
        return owed

    async def _never_given(self, product: Product, files: Sequence[str]) -> set[str]:
        if product.never_made is None or product.governed_by is None:
            return set()
        never = await self.content.true_among(product.never_made, files)
        if not never:
            return never
        never &= await self.policy.allowed_among(product.governed_by, sorted(never))
        kinds = [RUNS[product.family][1], product.governed_by]
        _off, again = await self.called_off.standing()
        tasks = [
            *await self.queue.live_for(kinds, sorted(never)),
            *await self.queue.stopped_for(
                kinds, sorted(never), canceled_after=again.get(product.key, 0)
            ),
        ]
        return never - coming.files_with(tasks, product.key)


async def look(context: JobContext, *, older: OlderFiles) -> None:
    if saved := context.payload.get("settings"):
        await older.settings_saved(saved)
    await older.take_up()
    await context.set_progress(1.0)


async def ask(queue: JobQueue, *, settings: Collection[str] = ()) -> None:
    payload = {"settings": sorted(settings)} if settings else {}
    await queue.enqueue_when_settled(
        OLDER_FILES, payload=payload, delay=0, priority=BACKGROUND_PRIORITY
    )


def register_older_files(older: OlderFiles) -> None:
    register_handler(
        OLDER_FILES,
        partial(look, older=older),
        name="Finding files that still need processing",
        needs_ready=False,
        alone=True,
        unlisted=True,
    )
