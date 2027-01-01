# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager, suppress
from dataclasses import dataclass
from functools import partial
from typing import Any

from fastapi import FastAPI

import sift
from sift import client
from sift.kernel import changes, landing, lanes, listener, log_settings, measured, media, wiring
from sift.kernel.changes import ChangeBus
from sift.kernel.config import (
    RETIRED_VARIABLES,
    Settings,
    ensure_directories,
    get_settings,
    retired_variables_in_use,
)
from sift.kernel.content.backlog import stop_builds
from sift.kernel.db import DatabaseError, keep_the_log_folded, keep_the_statistics_current
from sift.kernel.db_repair_run import REPAIR, RepairRun
from sift.kernel.diagnostics import boot_set_aside
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobQueue, WorkerPool
from sift.kernel.jobs.clock import TaskClock
from sift.kernel.jobs.clock import install as install_task_clock
from sift.kernel.jobs.room import RoomOnDisk
from sift.kernel.log import (
    LOG_FILENAME,
    apply_log_preferences,
    configure_logging,
    get_logger,
    set_stage_sink,
)
from sift.kernel.public_net import TOOL_PROXY
from sift.kernel.sizes import GIGABYTE
from sift.kernel.threads import close_serving_pool, close_shared_pool
from sift.kernel.wiring import part_of_app, provide
from sift.slices import (
    auth,
    importing,
    insights,
    library_roots,
    loops,
    organize,
    performance,
    photo_sets,
    player,
    semantic,
    settings_hub,
    tasks,
    workbench,
)
from sift.slices.diagnosis import RECORDER
from sift.slices.importing.router import refused_by_product
from sift.slices.media_jobs.router import say_while_running
from sift.slices.semantic.kept_files import prints_kept_for
from sift.wiring.backups import build_backup, build_libraries
from sift.wiring.built import Diagnostics, Downloads, Storage, Understanding
from sift.wiring.catalog import build_catalog, build_loops, build_merges
from sift.wiring.catch_up import catch_up
from sift.wiring.diagnostics import open_the_lanes, start_diagnostics
from sift.wiring.downloads import build_download_handlers, build_downloads
from sift.wiring.file_actions import build_file_actions
from sift.wiring.imports import build_imports
from sift.wiring.machine import (
    build_benchmark,
    build_machine,
    build_self_test,
    probe_again,
    settle_automatic,
)
from sift.wiring.playback import build_playback
from sift.wiring.preferences import build_preferences
from sift.wiring.products import build_products
from sift.wiring.reactions import build_settings_reactions
from sift.wiring.searching import build_search
from sift.wiring.selecting import build_selections
from sift.wiring.sign_in import build_auth, hasher_for, open_front_door
from sift.wiring.staging import build_capture
from sift.wiring.storage import build_storage, open_the_queue
from sift.wiring.swapping import build_swap
from sift.wiring.tasks import build_tasks
from sift.wiring.understanding import build_understanding
from sift.wiring.watching import start_watching
from sift.wiring.work_ahead import build_work_ahead
from sift.wiring.workers import build_workers, close_the_last_runs, keep_the_open_runs

log = get_logger(__name__)


SETTINGS_APPLY_SECONDS = 3.0

FIRST_SCREEN_SECONDS = 5.0
_FIRST_SCREEN_BEAT = 0.05

STOP_ASKED = threading.Event()


@contextmanager
def _step(name: str) -> Iterator[None]:
    began = time.perf_counter()
    yield
    log.info("boot.step", step=name, ms=round((time.perf_counter() - began) * 1000))


async def first_screen_or(
    bus: ChangeBus, limit: float, *, beat: float = _FIRST_SCREEN_BEAT
) -> bool:
    deadline = time.monotonic() + limit
    while bus.open_connections() == 0:
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        await asyncio.sleep(min(beat, left))
    return True


async def keep_the_settings_applied(
    get_app: Callable[[str], Awaitable[Any]],
    segment_cache: player.SegmentCache,
    stop: asyncio.Event,
    *,
    backups: int = 5,
    interval: float = SETTINGS_APPLY_SECONDS,
) -> None:
    while not stop.is_set():
        with suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=interval)
        if stop.is_set():
            return
        try:
            gigabytes = int(await get_app(player.CACHE_MAX_GB_KEY))
            if segment_cache.resize(gigabytes * GIGABYTE):
                log.info("player.cache.resized", gigabytes=gigabytes)
            apply_log_preferences(
                detailed=log_settings.detailed_from(await get_app(log_settings.DETAIL_KEY)),
                per_file_bytes=log_settings.per_file_bytes(
                    log_settings.keep_bytes_from(await get_app(log_settings.KEEP_MB_KEY)),
                    backups,
                ),
                hide_personal=log_settings.hide_personal_from(
                    await get_app(log_settings.HIDE_PERSONAL_KEY)
                ),
            )
        except (OSError, ValueError, TypeError, sqlite3.Error, DatabaseError):
            log.warning("settings.apply_failed", exc_info=True)


def _quieten_a_reset_at_teardown() -> None:
    # quirk: Windows often ends an ordinary connection with a reset while it is being closed
    ordinary = "_call_connection_lost"

    def handler(loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        failure = context.get("exception")
        if isinstance(failure, ConnectionResetError) and ordinary in context.get("message", ""):
            return
        if listener.accept_failed(loop, context):
            return
        loop.default_exception_handler(context)

    asyncio.get_running_loop().set_exception_handler(handler)


async def _end_loop(stop: asyncio.Event, task: asyncio.Task[Any], *, cancel: bool = True) -> None:
    stop.set()
    if cancel:
        task.cancel()
    with suppress(asyncio.CancelledError):
        await task


async def _stop_the_watches(watches: Diagnostics) -> None:
    await watches.watchdog.stop()
    await watches.threads.stop()
    await watches.reads.stop()
    await watches.backlog.stop()


def _let_go_of_the_process_wide_parts() -> None:
    close_serving_pool()
    close_shared_pool()
    TOOL_PROXY.close()
    lanes.install(None)
    landing.install(None)
    measured.install({})
    set_stage_sink(None)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with AsyncExitStack() as teardown:
        await start_up(app, teardown)
        with boot_set_aside():
            yield
        log.info("boot.shutdown")


@dataclass(frozen=True)
class _Built:
    queue: JobQueue
    marks: loops.LoopService
    master_keys: auth.MasterKeyStore
    hub: settings_hub.SettingsService
    downloads: Downloads
    segment_cache: player.SegmentCache
    understanding: Understanding


async def _ground(
    app: FastAPI, teardown: AsyncExitStack
) -> tuple[Settings, HardwareReport, media.Accelerator, Storage, auth.Hasher]:
    settings: Settings = get_settings()
    configure_logging(
        settings.log_level,
        redact_personal=not settings.log_unredacted,
        log_file=settings.data_dir / LOG_FILENAME,
        max_bytes=settings.log_max_bytes,
        backups=settings.log_backups,
    )
    _quieten_a_reset_at_teardown()
    ensure_directories(settings)
    provide(app, wiring.SETTINGS, settings)

    hardware = await build_machine(app, settings)
    hasher = hasher_for(hardware)
    accelerator = media.Accelerator(hardware)
    provide(app, wiring.ACCELERATOR, accelerator)
    store = await build_storage(app, settings, hardware, teardown)
    teardown.push_async_callback(stop_builds)
    return settings, hardware, accelerator, store, hasher


async def _build_features(
    app: FastAPI,
    teardown: AsyncExitStack,
    settings: Settings,
    hardware: HardwareReport,
    accelerator: media.Accelerator,
    store: Storage,
) -> _Built:
    landing.install(store.database)
    library_service = build_catalog(app, store)
    queue = await open_the_queue(store)
    queue.switchboard.declare_room(RoomOnDisk((settings.data_dir, settings.cache_dir)).has_room)
    marks = build_loops(app, store, queue)

    master_keys = auth.MasterKeyStore()

    hub = build_preferences(app, store, settings.release_feed_url)
    provide(app, importing.ROOT_PREFS, importing.RootPreferences(store.database))
    downloads = build_downloads(app, store, queue, master_keys)
    teardown.push_async_callback(downloads.tunnels.stop_all)
    await downloads.tunnels.check_client()
    build_imports(app, settings, hardware, store, library_service, hub, queue, accelerator)
    build_download_handlers(app, settings, store, downloads, hub)
    segment_cache = build_playback(app, settings, hardware, queue, accelerator)
    workbench_store = workbench.Store(store.database)
    provide(app, wiring.RECORDER, workbench_store)
    build_file_actions(app, settings, store, queue, hub, workbench_store)
    await build_merges(app, store, queue)
    build_self_test(app, settings, hardware, store, hub)
    await settle_automatic(app, hardware, store, hub)
    understanding = build_understanding(app, settings, hardware, store, hub, workbench_store, queue)
    build_benchmark(app, store, queue, hub, understanding.workbench)
    for receipts in (organize.BatchRenameReceipts, organize.MoveReceipts):
        understanding.workbench.register_reverser(
            receipts(
                wiring.part_of_app(app, organize.ORGANIZER),
                touched=wiring.part_of_app(app, wiring.REINDEXER).touched_many,
            )
        )
    products = build_products(app, settings, hardware, store, hub, queue, understanding)
    wiring.part_of_app(app, organize.MOVER).finished = importing.FinishedFiles(
        products, wiring.part_of_app(app, importing.SERVICE), store.content
    )
    build_work_ahead(app, store, queue, products, understanding)
    provide(app, wiring.REFUSED, partial(refused_by_product, store.access, store.content, products))
    await build_search(app, store, queue)
    build_selections(app, store, queue)
    return _Built(queue, marks, master_keys, hub, downloads, segment_cache, understanding)


async def _before_the_workers(
    app: FastAPI,
    teardown: AsyncExitStack,
    settings: Settings,
    hardware: HardwareReport,
    accelerator: media.Accelerator,
    store: Storage,
    built: _Built,
    hasher: auth.Hasher,
) -> tuple[WorkerPool, tasks.TasksService, TaskClock]:
    open_the_lanes(app)
    pool = await build_workers(
        app, store, built.queue, hardware, built.hub, built.master_keys, accelerator
    )
    await build_backup(app, settings, store, built.hub, pool, built.queue)
    await build_libraries(app, settings, store)
    build_capture(app, settings, store, built.queue)
    build_auth(
        app,
        settings,
        hardware,
        store,
        built.queue,
        built.hub,
        built.master_keys,
        built.downloads.tunnels,
        hasher=hasher,
    )
    await open_front_door(app, built.hub)
    task_service, task_clock = await build_tasks(app, store, built.queue, built.hub)
    teardown.callback(install_task_clock, None)
    await close_the_last_runs(app, store, built.queue)
    await build_swap(
        app, settings, store, built.queue, built.hub, built.downloads, built.understanding
    )
    return pool, task_service, task_clock


async def _after_the_workers(
    app: FastAPI,
    teardown: AsyncExitStack,
    store: Storage,
    built: _Built,
    task_service: tasks.TasksService,
    task_clock: TaskClock,
) -> None:
    watcher = await start_watching(app, store, built.queue, built.hub)
    teardown.push_async_callback(watcher.stop)
    build_settings_reactions(app, built.queue, built.hub, watcher, built.understanding, task_clock)
    staying_awake = asyncio.Event()
    staying_awake_task = asyncio.create_task(
        task_service.keep_awake(staying_awake), name="tasks.keep_awake"
    )
    teardown.push_async_callback(_end_loop, staying_awake, staying_awake_task, cancel=False)
    quiet_stop = asyncio.Event()
    quiet_task = asyncio.create_task(
        wiring.part_of_app(app, performance.WHEN_QUIET).keep_looking(quiet_stop),
        name="performance.when_quiet",
    )
    teardown.push_async_callback(_end_loop, quiet_stop, quiet_task)
    settle_stop = asyncio.Event()
    settle_task = asyncio.create_task(
        wiring.part_of_app(app, organize.MOVER).keep_going(settle_stop),
        name="organize.keep_going",
    )
    teardown.push_async_callback(_end_loop, settle_stop, settle_task)
    _say_the_time_left(app, teardown, built.queue)
    watches = start_diagnostics(app, store.database)
    teardown.push_async_callback(_stop_the_watches, watches)
    teardown.push_async_callback(RECORDER.abandon)


def _say_the_time_left(app: FastAPI, teardown: AsyncExitStack, queue: JobQueue) -> None:
    saying = asyncio.Event()
    saying_task = asyncio.create_task(
        say_while_running(
            queue,
            wiring.part_of_app(app, wiring.WORK_AHEAD),
            wiring.part_of_app(app, wiring.LEDGER),
            wiring.part_of_app(app, wiring.POOL),
            wiring.part_of_app(app, wiring.LIBRARY),
            saying,
        ),
        name="jobs.say_time_left",
    )
    teardown.push_async_callback(_end_loop, saying, saying_task)


def _listen_for_changes(app: FastAPI, teardown: AsyncExitStack) -> None:
    bus = ChangeBus()
    provide(app, wiring.CHANGES, bus)
    changes.listens(bus)
    teardown.callback(changes.listens, None)


def _keep_the_database(teardown: AsyncExitStack, store: Storage) -> None:
    folding = asyncio.Event()
    folding_task = asyncio.create_task(
        keep_the_log_folded(store.database, folding), name="db.log_keeper"
    )
    teardown.push_async_callback(_end_loop, folding, folding_task)
    statistics_stop = asyncio.Event()
    statistics_task = asyncio.create_task(
        keep_the_statistics_current(store.database, statistics_stop), name="db.statistics_keeper"
    )
    teardown.push_async_callback(_end_loop, statistics_stop, statistics_task)


def _keep_the_days_added_up(teardown: AsyncExitStack, store: Storage, queue: JobQueue) -> None:
    insights_stop = asyncio.Event()
    insights_task = asyncio.create_task(
        insights.keep_the_days_added_up(
            store.database,
            insights_stop,
            somebody_waiting=queue.somebody_waiting,
            after_day=(
                lambda user_id, _day: insights.recaps.make_due(
                    store.database, user_id, insights.store.local_today(), content=store.content
                ),
                lambda user_id, day: insights.path.make_due(
                    store.database, user_id, day, content=store.content
                ),
            ),
        ),
        name="insights.rollup",
    )
    teardown.push_async_callback(_end_loop, insights_stop, insights_task)


def _keep_the_settings(teardown: AsyncExitStack, settings: Settings, built: _Built) -> None:
    settling = asyncio.Event()
    settling_task = asyncio.create_task(
        keep_the_settings_applied(
            built.hub.get_app, built.segment_cache, settling, backups=settings.log_backups
        ),
        name="settings.applier",
    )
    teardown.push_async_callback(_end_loop, settling, settling_task)


async def start_up(app: FastAPI, teardown: AsyncExitStack) -> None:
    teardown.callback(_let_go_of_the_process_wide_parts)
    listing = asyncio.create_task(client.files(), name="client.files")
    teardown.push_async_callback(_end_task, listing)
    with _step("ground"):
        settings, hardware, accelerator, store, hasher = await _ground(app, teardown)
    with _step("features"):
        built = await _build_features(app, teardown, settings, hardware, accelerator, store)
    with _step("services"):
        pool, task_service, task_clock = await _before_the_workers(
            app, teardown, settings, hardware, accelerator, store, built, hasher
        )
    teardown.push_async_callback(media.end_kept_decoders)
    teardown.push_async_callback(keep_the_open_runs, app, store, built.queue)
    teardown.push_async_callback(pool.stop)
    teardown.push_async_callback(part_of_app(app, library_roots.SERVICE).stop_checks)
    repair = RepairRun(store.database, stop_work=pool.stop)
    provide(app, REPAIR, repair)
    teardown.push_async_callback(repair.wait)
    with _step("watching"):
        await _after_the_workers(app, teardown, store, built, task_service, task_clock)
    _listen_for_changes(app, teardown)
    log.info(
        "numeric.threads.pinned",
        libraries=len(sift.NUMERIC_THREAD_LIMITS),
        replaced=sorted(sift.NUMERIC_THREADS_REPLACED),
    )
    _keep_the_database(teardown, store)
    if not store.database.damage.writing_stopped:
        _keep_the_days_added_up(teardown, store, built.queue)
    _keep_the_settings(teardown, settings, built)
    for name in retired_variables_in_use():
        log.warning("config.retired", variable=name, why=RETIRED_VARIABLES[name])
    await listing
    log.info("boot.ready", port=settings.port)
    counting = asyncio.create_task(
        store.database.refresh_owed_statistics(), name="db.statistics_owed"
    )
    teardown.push_async_callback(_end_task, counting)
    resuming = asyncio.create_task(
        _after_ready(
            app,
            settings,
            hardware,
            store,
            built,
            pool,
            hold=FIRST_SCREEN_SECONDS if settings.stop_on_stdin_eof else 0.0,
        ),
        name="boot.after_ready",
    )
    teardown.push_async_callback(_end_task, resuming)


async def _end_task(task: asyncio.Task[Any]) -> None:
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


async def _after_ready(
    app: FastAPI,
    settings: Settings,
    hardware: HardwareReport,
    store: Storage,
    built: _Built,
    pool: WorkerPool,
    *,
    hold: float,
) -> None:
    from sift.slices.importing.parked import ParkedFiles

    ready = time.monotonic()
    await store.database.checked()
    if store.database.damage.writing_stopped:
        log.error("boot.read_only", reason="damaged")
        return
    await built.queue.tell_settled_at_start()
    try:
        with _step("catch_up"):
            await catch_up(
                store.content,
                built.queue,
                built.marks,
                built.downloads.service,
                built.hub,
                settings.data_dir,
                built.understanding.faces,
                wiring.part_of_app(app, player.SEGMENT_CACHE),
                wiring.part_of_app(app, photo_sets.SERVICE),
                wiring.part_of_app(app, semantic.WHOLE_PICTURE),
                built.understanding.semantic,
                wiring.part_of_app(app, photo_sets.FILLING),
                ParkedFiles(
                    wiring.part_of_app(app, importing.PRODUCTS),
                    wiring.part_of_app(app, importing.SERVICE),
                    store.content,
                ),
                older_files=True,
            )
    except Exception:
        log.exception("boot.catch_up_failed")
    drawn = False
    left = hold - (time.monotonic() - ready)
    if left > 0:
        drawn = await first_screen_or(wiring.part_of_app(app, wiring.CHANGES), left)
    if STOP_ASKED.is_set():
        log.info("jobs.not_resumed", reason="stopping")
        return
    await pool.start()
    log.info(
        "jobs.resumed",
        after_ready_ms=round((time.monotonic() - ready) * 1000),
        first_screen=drawn,
    )
    prints_kept_for(store.database).start(store.database)
    try:
        await wiring.part_of_app(app, semantic.SERVICE).start_copies()
    except Exception:
        log.exception("semantic.kept.not_started")
    try:
        await probe_again(settings, hardware)
    except Exception:
        log.exception("hardware.reprobe_failed")
