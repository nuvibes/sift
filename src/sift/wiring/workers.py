# SPDX-License-Identifier: AGPL-3.0-or-later
"""The worker pool, sized from the settings and kept there, and the ledger of what each run cost."""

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

#: How long a stop waits for jobs in flight to reach their own stop before cancelling them, each
#: then handed back uncharged. A person closing the app, and a container's stop, wait on it.
STOP_GRACE_SECONDS = 2.0


def _makers_of(products: importing.ProductRegistry) -> dict[str, tuple[str, ...]]:
    """Which products each job type makes, from each product's own `governed_by` type."""
    makers: dict[str, tuple[str, ...]] = {}
    for one in products:
        if one.governed_by is not None:
            makers[one.governed_by] = (*makers.get(one.governed_by, ()), one.key)
    return makers


def pace_settings(full: int, previews: object, share_reads: int) -> dict[str, object]:
    """The settings a pace belongs to, at the full worker count: stepping back is not a change."""
    return {
        importing.JOBS_AT_ONCE: full,
        "previews together": performance.resolve_generation_limit(previews, full),
        "network share reads": share_reads,
    }


class _PoolConfig:
    """Workers and per-type caps as the performance settings say, 0 resolved; polled by the pool."""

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

    #: The pool's own minute, which exists once the pool built from the first read does.
    minute_so_far: Callable[[], SoFar] | None = None

    #: The start's reading of the device, taken behind the start (`_others_busy`).
    _first_reading: asyncio.Task[bool] | None = None

    async def _others_busy(self, *, acting: bool) -> bool:
        """Whether other programs keep the device busy. The start's reading only begins the series
        and answers nothing yet, so it is taken behind the start and the standing verdict used."""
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
        # Read first: every per-kind share below is a share of the count that actually runs.
        step_back = bool(await get_app(performance.STEP_BACK_KEY))
        share = performance.resolve_step_back_share(await get_app(performance.STEP_BACK_SHARE_KEY))
        busy_on = bool(await get_app(performance.BUSY_STEP_BACK_KEY))
        measuring = self._measuring()
        # Read whatever the setting says, so its log shows what it would have done.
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
            # The accelerator's cap: three on a card, one on the processor, where two encodes fight.
            **player.job_limits(self._accelerator.encoder),
        }
        await self._own_caps(limits, concurrency)
        unfinished = await self._queue.due_by_type()
        limits.update(await self._divided(concurrency))
        # The ledger closes runs whose family has nothing due and records the three pace settings.
        previews = await get_app(performance.GENERATION_LIMIT_KEY)
        # Nothing is recorded on a damaged library (the read-only start), nor once the start-up
        # check finds damage while this records: the pool is still read and built.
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
        """Hold what background work computes to `percent` of the device: its turns in this
        process, and the children of `running` workers together, to what this process and the
        tools Windows kept out of the group leave of the share."""
        set_turns(budget.turns(percent))
        # Read at every pass, so the average is there when Sift steps back.
        own = self._own_use.read()
        held = GROUP.holding
        elsewhere = own + cores_held_apart()
        rate = budget.together_rate(os.cpu_count() or 1, percent=percent, own=elsewhere)
        GROUP.hold(rate, among=running)
        if GROUP.holding != held:
            log.info("background.held", percent=percent, own_cores=round(own, 2), rate=GROUP.rate)

    async def _resize_shared(self, full: int, concurrency: int) -> int:
        """Size what the workers share from the counts; the network share reads, for the ledger."""
        # And each tool's threads, from the same share (`media.set_share`).
        if media.set_share(running=concurrency, percent=attention.ATTENTION.share_now):
            log.info(
                "media.device_share.resized",
                workers=concurrency,
                percent=attention.ATTENTION.share_now,
            )
        self._hold_to(attention.ATTENTION.share_now, concurrency)
        # The shared thread pool follows the workers, or it becomes the unseen ceiling.
        if size_shared_pool(full):
            log.info("threads.shared.resized", workers=full)
        # And one ffmpeg's share of the machine, from the number set here (`media.jobs_at_once`).
        if media.set_jobs_at_once(full):
            log.info("media.thread_share.resized", workers=full)
        # And the database's read connections, so the browser is left one to borrow (`readers_for`).
        database = self._store.database
        if await database.resize_readers(readers_for(full)):
            log.info("db.readers.resized", readers=database.readers, workers=full)
        # And the reads at a time per network share (`kernel.lanes`), through the installed lanes.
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
        """The caps outside the division below."""
        get_app = self._get_app
        # Downloads sit outside the shared budget: they wait on another server, not this machine.
        downloads_at_once = download.at_once_limit(
            await get_app(download.AT_ONCE_KEY), await get_app(download.PAUSED_KEY)
        )
        if downloads_at_once is not None:
            limits[download.DOWNLOAD] = downloads_at_once

    async def _face_scans(self, concurrency: int, *, core_share: int = 0) -> int:
        """Recognition's share: the typed number of files, or the `core_share` a person set; on
        Automatic an even share with describing, which the division then moves by what it
        measures. The benchmark's number is how many asks its model answers best, not how many
        files may be read and prepared for it."""
        get_app = self._get_app
        budget = str(await get_app(faces.BUDGET_KEY))
        threads = int(await get_app(faces.THREAD_COUNT_KEY) or 0)
        if core_share <= 0 and not (budget == "threads" and threads > 0):
            return performance.resolve_describe_share(concurrency)
        return faces.scans_at_once(
            budget=budget, core_share=core_share, threads=threads, workers=concurrency
        )

    async def _ceilings(self, concurrency: int, faces_on: bool) -> dict[str, int]:
        """The most a kind may have whatever the others leave: a person's share for recognition,
        and the previews' number, theirs or Automatic's half."""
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
            # The pressed run's share is the same control as a scan's recognition.
            importing.IDENTIFY_FILE: await self._face_scans(concurrency)
            if faces_on
            else performance.resolve_describe_share(concurrency),
            semantic.SEMANTIC_DESCRIBE: performance.resolve_describe_share(concurrency),
            # The switch-over's describing, on the same share: never both sets' work at once.
            semantic.SEMANTIC_DESCRIBE_BESIDE: performance.resolve_describe_share(concurrency),
            # Probing, inside the division so it cannot hold every worker (`PROBE_SHARE`).
            media_jobs.PROBE: performance.resolve_probe_share(concurrency),
            # The thumbnail, counted so the passes make room and never capped (`THUMBNAIL_SHARE`).
            media_jobs.THUMBNAIL: performance.resolve_thumbnail_share(concurrency),
            # An arriving file's fingerprints (`FINGERPRINT_SHARE`).
            media_jobs.FINGERPRINT_FILE: performance.resolve_fingerprint_share(concurrency),
            library_roots.SCAN: performance.resolve_scan_share(
                await self._get_app(performance.SCAN_LIMIT_KEY), concurrency
            ),
            # Compressing files, in the division: a share nobody uses goes to whoever is using
            # theirs.
            media_edit.COMPRESS: performance.resolve_compress_share(concurrency),
        }

    async def _divided(self, concurrency: int) -> dict[str, int]:
        """The long passes and the machine they share, divided by `kernel.budget`."""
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
            # Measured, the previews are divided with the rest; until then only their ceiling
            # holds them.
            half = performance.resolve_generation_limit(performance.AUTOMATIC, concurrency)
            entitlements |= {media_jobs.PREVIEW: half, media_jobs.SPRITE: half}
        # Divided on what can run now: a typed limit is exact.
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


#: How long the first lookup on a storage nobody has read yet waits for the system to name it.
NAMED_WITHIN_SECONDS = 2.0


def _lane_keys() -> Callable[[str], Awaitable[str | None]]:
    """The lane key of a library folder's storage, never waiting on a share for one learned
    before: the last answer stands while the system is asked again on a thread. None where it has
    not said."""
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
    """The pool's `storages_of`: where a job reads each asset from, as `media_sources.resolve`
    chooses it: its copy in the cache, on no library storage (None), or the first copy present, by
    its own folder's lane where that is in hand and its library folder's where not."""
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
    """The work due by type, and whose it is where its tasks name what they make."""
    due = await queue.due_by_type()
    return due, await queue.passes_due(due)


async def close_the_last_runs(app: FastAPI, store: Storage, queue: JobQueue) -> None:
    """Close the runs the last process left open, once the ledger knows what each task is called.
    A damaged library opens read-only: nothing is closed, nor once the check finds damage here."""
    if not store.database.damage.writing_stopped:
        with suppress(LibraryDamaged):
            await wiring.part_of_app(app, wiring.LEDGER).start(*await _due(queue))


async def keep_the_open_runs(app: FastAPI, store: Storage, queue: JobQueue) -> None:
    """The workers have stopped: end the runs whose work is done, and write the others through."""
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
    """The worker pool, built here and started by the caller once every handler exists."""

    # What each run costs, built before the pool and the settings reader that feed it.
    book = Ledger(
        store.database,
        machine=hardware.profile_label,
        profile=hardware.profile,
        version=app_version(),
        families_of=registered_families(),
        accelerator=lambda: accelerator.state,
        # Which product each maker's job type is for, from `Product.governed_by`.
        products_of=_makers_of(wiring.part_of_app(app, importing.PRODUCTS)),
    )
    set_stage_sink(book.stage)
    provide(app, wiring.LEDGER, book)
    book.first_prices = wiring.part_of_app(app, performance.SELF_TEST_RUNNER).prices

    def measuring() -> bool:
        runner = wiring.part_of_app_or_none(app, performance.SELF_TEST_RUNNER)
        return runner is not None and runner.state.running

    async def measured_reads() -> tuple[dict[str, int], dict[str, int]]:
        """Each measured storage's readers, and the local drives the lanes cap."""
        runner = wiring.part_of_app_or_none(app, performance.SELF_TEST_RUNNER)
        kept = await runner.rates() if runner is not None else None
        return (kept.reads_at_once(), kept.local_limits()) if kept is not None else ({}, {})

    read_pool_config = _PoolConfig(
        store, queue, hardware, hub, accelerator, book, measuring, measured_reads
    )

    # Read once at boot so the pool starts at the settings' numbers.
    initial_concurrency, initial_limits = await read_pool_config()
    settings = get_settings()
    pool = WorkerPool(
        queue,
        concurrency=initial_concurrency,
        capabilities=SystemCapabilities(
            content=store.content,
            library=store.library,
            secrets=download.AdminMasterKey(store.database, master_keys),
            # Under the cache directory: one per job, so a paused download keeps its bytes.
            workspaces=Workspaces(settings.cache_dir / "jobs"),
        ),
        limits=initial_limits,
        read_config=read_pool_config,
        ledger=book,
        # A press for turbo mode or eco mode takes effect now, not at the next reconfigure.
        woken_by=(attention.ATTENTION.listen,),
        shutdown_grace=STOP_GRACE_SECONDS,
        in_hand_at=store.database.path.parent / IN_HAND_FILENAME,
        storages_of=storages_of_assets(
            store.content.locations_of, store.library.roots, store.content.with_a_local_copy
        ),
    )
    read_pool_config.minute_so_far = pool.minute.so_far
    device_load.READER.tasks_running = pool.running_now
    # The pause as the library was left, held before the screens can ask.
    await pool.read_pause()
    provide(app, wiring.QUEUE, queue)
    provide(app, wiring.POOL, pool)
    provide(app, wiring.QUEUE_GLANCE, media_jobs.glances_of(app))
    return pool
