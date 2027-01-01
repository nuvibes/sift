# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from contextlib import suppress
from pathlib import Path

from fastapi import FastAPI

from sift.kernel import attention, budget, device_load, lanes, media, storage_memory, wiring
from sift.kernel.background_group import GROUP, OwnUse
from sift.kernel.config import get_settings
from sift.kernel.content.identity_models import Location, LocationStatus
from sift.kernel.content.library import Root
from sift.kernel.db import readers_for
from sift.kernel.db_damage import LibraryDamaged
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import (
    Family,
    JobQueue,
    SystemCapabilities,
    WorkerPool,
    Workspaces,
    pace,
    registered_families,
)
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.queue_core import StoragesOf
from sift.kernel.jobs.recovery import IN_HAND_FILENAME
from sift.kernel.jobs.rollup import SoFar
from sift.kernel.log import get_logger, set_stage_sink
from sift.kernel.subprocess import cores_held_apart
from sift.kernel.threads import set_turns, size_shared_pool
from sift.kernel.version import app_version
from sift.kernel.wiring import provide
from sift.slices import (
    auth,
    download,
    faces,
    importing,
    library_roots,
    media_edit,
    media_jobs,
    performance,
    player,
    semantic,
    settings_hub,
)
from sift.wiring.built import Storage

log = get_logger(__name__)

STOP_GRACE_SECONDS = 2.0


def _makers_of(products: importing.ProductRegistry) -> dict[str, tuple[str, ...]]:
    makers: dict[str, tuple[str, ...]] = {}
    for one in products:
        if one.governed_by is not None:
            makers[one.governed_by] = (*makers.get(one.governed_by, ()), one.key)
    return makers


def pace_settings(full: int, previews: object, share_reads: int) -> dict[str, object]:
    return {
        importing.JOBS_AT_ONCE: full,
        "previews together": performance.resolve_generation_limit(previews, full),
        "network share reads": share_reads,
    }


class _PoolConfig:
    def __init__(
        self,
        store: Storage,
        queue: JobQueue,
        hardware: HardwareReport,
        hub: settings_hub.SettingsService,
        accelerator: media.Accelerator,
        book: Ledger,
        measuring: Callable[[], bool] = lambda: False,
        measured_reads: Callable[[], Awaitable[tuple[Mapping[str, int], Mapping[str, int]]]]
        | None = None,
    ) -> None:
        self._store = store
        self._queue = queue
        self._hardware = hardware
        self._get_app = hub.get_app
        self._accelerator = accelerator
        self._book = book
        self._measuring = measuring
        self._measured_reads = measured_reads
        self._paces = pace.Paces()
        self._own_use = OwnUse()

    minute_so_far: Callable[[], SoFar] | None = None

    _first_reading: asyncio.Task[bool] | None = None

    async def _others_busy(self, *, acting: bool) -> bool:
        if self._first_reading is None:
            self._first_reading = asyncio.create_task(
                device_load.READER.tick_off_loop(acting=acting), name="device_load.first_reading"
            )
            return device_load.READER.busy
        if not self._first_reading.done():
            await self._first_reading
        return await device_load.READER.tick_off_loop(acting=acting)

    async def __call__(self) -> tuple[int, dict[str, int]]:
        get_app = self._get_app
        full = performance.resolve_worker_count(
            await get_app(performance.WORKER_COUNT_KEY), self._hardware
        )
        step_back = bool(await get_app(performance.STEP_BACK_KEY))
        share = performance.resolve_step_back_share(await get_app(performance.STEP_BACK_SHARE_KEY))
        busy_on = bool(await get_app(performance.BUSY_STEP_BACK_KEY))
        measuring = self._measuring()
        others = await self._others_busy(acting=busy_on and not measuring)
        concurrency = attention.ATTENTION.workers(
            full,
            step_back=step_back,
            share=share,
            others_busy=busy_on and others,
            measuring=measuring,
        )
        share_reads = await self._resize_shared(full, concurrency)
        limits = {
            **player.job_limits(self._accelerator.encoder),
        }
        await self._own_caps(limits, concurrency)
        unfinished = await self._queue.due_by_type()
        limits.update(await self._divided(concurrency))
        previews = await get_app(performance.GENERATION_LIMIT_KEY)
        if not self._store.database.damage.writing_stopped:
            with suppress(LibraryDamaged):
                await self._book.settle(
                    unfinished,
                    settings=pace_settings(full, previews, share_reads),
                    stepped_back=attention.ATTENTION.holding,
                    passes=await self._queue.passes_due(unfinished),
                )
        return concurrency, limits

    def _hold_to(self, percent: int, running: int) -> None:
        set_turns(budget.turns(percent))
        own = self._own_use.read()
        held = GROUP.holding
        elsewhere = own + cores_held_apart()
        rate = budget.together_rate(os.cpu_count() or 1, percent=percent, own=elsewhere)
        GROUP.hold(rate, among=running)
        if GROUP.holding != held:
            log.info("background.held", percent=percent, own_cores=round(own, 2), rate=GROUP.rate)

    async def _resize_shared(self, full: int, concurrency: int) -> int:
        if media.set_share(running=concurrency, percent=attention.ATTENTION.share_now):
            log.info(
                "media.device_share.resized",
                workers=concurrency,
                percent=attention.ATTENTION.share_now,
            )
        self._hold_to(attention.ATTENTION.share_now, concurrency)
        if size_shared_pool(full):
            log.info("threads.shared.resized", workers=full)
        if media.set_jobs_at_once(full):
            log.info("media.thread_share.resized", workers=full)
        database = self._store.database
        if await database.resize_readers(readers_for(full)):
            log.info("db.readers.resized", readers=database.readers, workers=full)
        storage_lanes = lanes.installed()
        share_reads = performance.resolve_share_reads(
            await self._get_app(performance.SHARE_READS_KEY)
        )
        measured, limited = (
            await self._measured_reads() if self._measured_reads is not None else (None, None)
        )
        if storage_lanes is not None and await storage_lanes.configure(
            network_reads_at_once=share_reads, measured=measured, limited=limited
        ):
            log.info(
                "lanes.configured",
                network_reads_at_once=share_reads,
                measured=measured,
                limited=limited,
            )
        return share_reads

    async def _own_caps(self, limits: dict[str, int], concurrency: int) -> None:
        get_app = self._get_app
        downloads_at_once = download.at_once_limit(
            await get_app(download.AT_ONCE_KEY), await get_app(download.PAUSED_KEY)
        )
        if downloads_at_once is not None:
            limits[download.DOWNLOAD] = downloads_at_once

    async def _face_scans(self, concurrency: int, *, core_share: int = 0) -> int:
        get_app = self._get_app
        budget = str(await get_app(faces.BUDGET_KEY))
        threads = int(await get_app(faces.THREAD_COUNT_KEY) or 0)
        if core_share <= 0 and not (budget == "threads" and threads > 0):
            return performance.resolve_describe_share(concurrency)
        return faces.scans_at_once(
            budget=budget, core_share=core_share, threads=threads, workers=concurrency
        )

    async def _ceilings(self, concurrency: int, faces_on: bool) -> dict[str, int]:
        get_app = self._get_app
        generation = performance.resolve_generation_limit(
            await get_app(performance.GENERATION_LIMIT_KEY), concurrency
        )
        ceilings = {media_jobs.PREVIEW: generation, media_jobs.SPRITE: generation}
        core_share = int(await get_app(faces.CORE_SHARE_KEY) or 0)
        if faces_on and core_share > 0 and str(await get_app(faces.BUDGET_KEY)) == "share":
            recognition = await self._face_scans(concurrency, core_share=core_share)
            ceilings |= {faces.FACE_SCAN: recognition, importing.IDENTIFY_FILE: recognition}
        return ceilings

    async def _entitlements(self, concurrency: int, faces_on: bool) -> dict[str, int]:
        return {
            faces.FACE_SCAN: await self._face_scans(concurrency) if faces_on else 0,
            importing.IDENTIFY_FILE: await self._face_scans(concurrency)
            if faces_on
            else performance.resolve_describe_share(concurrency),
            semantic.SEMANTIC_DESCRIBE: performance.resolve_describe_share(concurrency),
            semantic.SEMANTIC_DESCRIBE_BESIDE: performance.resolve_describe_share(concurrency),
            media_jobs.PROBE: performance.resolve_probe_share(concurrency),
            media_jobs.THUMBNAIL: performance.resolve_thumbnail_share(concurrency),
            media_jobs.FINGERPRINT_FILE: performance.resolve_fingerprint_share(concurrency),
            library_roots.SCAN: performance.resolve_scan_share(
                await self._get_app(performance.SCAN_LIMIT_KEY), concurrency
            ),
            media_edit.COMPRESS: performance.resolve_compress_share(concurrency),
        }

    async def _divided(self, concurrency: int) -> dict[str, int]:
        get_app = self._get_app
        faces_on = bool(await get_app(faces.ENABLED_KEY))
        entitlements = await self._entitlements(concurrency, faces_on)
        paces = (
            {}
            if self.minute_so_far is None
            else self._paces.heard(self.minute_so_far(), concurrency)
        )
        ceilings = await self._ceilings(concurrency, faces_on)
        if paces:
            half = performance.resolve_generation_limit(performance.AUTOMATIC, concurrency)
            entitlements |= {media_jobs.PREVIEW: half, media_jobs.SPRITE: half}
        fixed: set[str] = set()
        if performance.scan_limit_is_fixed(await get_app(performance.SCAN_LIMIT_KEY)):
            fixed.add(library_roots.SCAN)
        if (
            faces_on
            and str(await get_app(faces.BUDGET_KEY)) == "threads"
            and int(await get_app(faces.THREAD_COUNT_KEY) or 0) > 0
        ):
            fixed |= {faces.FACE_SCAN, importing.IDENTIFY_FILE}
        busy, background = await self._queue.demand_by_type(
            entitlements, most=concurrency, pause=await self._queue.holds()
        )
        placed = budget.divide(
            workers=concurrency,
            entitlements=entitlements,
            busy=busy,
            background=background,
            fixed=fixed,
            waited_on={media_jobs.THUMBNAIL},
            ceilings=ceilings,
            paces=paces,
        )
        for kind in {media_jobs.PREVIEW, media_jobs.SPRITE} - entitlements.keys():
            most = ceilings[kind]
            placed[kind] = budget.Placed(most, taken=0, ceiling=most, reason=budget.CEILING)
        pace.put_in_force(placed, workers=concurrency)
        return {kind: one.places for kind, one in placed.items() if kind != media_jobs.THUMBNAIL}


NAMED_WITHIN_SECONDS = 2.0


def _lane_keys() -> Callable[[str], Awaitable[str | None]]:
    last: dict[str, str] = {}
    asking: dict[str, asyncio.Task[None]] = {}

    async def key_of(folder: str) -> str | None:
        if not storage_memory.known(folder):
            asked = asking.get(folder)
            if asked is None or asked.done():
                asked = asking[folder] = asyncio.create_task(storage_memory.learn(folder))
                if folder not in last:
                    await asyncio.wait({asked}, timeout=NAMED_WITHIN_SECONDS)
        if storage_memory.known(folder):
            last[folder] = lanes.storage_key_of_folder(Path(folder))
        return last.get(folder)

    return key_of


def storages_of_assets(
    locations_of: Callable[[Sequence[str]], Awaitable[Mapping[str, Sequence[Location]]]],
    roots: Callable[[], Awaitable[Sequence[Root]]],
    with_a_local_copy: Callable[[Sequence[str]], Awaitable[Collection[str]]],
) -> StoragesOf:
    key_of = _lane_keys()

    async def storages(asset_ids: Sequence[str]) -> dict[str, str | None]:
        found: dict[str, str | None] = dict.fromkeys(await with_a_local_copy(asset_ids))
        folders = {root.id: root.abs_path for root in await roots()}
        by_root: dict[str, str | None] = {}
        places = await locations_of([one for one in asset_ids if one not in found])
        for asset, copies in places.items():
            read = next((one for one in copies if one.status is LocationStatus.PRESENT), None)
            if read is None or read.root_id not in folders:
                found[asset] = None
                continue
            folder = folders[read.root_id]
            if read.root_id not in by_root:
                by_root[read.root_id] = await key_of(folder)
            inside = str((Path(folder) / (read.archive_rel_path or read.rel_path)).parent)
            if storage_memory.known(inside):
                found[asset] = lanes.storage_key_of_folder(Path(inside))
            elif (named := by_root[read.root_id]) is not None:
                found[asset] = named
        return found

    return storages


async def _due(queue: JobQueue) -> tuple[dict[str, int], dict[str, set[Family]]]:
    due = await queue.due_by_type()
    return due, await queue.passes_due(due)


async def close_the_last_runs(app: FastAPI, store: Storage, queue: JobQueue) -> None:
    if not store.database.damage.writing_stopped:
        with suppress(LibraryDamaged):
            await wiring.part_of_app(app, wiring.LEDGER).start(*await _due(queue))


async def keep_the_open_runs(app: FastAPI, store: Storage, queue: JobQueue) -> None:
    if not store.database.damage.writing_stopped:
        with suppress(LibraryDamaged):
            await wiring.part_of_app(app, wiring.LEDGER).close(*await _due(queue))


async def build_workers(
    app: FastAPI,
    store: Storage,
    queue: JobQueue,
    hardware: HardwareReport,
    hub: settings_hub.SettingsService,
    master_keys: auth.MasterKeyStore,
    accelerator: media.Accelerator,
) -> WorkerPool:

    book = Ledger(
        store.database,
        machine=hardware.profile_label,
        profile=hardware.profile,
        version=app_version(),
        families_of=registered_families(),
        accelerator=lambda: accelerator.state,
        products_of=_makers_of(wiring.part_of_app(app, importing.PRODUCTS)),
    )
    set_stage_sink(book.stage)
    provide(app, wiring.LEDGER, book)
    book.first_prices = wiring.part_of_app(app, performance.SELF_TEST_RUNNER).prices

    def measuring() -> bool:
        runner = wiring.part_of_app_or_none(app, performance.SELF_TEST_RUNNER)
        return runner is not None and runner.state.running

    async def measured_reads() -> tuple[dict[str, int], dict[str, int]]:
        runner = wiring.part_of_app_or_none(app, performance.SELF_TEST_RUNNER)
        kept = await runner.rates() if runner is not None else None
        return (kept.reads_at_once(), kept.local_limits()) if kept is not None else ({}, {})

    read_pool_config = _PoolConfig(
        store, queue, hardware, hub, accelerator, book, measuring, measured_reads
    )

    initial_concurrency, initial_limits = await read_pool_config()
    settings = get_settings()
    pool = WorkerPool(
        queue,
        concurrency=initial_concurrency,
        capabilities=SystemCapabilities(
            content=store.content,
            library=store.library,
            secrets=download.AdminMasterKey(store.database, master_keys),
            workspaces=Workspaces(settings.cache_dir / "jobs"),
        ),
        limits=initial_limits,
        read_config=read_pool_config,
        ledger=book,
        woken_by=(attention.ATTENTION.listen,),
        shutdown_grace=STOP_GRACE_SECONDS,
        in_hand_at=store.database.path.parent / IN_HAND_FILENAME,
        storages_of=storages_of_assets(
            store.content.locations_of, store.library.roots, store.content.with_a_local_copy
        ),
    )
    read_pool_config.minute_so_far = pool.minute.so_far
    device_load.READER.tasks_running = pool.running_now
    await pool.read_pause()
    provide(app, wiring.QUEUE, queue)
    provide(app, wiring.POOL, pool)
    provide(app, wiring.QUEUE_GLANCE, media_jobs.glances_of(app))
    return pool
