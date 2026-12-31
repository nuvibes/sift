# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is still to come, per kind of job, and whether each pass can run at all."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from functools import partial
from typing import Any

from fastapi import FastAPI

from sift.kernel import wiring
from sift.kernel.content import ContentStore, LibraryStore, Owed, Owes, owes_product
from sift.kernel.jobs import JobQueue, WorkAhead, by_itself_job_types, registered_families
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.queue_rows import FilesToRead
from sift.kernel.jobs.switchboard import one_reading
from sift.kernel.jobs.work_ahead import Standing
from sift.kernel.log import get_logger
from sift.kernel.wiring import provide
from sift.slices import faces, importing, media_jobs, music, semantic, stash_migration, watermarks
from sift.slices.importing.jobs import OLDER
from sift.wiring.built import Storage, Understanding
from sift.wiring.readiness import identify_can_run, meaning_can_run

log = get_logger(__name__)


async def _nothing_ahead() -> int:
    """A job type whose rows weigh nothing on the family's bar. See where it is registered."""
    return 0


def _asked_for(payloads: Sequence[Mapping[str, Any]]) -> tuple[list[str], list[str] | None]:
    """The products the live runs of one family are making, and the folders they are over."""
    keys: list[str] = []
    roots: set[str] = set()
    whole = False
    for payload in payloads:
        for key in payload.get("products", ()):
            if isinstance(key, str) and key not in keys:
                keys.append(key)
        named = payload.get("roots")
        # A run nobody pressed is over every folder.
        if isinstance(named, list) and not payload.get(OLDER):
            roots.update(one for one in named if isinstance(one, str))
        else:
            whole = True
    return keys, None if whole or not payloads else sorted(roots)


async def _pass_ahead(
    queue: JobQueue, run_type: str, products: importing.ProductRegistry, content: ContentStore
) -> int:
    """How many files the runs of one family still have to make something for."""
    keys, roots = _asked_for(await queue.live_payloads(run_type))
    if not keys:
        return 0
    return await importing.files_lacking(products, keys, content, roots=roots)


async def _pass_ahead_by_kind(
    queue: JobQueue,
    run_type: str,
    file_type: str,
    products: importing.ProductRegistry,
    content: ContentStore,
) -> dict[str, int]:
    """What `_pass_ahead` counts, by media kind, and the kind of every task already queued."""
    keys, roots = _asked_for(await queue.live_payloads(run_type))
    split = await importing.lacking_by_kind(products, keys, content, roots=roots) if keys else {}
    tasks = await queue.live_asset_ids(file_type)
    kinds = await content.kinds_of(tasks)
    for asset_id in tasks:
        if (kind := kinds.get(asset_id)) is not None:
            split[kind] = split.get(kind, 0) + 1
    return split


#: The products counted together, by the job type each one's work is counted under.
_COUNTED: dict[str, str] = {
    **{picture.job_type: picture.key for picture in media_jobs.PICTURES},
    media_jobs.FINGERPRINT_FILE: "fingerprints",
    faces.FACE_SCAN: "faces",
    semantic.SEMANTIC_DESCRIBE: "meaning",
    watermarks.WATERMARK_READ: "watermarks",
    music.AUDIO_FINGERPRINT: music.PRODUCT,
}


async def _asked_of(products: importing.ProductRegistry, key: str) -> Owes | None:
    """What to count for one product, or None for one not registered or that wants nothing."""
    product = products.get(key)
    lack = None if product is None else await product.lack()
    if product is None or lack is None:
        return None
    return owes_product(replace(lack, within=await products.within(product)), key)


async def _at_one_moment(
    queue: JobQueue,
    products: importing.ProductRegistry,
    content: ContentStore,
    switching: semantic.SemanticService,
) -> dict[str, Standing]:
    """Every product's files done, left and on their way, and the switch-over's to the new Smart
    Search models, from one snapshot. A product switched off wants nothing."""
    found: dict[str, Standing] = {}
    asks: dict[str, Owes] = {}
    for job_type, key in _COUNTED.items():
        try:
            async with one_reading():
                asked = await _asked_of(products, key)
        except Exception as exc:
            # Left out, which is "not known": nought would say its work is finished.
            log.warning("work_ahead.product_unread", product=key, error=str(exc))
            continue
        found[job_type] = Standing(Owed())
        if asked is not None:
            asks[job_type] = asked
    moving = await switching.beside_owes()
    found[semantic.SEMANTIC_DESCRIBE_BESIDE] = Standing(Owed())
    by_itself = False
    if moving is not None:
        asks[semantic.SEMANTIC_DESCRIBE_BESIDE] = moving
        by_itself = await semantic.walks_again(queue, switching)
    for job_type, owed in (await content.owed(asks, queue.files_under_way)).items():
        beside = job_type == semantic.SEMANTIC_DESCRIBE_BESIDE
        found[job_type] = Standing(owed, on_request=not (beside and by_itself))
    return found


def _declare_readiness(
    queue: JobQueue, products: importing.ProductRegistry, understanding: Understanding
) -> None:
    # Whether each pass can run at all, declared beside its counters.
    queue.switchboard.declare_ready(
        Family.IDENTIFY, partial(identify_can_run, understanding.faces, understanding.watermarks)
    )
    queue.switchboard.declare_ready(
        Family.SEMANTIC, partial(meaning_can_run, understanding.semantic)
    )
    queue.switchboard.declare_window(Family.IDENTIFY, products.night_start)


async def _walks_to_read(queue: JobQueue, library: LibraryStore) -> FilesToRead:
    """Not the probes: tens of thousands wait during an import, and none is a walk."""
    quiet = by_itself_job_types()
    walks = [kind for kind, family in registered_families().items() if family is Family.SCAN]
    unread = await queue.files_to_read([kind for kind in walks if kind not in quiet])
    for root_id in unread.uncounted_in:
        top = await library.root_folder(root_id)
        # A folder's time is recorded only at the end of a whole walk of it.
        unread.read_before += top is not None and top.seen_mtime is not None
    return unread


def build_work_ahead(
    app: FastAPI,
    store: Storage,
    queue: JobQueue,
    products: importing.ProductRegistry,
    understanding: Understanding,
) -> None:
    """What is still to come per kind of job, and whether each pass can run at all."""
    # Each counter belongs to whoever owns the record it reads.
    ahead = WorkAhead(to_read=partial(_walks_to_read, queue, store.library))
    queue.listen_for_run_ends(ahead.run_ended)
    queue.listen_for_pauses(ahead.moved_by_hand)
    ahead.register(media_jobs.PROBE, store.content.unread_count)

    # One counter per pass; a run's page job weighs nothing, or its files would count twice.
    for run_type, file_type in importing.RUNS.values():
        ahead.register(file_type, partial(_pass_ahead, queue, run_type, products, store.content))
        ahead.register(run_type, _nothing_ahead)
    # Generate's work split by media kind: a video's pictures cost a hundred times a photograph's.
    generate_run, generate_file = importing.RUNS[Family.GENERATE]
    ahead.register_kinds(
        generate_file,
        partial(_pass_ahead_by_kind, queue, generate_run, generate_file, products, store.content),
    )
    ahead.register_together(
        partial(_at_one_moment, queue, products, store.content, understanding.semantic)
    )
    ahead.register(
        stash_migration.STASH_ARRIVED,
        wiring.part_of_app(app, stash_migration.SERVICE).arrived_count,
    )
    ahead.register_done(media_jobs.PROBE, store.content.read_count)
    _declare_readiness(queue, products, understanding)

    provide(app, wiring.WORK_AHEAD, ahead)
