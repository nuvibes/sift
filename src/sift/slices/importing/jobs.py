# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Build: one pass over the files lacking a ticked product, a page per job, one task per file.

One task per file makes every ticked product the file lacks on a single read of it. The pages are
the files the count of what is lacking counts, so a run costs the work, not the library.
"""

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

#: The two runs, by family: the page job that walks the library and the task it hands out per file.
RUNS: Mapping[Family, tuple[str, str]] = {
    Family.GENERATE: (GENERATE, GENERATE_FILE),
    Family.IDENTIFY: (IDENTIFY, IDENTIFY_FILE),
}

#: What the run says while the self-test goes, on the Activity screen.
MEASURING_FIRST = (
    "Benchmarking the computer running Sift first, to find the fastest way to process"
    " your files. This only runs once and takes up to 10 minutes."
)

#: The payload key of a first page queued again behind the benchmark it asked for.
MEASURED_FIRST = "measured_first"

#: The payload key of a file's task handed out as it landed: its products are what the import
#: switches want for it, asked when it runs (`Arriving`). Kept beside the take-over that reads it.
ARRIVED = coming.ARRIVED

#: The payload key of a run nobody pressed, over older files, and of its tasks (`older.OlderFiles`).
OLDER = "older"

#: The payload key of which walk of the library a page belongs to: 0 is the press's own.
WALK = "walk"

#: The payload key of how many files the run had handed out when this walk began.
WALK_FROM = "walk_from"

#: The payload key of how many NEW tasks this walk has handed out so far, on its later pages.
#: Work already waiting that a page takes over is not new: its file was known before the walk.
FRESH = "fresh"

#: The payload key of a run pressed before its count was kept. Its first page weighs it
#: (`_weigh_the_run`), and the mark goes.
WEIGHED_AS_WALKED = "weighed_as_walked"

#: How many times a run walks the library again after a walk ends. A walk goes page by page
#: behind its own tasks, so a file read or landed behind where it got to is missed; the run means
#: everything lacking when it finishes, so a walk that handed a new task out is followed by another
#: from the top, and one that hands out nothing new ends the run. Three bounds a library that never
#: stops importing: each walk hands out what landed during the one before, and what lands after
#: the last is counted on the Build sheet for the next press.
AGAIN_WALKS = 3


class OnePicture(Protocol):
    """Reads a still once for every product of a task (`sift.kernel.ml.pictures.OnePicture`)."""

    def prepared(
        self, asset_id: str, passes: Sequence[Product]
    ) -> contextlib.AbstractAsyncContextManager[None]: ...


#: Which of the identify products the import switches want for a file as it lands, by key.
Arriving = Callable[[str], Awaitable[list[str]]]


class Unpressed(Protocol):
    """The runs over older files that nobody pressed (`older.OlderFiles`)."""

    async def page(self, context: JobContext, run_type: str, file_type: str) -> None: ...

    async def still_wanted(self, asset_id: str, keys: Sequence[str]) -> list[str]: ...


#: How long a task for a file not yet read waits before it asks again: its read is queued ahead.
NOT_READ_YET_SECONDS = 60.0

#: What a task held for its file's read says on the Tasks screen.
NOT_READ_YET = "Waiting for Sift to read this file's details first."


async def _again_behind_the_benchmark(context: JobContext, run_type: str) -> None:
    """Queue this page again, still the press's: the files come in the run that opens then."""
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
    """Hand out one task per file for one page of the library, then ask for the next page.

    `arriving` answers what a file's landing task will make, so one the switches leave idle is
    not taken for this run's work (`take_over`)."""
    # A page is about no file of its own: the tasks it hands out are the run's files.
    await context.set_units(0)
    keys = [str(one) for one in context.payload.get("products") or [] if products.get(str(one))]
    roots = _roots(context.payload.get("roots"))
    # A page queued with an offset or an older key starts again from the top, which is harmless.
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

    # A machine never measured asks for the benchmark first and queues this page again behind it.
    if first and not context.payload.get(MEASURED_FIRST) and not await products.machine.answered():
        await products.machine.measure()
        await _again_behind_the_benchmark(context, run_type)
        return
    # And each ticked product's once-per-run housekeeping, on the first page only.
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
    # ONE RULE FOR WHAT A RUN IS WEIGHED BY, a whole run or one over some folders: every file
    # it hands out AND every file whose waiting work it takes over from another run or a
    # landing file is this run's work. The count at the press already holds both for its own
    # walk; a walk again, and a run pressed before its count was kept, add them as they meet
    # them. Its own tasks met again are never added twice (`coming.Coming.adopted`).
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
    """Weigh a run pressed before its count was kept, on the page that finds it unweighed: by what
    the page `added` where the walk is `done` with it, and else by a count of what lacks. The next
    page waits behind this one's tasks, so a weight left to it would hold the run's time back."""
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
    """One task per file lacking anything, at the urgency the run was asked for, read from this
    job's own row: how many, and how many per product. `mark` is a payload key each carries."""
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
    # The page's tasks in one write, not one write and one heartbeat a file.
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
    """Queue the walk's next page from `last`, or, at its end, the next walk (`_walks_again`).
    `fresh` is how many new tasks this walk has handed out, this page's among them."""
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
        # Queued behind this walk's last tasks, so it starts as they are taken; work still running
        # is coming, and not handed out twice.
        following.update({WALK: walk + 1, WALK_FROM: queued})
    else:
        return
    await context.enqueue_child(run_type, following, priority=context.hands_out_at)


def _walks_again(walk: int, *, handed: int) -> bool:
    """Whether a walk that just ended, having handed out `handed` new tasks, is followed by
    another (`AGAIN_WALKS`). A whole run's
    figures are the library's own counts; a run over some folders has its weight raised by what
    each walk again hands out or takes over (`build`)."""
    return handed > 0 and walk < AGAIN_WALKS


async def _take_over_coming(
    context: JobContext,
    products: ProductRegistry,
    keys: list[str],
    lacking: Lacking,
    file_type: str,
    arriving: Arriving | None,
) -> tuple[set[str], dict[str, int]]:
    # Work already coming for a file is not handed out again: waiting work becomes this run's.
    # Answers the files taken over, and per product how many this run adopted from others.
    taken: set[str] = set()
    adopted: dict[str, int] = {}
    governed = [one.governed_by for key in keys if (one := products.get(key)) and one.governed_by]
    files = [asset_id for asset_id, wanted in lacking.by_file.items() if wanted]
    # One read of the queue for the page, whatever the number of products.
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
        # A row taken over is this run's step from then on, so a later walk meets it as its own
        # and it is weighed once, by every product it makes that this run asks for.
        for made, count in found.weighs.items():
            if made in keys:
                adopted[made] = adopted.get(made, 0) + count
        for asset_id in found.files:
            lacking.by_file[asset_id].remove(key)
    return taken, adopted


async def _arrival_wants(arriving: Arriving, asset_id: str, key: str) -> bool:
    """Whether a file's landing task will make this product, asked as it will ask when it runs."""
    return key in await arriving(asset_id)


async def _drop_finished(
    products: ProductRegistry, keys: list[str], lacking: Lacking, content: ContentStore
) -> None:
    # A file whose own job finished between the two reads is neither lacking nor coming: read again.
    still = [asset_id for asset_id, wanted in lacking.by_file.items() if wanted]
    if still:
        now = await lacking_on_page(products, keys, still, content)
        for asset_id in still:
            lacking.by_file[asset_id] = [
                key for key in lacking.by_file[asset_id] if key in now.by_file.get(asset_id, ())
            ]


class _ProductsSee:
    """A file task's context as its products see it (`build_file`): the task marks progress once per
    product, so a product's own mark, written when it runs as a job of its own, is not written."""

    def __init__(self, inner: JobContext) -> None:
        object.__setattr__(self, "_inner", inner)

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    def __setattr__(self, name: str, value: object) -> None:
        setattr(self._inner, name, value)

    async def set_progress(self, _fraction: float) -> None:
        return None


class _NotMade:
    """What one file's products were not made for, while the rest of them are."""

    def __init__(self) -> None:
        #: The first one's words: the one a person would expect to see named.
        self.waiting: JobBlocked | None = None
        #: A product this machine cannot make just now is held rather than failed (`held_for`).
        self.holding: Exception | None = None
        #: One the file is refused for good fails the task last: no retry makes it.
        self.refused: JobFailedPermanently | None = None

    def keep(self, product: str, error: Exception) -> bool:
        """Whether the rest are still made; otherwise the error ends the task."""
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
    """Make every product this file lacks on one read; one that must wait does not park the rest.

    Given `content`, a file not yet read waits for its read: a picture of unknown size would be
    looked at as two pixels square and filed as having nobody in it. One whose read gave up for
    good ends here, done, with the read's sentence."""
    from typing import cast

    asset_id = str(context.payload["asset_id"])
    if content is not None and await _not_read_yet(content, asset_id):
        gave_up = await read_gave_up(content, asset_id)
        if gave_up is None:
            raise JobHeld(NOT_READ_YET, retry_in=NOT_READ_YET_SECONDS)
        # A wait for that read never ends, and nothing here can be made.
        await context.set_note(gave_up)
        return
    wanted = await _wanted(context, asset_id, arriving, older)
    made = [products.get(key) for key in wanted]
    steps = [one for one in made if one is not None]
    not_made = _NotMade()
    settles: dict[str, None] = {}
    # A video read once where that is cheaper; a still decoded once for every product.
    still = pictures.prepared(asset_id, steps) if pictures is not None else contextlib.nullcontext()
    # A press making a file's pictures again plans them into the one read too (`AGAIN`); asked
    # only then, so a reader that plans no such thing is asked as before.
    again = {"again": True} if context.payload.get(AGAIN) is True else {}
    quiet = cast(JobContext, _ProductsSee(context))
    async with products.one_pass.prepared(asset_id, steps, **again), still:
        for index, product in enumerate(steps):
            if index:
                # Between products: the claim just made answered for the first, and each check
                # is a write. The pool's heartbeat watches the task throughout.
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
    # The passes that read what was just made, asked for once the run's files stop landing.
    # None asked is no write: `settle_into` asks for each in turn.
    await context.queue.settle_into(list(settles))
    if (why := not_made.first()) is not None:
        raise why


async def _wanted(
    context: JobContext, asset_id: str, arriving: Arriving | None, older: Unpressed | None
) -> list[str]:
    """The products this file is to have, as queued or as its folder's switches say now."""
    wanted = [str(one) for one in context.payload.get("products") or []]
    if context.payload.get(ARRIVED) and arriving is not None:
        # A file that just landed: what its folder's switches want now, not when it was queued.
        wanted = await arriving(asset_id)
    if context.payload.get(OLDER) and context.job.requested_by is None and older is not None:
        # A press that took this task over wants it made whatever its task is set to now.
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
    """The read's sentence where a file waits for a read that gave up for good, or None: nothing
    is made for such a file, by a task or a press."""
    if not await _not_read_yet(content, asset_id):
        return None
    given_up = await content.verdict_of(asset_id, VerdictProduct.PROBE)
    if given_up is None or given_up.transient:
        return None
    return why_left_out(given_up.code, given_up.reason)


def _page_key(value: object) -> str | None:
    """The walk's key as a payload carries it (the last file id met), or None to start at the
    top."""
    if not isinstance(value, str) or not value:
        return None
    return value


def _roots(value: object) -> list[str] | None:
    """The library folders a run was asked for; None for a whole run."""
    if not isinstance(value, list):
        return None
    return [str(one) for one in value]


def handed_out(*, queued: int, files: int, done: bool) -> str:
    """How many files the run is over, for whoever pressed the button: said while it goes on and
    after it has ended, so in words that hold in both."""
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
    """One family's page job with its two job types bound, as a closure, not a loop lambda."""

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


#: Wraps a handler so it fails before it starts.
Guard = Callable[[Callable[[JobContext], Awaitable[None]]], Callable[[JobContext], Awaitable[None]]]


def _file_handler(
    products: ProductRegistry,
    pictures: OnePicture | None,
    arriving: Arriving | None,
    content: ContentStore | None,
    older: Unpressed | None = None,
) -> Callable[[JobContext], Awaitable[None]]:
    """One family's task per file, as a closure, not a loop lambda: the Generate run's products
    read no still and wait for no read, so only Identify's task is handed the two."""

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
    """Claim both runs' job types, each under its own family; neither waits on readiness.

    `arriving` answers a file's task handed out as it landed (`ARRIVED`), and `arrivals_make` whose
    work such a task is while it waits, by the library's switches. `tools_that_run` fails a
    file's task in words before it starts where a media tool cannot be run, so no product marks
    the file for its tool's fault."""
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
            # Named per family, so the Type list on Activity can tell the two apart.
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
            # Named per family, because the two carry different products.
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
