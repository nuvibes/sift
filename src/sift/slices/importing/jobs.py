# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable, Mapping, Sequence
from functools import partial
from typing import Protocol

from sift.kernel.content import ContentStore, VerdictProduct
from sift.kernel.jobs import (
    JobBlocked,
    JobContext,
    JobFailedPermanently,
    JobHeld,
    held_for,
    register_handler,
)
from sift.kernel.jobs.failure_words import why_left_out
from sift.kernel.jobs.families import AGAIN, Family
from sift.kernel.jobs.ledger import BUILD_STAGE_PREFIX
from sift.kernel.log import get_logger, timing_hook
from sift.slices.importing import coming
from sift.slices.importing.products import (
    Lacking,
    Product,
    ProductRegistry,
    count_lacking,
    lacking_files_page,
    lacking_on_page,
)

log = get_logger(__name__)

GENERATE = "generate"
GENERATE_FILE = "generate_file"
IDENTIFY = "identify"
IDENTIFY_FILE = "identify_file"

RUNS: Mapping[Family, tuple[str, str]] = {
    Family.GENERATE: (GENERATE, GENERATE_FILE),
    Family.IDENTIFY: (IDENTIFY, IDENTIFY_FILE),
}

MEASURING_FIRST = (
    "Benchmarking the computer running Sift first, to find the fastest way to process"
    " your files. This only runs once and takes up to 10 minutes."
)

MEASURED_FIRST = "measured_first"

ARRIVED = coming.ARRIVED

OLDER = "older"

WALK = "walk"

WALK_FROM = "walk_from"

FRESH = "fresh"

WEIGHED_AS_WALKED = "weighed_as_walked"

AGAIN_WALKS = 3


class OnePicture(Protocol):
    def prepared(
        self, asset_id: str, passes: Sequence[Product]
    ) -> contextlib.AbstractAsyncContextManager[None]: ...


Arriving = Callable[[str], Awaitable[list[str]]]


class Unpressed(Protocol):
    async def page(self, context: JobContext, run_type: str, file_type: str) -> None: ...

    async def still_wanted(self, asset_id: str, keys: Sequence[str]) -> list[str]: ...


NOT_READ_YET_SECONDS = 60.0

NOT_READ_YET = "Waiting for Sift to read this file's details first."


async def _again_behind_the_benchmark(context: JobContext, run_type: str) -> None:
    await context.enqueue_child(
        run_type,
        {**context.payload, MEASURED_FIRST: True},
        priority=context.hands_out_at,
        requested_by=context.job.requested_by,
    )
    await context.set_progress(1.0)
    await context.set_note(MEASURING_FIRST)
    log.info("importing.build.measuring_first")


async def build(
    context: JobContext,
    *,
    content: ContentStore,
    products: ProductRegistry,
    run_type: str,
    file_type: str,
    arriving: Arriving | None = None,
) -> None:
    await context.set_units(0)
    keys = [str(one) for one in context.payload.get("products") or [] if products.get(str(one))]
    roots = _roots(context.payload.get("roots"))
    after = _page_key(context.payload.get("after"))
    walk = int(context.payload.get(WALK) or 0)
    first = after is None and not context.payload.get("offset") and walk == 0
    queued_before = int(context.payload.get("queued") or 0)
    files = int(context.payload.get("files") or 0)
    if not keys:
        await context.set_progress(1.0)
        await context.set_note("You didn't select anything to run.")
        log.info("importing.build.nothing_ticked")
        return

    if first and not context.payload.get(MEASURED_FIRST) and not await products.machine.answered():
        await products.machine.measure()
        await _again_behind_the_benchmark(context, run_type)
        return
    if first:
        for key in keys:
            product = products.get(key)
            if product is not None and product.before_run is not None:
                await product.before_run()
    walked = await lacking_files_page(products, keys, content, after=after, roots=roots)
    page = walked.ids
    lacking = await lacking_on_page(products, keys, page, content)
    taken, adopted = await _take_over_coming(context, products, keys, lacking, file_type, arriving)
    await _drop_finished(products, keys, lacking, content)
    queued = queued_before + len(
        [asset_id for asset_id in taken if not lacking.by_file.get(asset_id)]
    )
    fresh, added = await hand_out(context, lacking, file_type)
    for key, count in adopted.items():
        added[key] = added.get(key, 0) + count
    if walk > 0:
        if added:
            await context.add_to_weight(added)
    elif context.payload.get(WEIGHED_AS_WALKED):
        await _weigh_the_run(context, products, content, keys, roots, added, done=walked.done)
    queued += fresh
    fresh += int(context.payload.get(FRESH) or 0)
    done = walked.done
    last = walked.last if not done else None
    await ask_next(context, run_type, keys, roots, last, queued, fresh=fresh)
    await context.set_progress(1.0)
    await context.set_note(handed_out(queued=queued, files=files, done=done))
    log.info(
        "importing.build.page",
        queued=queued,
        walked=len(page),
        done=done,
        walk=walk,
        products=keys,
    )


async def _weigh_the_run(
    context: JobContext,
    products: ProductRegistry,
    content: ContentStore,
    keys: list[str],
    roots: list[str] | None,
    added: dict[str, int],
    *,
    done: bool,
) -> None:
    if done:
        if added:
            await context.add_to_weight(added)
        await context.queue.weighed_whole(context.job.id, context.worker_id)
        return
    counted = await count_lacking(products, content, keys, keys, roots=roots)
    lacking_now = {key: counted.each.get(key, 0) for key in keys}
    await context.queue.set_weight(context.job.id, context.worker_id, lacking_now)


async def hand_out(
    context: JobContext, lacking: Lacking, file_type: str, *, mark: str | None = None
) -> tuple[int, dict[str, int]]:
    marked = {} if mark is None else {mark: True}
    added: dict[str, int] = {}
    payloads = []
    for asset_id, wanted in lacking.by_file.items():
        if not wanted:
            continue
        payloads.append({"asset_id": asset_id, "products": wanted, **marked})
        for key in wanted:
            added[key] = added.get(key, 0) + 1
    if not payloads:
        return 0, added
    await context.raise_if_canceled()
    await context.enqueue_children(file_type, payloads, priority=context.hands_out_at)
    return len(payloads), added


async def ask_next(
    context: JobContext,
    run_type: str,
    keys: list[str],
    roots: list[str] | None,
    last: str | None,
    queued: int,
    *,
    fresh: int,
) -> None:
    files = int(context.payload.get("files") or 0)
    walk = int(context.payload.get(WALK) or 0)
    walk_from = int(context.payload.get(WALK_FROM) or 0)
    following: dict[str, object] = {"products": keys, "queued": queued, "files": files}
    if roots is not None:
        following["roots"] = list(roots)
    if context.payload.get(OLDER):
        following[OLDER] = True
    if last is not None:
        following["after"] = last
        if walk:
            following.update({WALK: walk, WALK_FROM: walk_from})
        if fresh:
            following[FRESH] = fresh
    elif _walks_again(walk, handed=fresh):
        following.update({WALK: walk + 1, WALK_FROM: queued})
    else:
        return
    await context.enqueue_child(run_type, following, priority=context.hands_out_at)


def _walks_again(walk: int, *, handed: int) -> bool:
    return handed > 0 and walk < AGAIN_WALKS


async def _take_over_coming(
    context: JobContext,
    products: ProductRegistry,
    keys: list[str],
    lacking: Lacking,
    file_type: str,
    arriving: Arriving | None,
) -> tuple[set[str], dict[str, int]]:
    taken: set[str] = set()
    adopted: dict[str, int] = {}
    governed = [one.governed_by for key in keys if (one := products.get(key)) and one.governed_by]
    files = [asset_id for asset_id, wanted in lacking.by_file.items() if wanted]
    live = await context.queue.live_for([file_type, *governed], files, of_job=context.job.id)
    for key in keys:
        product = products.get(key)
        file_ids = [asset_id for asset_id, wanted in lacking.by_file.items() if key in wanted]
        if product is None or not file_ids:
            continue
        types = [file_type] + ([product.governed_by] if product.governed_by is not None else [])
        found = await coming.take_over(
            context.queue,
            types,
            file_ids,
            key,
            priority=context.hands_out_at,
            requested_by=context.job.requested_by,
            at=context.job.timing,
            wants=None if arriving is None else partial(_arrival_wants, arriving),
            live=live,
            into=context.job.id,
        )
        taken |= found.pulled
        for made, count in found.weighs.items():
            if made in keys:
                adopted[made] = adopted.get(made, 0) + count
        for asset_id in found.files:
            lacking.by_file[asset_id].remove(key)
    return taken, adopted


async def _arrival_wants(arriving: Arriving, asset_id: str, key: str) -> bool:
    return key in await arriving(asset_id)


async def _drop_finished(
    products: ProductRegistry, keys: list[str], lacking: Lacking, content: ContentStore
) -> None:
    still = [asset_id for asset_id, wanted in lacking.by_file.items() if wanted]
    if still:
        now = await lacking_on_page(products, keys, still, content)
        for asset_id in still:
            lacking.by_file[asset_id] = [
                key for key in lacking.by_file[asset_id] if key in now.by_file.get(asset_id, ())
            ]


class _ProductsSee:
    def __init__(self, inner: JobContext) -> None:
        object.__setattr__(self, "_inner", inner)

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    def __setattr__(self, name: str, value: object) -> None:
        setattr(self._inner, name, value)

    async def set_progress(self, _fraction: float) -> None:
        return None


class _NotMade:
    def __init__(self) -> None:
        self.waiting: JobBlocked | None = None
        self.holding: Exception | None = None
        self.refused: JobFailedPermanently | None = None

    def keep(self, product: str, error: Exception) -> bool:
        if isinstance(error, JobBlocked):
            self.waiting, how = self.waiting or error, "waiting"
        elif held_for(error) is not None:
            self.holding, how = self.holding or error, "held"
        elif isinstance(error, JobFailedPermanently) and not error.expected:
            self.refused, how = self.refused or error, "refused"
        else:
            return False
        log.info("importing.build.product_not_made", product=product, how=how, why=str(error))
        return True

    def first(self) -> Exception | None:
        return self.holding or self.waiting or self.refused


async def build_file(
    context: JobContext,
    *,
    products: ProductRegistry,
    pictures: OnePicture | None = None,
    arriving: Arriving | None = None,
    content: ContentStore | None = None,
    older: Unpressed | None = None,
) -> None:
    from typing import cast

    asset_id = str(context.payload["asset_id"])
    if content is not None and await _not_read_yet(content, asset_id):
        gave_up = await read_gave_up(content, asset_id)
        if gave_up is None:
            raise JobHeld(NOT_READ_YET, retry_in=NOT_READ_YET_SECONDS)
        await context.set_note(gave_up)
        return
    wanted = await _wanted(context, asset_id, arriving, older)
    made = [products.get(key) for key in wanted]
    steps = [one for one in made if one is not None]
    not_made = _NotMade()
    settles: dict[str, None] = {}
    still = pictures.prepared(asset_id, steps) if pictures is not None else contextlib.nullcontext()
    again = {"again": True} if context.payload.get(AGAIN) is True else {}
    quiet = cast(JobContext, _ProductsSee(context))
    async with products.one_pass.prepared(asset_id, steps, **again), still:
        for index, product in enumerate(steps):
            if index:
                await context.raise_if_canceled()
            with timing_hook(BUILD_STAGE_PREFIX + product.key, asset_id=asset_id):
                try:
                    await product.build(quiet)
                except Exception as error:
                    if not not_made.keep(product.key, error):
                        raise
                else:
                    settles.update(dict.fromkeys(product.settles_into))
            await context.set_progress((index + 1) / len(steps))
    await context.queue.settle_into(list(settles))
    if (why := not_made.first()) is not None:
        raise why


async def _wanted(
    context: JobContext, asset_id: str, arriving: Arriving | None, older: Unpressed | None
) -> list[str]:
    wanted = [str(one) for one in context.payload.get("products") or []]
    if context.payload.get(ARRIVED) and arriving is not None:
        wanted = await arriving(asset_id)
    if context.payload.get(OLDER) and context.job.requested_by is None and older is not None:
        wanted = await older.still_wanted(asset_id, wanted)
    return wanted


async def _not_read_yet(content: ContentStore, asset_id: str) -> bool:
    asset = await content.get(asset_id)
    return (
        asset is not None
        and asset.probed_at is None
        and asset.media_type in ("image", "video")
        and not (asset.width and asset.height)
    )


async def read_gave_up(content: ContentStore, asset_id: str) -> str | None:
    if not await _not_read_yet(content, asset_id):
        return None
    given_up = await content.verdict_of(asset_id, VerdictProduct.PROBE)
    if given_up is None or given_up.transient:
        return None
    return why_left_out(given_up.code, given_up.reason)


def _page_key(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    return value


def _roots(value: object) -> list[str] | None:
    if not isinstance(value, list):
        return None
    return [str(one) for one in value]


def handed_out(*, queued: int, files: int, done: bool) -> str:
    if not done and not files:
        return f"{queued:,} files so far."
    of = queued if done else files
    if of == 0:
        return "Nothing was missing."
    return "1 file was missing something." if of == 1 else f"{of:,} files were missing something."


def _page_handler(
    content: ContentStore,
    products: ProductRegistry,
    run_type: str,
    file_type: str,
    arriving: Arriving | None,
    older: Unpressed | None = None,
) -> Callable[[JobContext], Awaitable[None]]:

    async def page(context: JobContext) -> None:
        if older is not None and context.payload.get(OLDER):
            await older.page(context, run_type, file_type)
            return
        await build(
            context,
            content=content,
            products=products,
            run_type=run_type,
            file_type=file_type,
            arriving=arriving,
        )

    return page


Guard = Callable[[Callable[[JobContext], Awaitable[None]]], Callable[[JobContext], Awaitable[None]]]


def _file_handler(
    products: ProductRegistry,
    pictures: OnePicture | None,
    arriving: Arriving | None,
    content: ContentStore | None,
    older: Unpressed | None = None,
) -> Callable[[JobContext], Awaitable[None]]:

    async def one_file(context: JobContext) -> None:
        await build_file(
            context,
            products=products,
            pictures=pictures,
            arriving=arriving,
            content=content,
            older=older,
        )

    return one_file


def register_handlers(
    *,
    content: ContentStore,
    products: ProductRegistry,
    pictures: OnePicture | None = None,
    arriving: Arriving | None = None,
    arrivals_make: Callable[[], Awaitable[Sequence[str]]] | None = None,
    tools_that_run: Guard | None = None,
    older: Unpressed | None = None,
) -> None:
    for family, (run_type, file_type) in RUNS.items():
        register_handler(
            run_type,
            _page_handler(
                content,
                products,
                run_type,
                file_type,
                arriving if family is Family.IDENTIFY else None,
                older,
            ),
            name=(
                "Checking what to generate"
                if family is Family.GENERATE
                else "Checking what to identify"
            ),
            family=family,
            needs_ready=False,
            carries_products=True,
        )
        one_file = _file_handler(
            products,
            pictures if family is Family.IDENTIFY else None,
            arriving,
            content if family is Family.IDENTIFY else None,
            older,
        )
        register_handler(
            file_type,
            tools_that_run(one_file) if tools_that_run else one_file,
            name=(
                "Generating missing thumbnails and fingerprints"
                if family is Family.GENERATE
                else "Identifying file"
            ),
            family=family,
            needs_ready=False,
            carries_products=True,
            unnamed_make=arrivals_make if family is Family.IDENTIFY else None,
        )
