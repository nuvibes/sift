# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping
from contextlib import suppress
from functools import partial

from fastapi import FastAPI

from sift.kernel import wiring
from sift.kernel.access import Viewer
from sift.kernel.db_damage import LibraryDamaged
from sift.kernel.jobs import JobQueue
from sift.kernel.jobs.clock import TaskClock
from sift.kernel.jobs.clock import install as install_task_clock
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.quiet_hours import WHEN_PRESS
from sift.kernel.jobs.schedules import registered_schedules, retire_into_whens, when_key
from sift.kernel.jobs.switchboard import Switch
from sift.kernel.wiring import provide
from sift.slices import (
    dedup,
    faces,
    importing,
    library_roots,
    media_jobs,
    music,
    performance,
    semantic,
    settings_hub,
    stash_boxes,
    suggestions,
    tasks,
    update_notify,
    watermarks,
)
from sift.slices.importing.products import count_lacking, lacking_files_page, lacking_on_page
from sift.wiring.built import Storage
from sift.wiring.dry_runs import dry_run_planners

NAMED = 10

DRY_RUN_TITLE = "Dry run"


_BY_HAND = "This doesn't affect tasks you start yourself, which include every folder."


def retire_the_switches_into_whens() -> None:
    retire_into_whens(importing.SCAN_KEY, ("scan",), why="Scan's When")
    retire_into_whens(
        importing.GENERATE_KEY,
        ("generate",),
        why="Generate's When",
        folder_label="Generate as files are imported",
        folder_help=(
            "Generate thumbnails, previews and fingerprints for files in this folder as you"
            f" import them. {_BY_HAND}"
        ),
    )
    retire_into_whens(
        importing.IDENTIFY_KEY,
        ("faces", "smart-search", "watermarks"),
        why="the Identify group's master, over the three tasks it held",
        folder_label="Identify as files are imported",
        folder_help=(
            "Run facial recognition, Smart Search and watermark recognition on files in this"
            f" folder as you import them. {_BY_HAND}"
        ),
    )
    retire_into_whens(
        performance.SCAN_FACES_ON_IMPORT_KEY,
        ("faces",),
        why="recognition's When",
        folder_label="Identify faces as files are imported",
        folder_help=_BY_HAND,
    )
    retire_into_whens(
        semantic.DESCRIBE_ON_IMPORT_KEY,
        ("smart-search",),
        why="Smart Search's When",
        folder_label="Process files for Smart Search as they're imported",
        folder_help=_BY_HAND,
    )
    retire_into_whens(
        watermarks.READ_ON_IMPORT_KEY,
        ("watermarks",),
        why="the watermarks' When",
        folder_label="Recognize watermarks as files are imported",
        folder_help=_BY_HAND,
    )
    retire_into_whens(
        music.FINGERPRINT_KEY,
        ("music",),
        why="the music fingerprints' When",
        folder_label="Fingerprint music as files are imported",
        folder_help=(
            "Create a music fingerprint for each file in this folder when Generate runs, so"
            " Sift can identify its Song."
        ),
    )
    retire_into_whens(dedup.SCAN_KEY, ("duplicates",), why="the duplicate sweep's When")
    retire_into_whens(suggestions.SCAN_KEY, ("suggestions",), why="the folder suggestions' When")
    retire_into_whens(stash_boxes.ASK_NEW_FILES_KEY, ("enrichment",), why="the lookups' When")
    retire_into_whens(update_notify.ENABLED_KEY, ("update-check",), why="the update check's When")


TASK_ORDER: tuple[str, ...] = (
    "scan",
    "generate",
    "identify",
    "faces",
    "smart-search",
    "watermarks",
    "music",
    "music-lookup",
    "duplicates",
    "suggestions",
    "enrichment",
    "backup",
    "quarantine-prune",
    "unplayed-copies",
    "search-records-prune",
    "messages-prune",
    "selections-prune",
    "face-subscriptions",
    "update-check",
)


IDENTIFY_PRODUCTS: tuple[str, ...] = (faces.PRODUCT, "meaning", "watermarks")


def rows_products(task_products: Mapping[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
    return {**task_products, "identify": IDENTIFY_PRODUCTS}


async def starts_on_its_own(hub: settings_hub.SettingsService, task_id: str) -> bool:
    return str(await hub.get_app(when_key(task_id))) != WHEN_PRESS


async def check_for_an_update_at_start(clock: TaskClock) -> None:
    await clock.ensure("update-check", since=0, move=True)


def _governs(queue: JobQueue, hub: settings_hub.SettingsService) -> dict[str, tuple[str, ...]]:
    governs: dict[str, tuple[str, ...]] = {
        "scan": (library_roots.SCAN, library_roots.RECONCILE),
        "generate": (
            media_jobs.PREVIEW,
            media_jobs.SPRITE,
            media_jobs.FINGERPRINT_FOR_STASH_BOXES,
            media_jobs.FINGERPRINT_FILE,
            media_jobs.REMUX,
        ),
        "enrichment": (stash_boxes.STASH_SCAN,),
        "smart-search": (semantic.SEMANTIC_SWITCH, semantic.SEMANTIC_DESCRIBE_BESIDE),
        "faces": (faces.FACE_SUBSCRIPTION_CHECK,),
        music.LOOKUP_TASK: (music.MUSIC_LOOKUP,),
    }
    queue.switchboard.declare(
        Switch(
            key=when_key(music.LOOKUP_TASK),
            refusal="Name Songs with AcoustID only runs when you start it.",
            on=partial(starts_on_its_own, hub, music.LOOKUP_TASK),
        ),
        music.MUSIC_LOOKUP,
    )
    return governs


class _Builds:
    def __init__(
        self, products: importing.ProductRegistry, store: Storage, queue: JobQueue
    ) -> None:
        self._products = products
        self._store = store
        self._queue = queue

    @staticmethod
    def chosen(keys: tuple[str, ...], only: tasks.Selection) -> list[str]:
        return [key for key in keys if only.parts is None or key in only.parts]

    async def ready(self, keys: list[str]) -> tuple[list[str], list[str]]:
        runnable: list[str] = []
        refusals: list[str] = []
        for key in keys:
            product = self._products.get(key)
            if product is None:
                continue
            refused = await product.cannot_run() if product.cannot_run is not None else None
            if refused is None:
                runnable.append(key)
            else:
                refusals.append(refused)
        return runnable, refusals

    def by_products(self, *keys: str) -> tasks.Starter:

        async def start(
            at: str, viewer: Viewer, only: tasks.Selection = tasks.EVERYTHING
        ) -> list[str]:
            runnable, refusals = await self.ready(self.chosen(keys, only))
            if not runnable and refusals:
                raise tasks.TaskRefused(refusals[0])
            _files, ids = await importing.start_runs(
                runnable,
                content=self._store.content,
                products=self._products,
                queue=self._queue,
                requested_by=viewer.id,
                at=at,
                roots=only.locations,
            )
            return ids

        return start

    async def first_lacking(
        self, keys: list[str], files: int, viewer: Viewer, roots: tuple[str, ...] | None
    ) -> tuple[str, ...]:
        store = self._store
        names: list[str] = []
        met = 0
        after = None
        while len(names) < NAMED and met < files:
            walked = await lacking_files_page(
                self._products, keys, store.content, after=after, roots=roots
            )
            lacking = await lacking_on_page(self._products, keys, walked.ids, store.content)
            wanted = [one for one in walked.ids if lacking.by_file.get(one)]
            met += len(wanted)
            seen = await store.access.visible_of(viewer, wanted)
            places = await store.content.locations_of([one for one in wanted if one in seen])
            for asset_id in wanted:
                if asset_id in places and len(names) < NAMED:
                    names.append(places[asset_id][0].filename)
            if walked.done:
                break
            after = walked.last
        return tuple(names)

    def plan_of(self, *keys: str) -> tasks.Planner:
        products = self._products

        async def plan(only: tasks.Selection, viewer: Viewer) -> tasks.Plan:
            runnable, refusals = await self.ready(self.chosen(keys, only))
            counted = await count_lacking(
                products, self._store.content, runnable, runnable, roots=only.locations
            )
            lines = tuple(
                tasks.PlanLine(label=found.label, count=counted.each.get(key, 0))
                for key in runnable
                if (found := products.get(key)) is not None
            )
            names = (
                await self.first_lacking(runnable, counted.files, viewer, only.locations)
                if counted.files
                else ()
            )
            return tasks.Plan(
                files=counted.files, lines=lines, names=names, refusals=tuple(refusals)
            )

        return plan


def _carrying_on(app: FastAPI, queue: JobQueue, build: tasks.Starter) -> tasks.Starter:

    async def start(at: str, viewer: Viewer, only: tasks.Selection = tasks.EVERYTHING) -> list[str]:
        meaning = wiring.part_of_app(app, semantic.SERVICE)
        ids = await build(at, viewer, only)
        return [*ids, *await semantic.carry_on(queue, meaning, requested_by=viewer.id, at=at)]

    return start


def _library_starters(
    app: FastAPI, queue: JobQueue, hub: settings_hub.SettingsService
) -> dict[str, tasks.Starter]:
    async def scan_folders(
        at: str, viewer: Viewer, only: tasks.Selection = tasks.EVERYTHING
    ) -> list[str]:
        return [
            await queue.enqueue(
                library_roots.SCAN,
                {"root_id": root_id, "scan_only": True},
                dedupe=True,
                requested_by=viewer.id,
                at=at,
            )
            for root_id in only.locations or ()
        ]

    async def enrich(
        at: str, viewer: Viewer, _only: tasks.Selection = tasks.EVERYTHING
    ) -> list[str]:
        if not await hub.get_app(stash_boxes.SCAN_KEY):
            raise tasks.TaskRefused(stash_boxes.ENRICHING_OFF)
        box = await stash_boxes.box_for(hub, None)
        nobody = await wiring.part_of_app(app, stash_boxes.SERVICE).cannot_ask(box)
        if nobody is not None:
            raise tasks.TaskRefused(nobody)
        return [
            await queue.enqueue(
                stash_boxes.STASH_SWEEP,
                {
                    "viewer": viewer.id,
                    "offset": 0,
                    "queued": 0,
                    "box": box,
                    "apply": True,
                },
                requested_by=viewer.id,
                at=at,
            )
        ]

    async def look_up_songs(
        at: str, viewer: Viewer, _only: tasks.Selection = tasks.EVERYTHING
    ) -> list[str]:
        try:
            walk = await wiring.part_of_app(app, music.LOOKUP_STARTER).start_catch_up(
                at=at,
                requested_by=viewer.id,
            )
        except music.LookupNotReady as refused:
            raise tasks.TaskRefused(str(refused)) from refused
        return [] if walk is None else [walk]

    return {
        "enrichment": enrich,
        music.LOOKUP_TASK: look_up_songs,
        "scan": scan_folders,
    }


def task_products_of(products: importing.ProductRegistry) -> dict[str, tuple[str, ...]]:
    return {
        "generate": tuple(
            one.key
            for one in products
            if one.family is Family.GENERATE and one.key != music.PRODUCT
        ),
        "faces": (faces.PRODUCT,),
        "smart-search": ("meaning",),
        "watermarks": ("watermarks",),
        "music": (music.PRODUCT,),
    }


def _parts(
    products: importing.ProductRegistry, task_products: dict[str, tuple[str, ...]]
) -> dict[str, tasks.TaskParts]:
    def subtasks(keys: tuple[str, ...]) -> tuple[tasks.TaskPart, ...]:
        return tuple(
            tasks.TaskPart(key=key, label=found.label)
            for key in keys
            if (found := products.get(key)) is not None
        )

    return {
        "scan": tasks.TaskParts(locations=True),
        "generate": tasks.TaskParts(subtasks=subtasks(task_products["generate"]), locations=True),
        "identify": tasks.TaskParts(subtasks=subtasks(IDENTIFY_PRODUCTS), locations=True),
    }


def _tasks_service(
    app: FastAPI,
    store: Storage,
    queue: JobQueue,
    hub: settings_hub.SettingsService,
    governs: dict[str, tuple[str, ...]],
) -> tasks.TasksService:
    products = wiring.part_of_app(app, importing.PRODUCTS)
    builds = _Builds(products, store, queue)
    task_products = task_products_of(products)
    identify_products = IDENTIFY_PRODUCTS
    starters: dict[str, tasks.Starter] = {
        **{task: builds.by_products(*keys) for task, keys in task_products.items()},
        "identify": builds.by_products(*identify_products),
        **_library_starters(app, queue, hub),
    }
    starters["smart-search"] = _carrying_on(app, queue, starters["smart-search"])
    planners: dict[str, tasks.Planner] = {
        **{task: builds.plan_of(*keys) for task, keys in task_products.items()},
        "identify": builds.plan_of(*identify_products),
        **dry_run_planners(app, store, hub),
    }

    async def folders() -> list[tasks.TaskPart]:
        return [
            tasks.TaskPart(key=root.id, label=root.name, path=root.abs_path)
            for root in await store.library.roots()
        ]

    async def viewer_for(user_id: str) -> Viewer | None:
        return await store.access.load_viewer(user_id)

    book = wiring.part_of_app_or_none(app, wiring.LEDGER)
    if book is not None:
        book.learn_tasks(task_products)
    return tasks.TasksService(
        queue=queue,
        read=hub.get_app,
        database=store.database,
        ledger=wiring.part_of_app_or_none(app, wiring.LEDGER),
        governs=governs,
        starters=starters,
        products=rows_products(task_products),
        carriers=tuple(job_type for pair in importing.RUNS.values() for job_type in pair),
        parts=_parts(products, task_products),
        planners=planners,
        folders=folders,
        viewer_for=viewer_for,
        measured=products.machine.answered,
        keep_awake=tasks.KeepAwake(),
        order=TASK_ORDER,
    )


async def build_tasks(
    app: FastAPI,
    store: Storage,
    queue: JobQueue,
    hub: settings_hub.SettingsService,
) -> tuple[tasks.TasksService, TaskClock]:
    update_notify.register_handlers(service=wiring.part_of_app(app, update_notify.SERVICE))

    async def quiet_range() -> tuple[str, str]:
        return str(await hub.get_app(tasks.FROM_KEY)), str(await hub.get_app(tasks.UNTIL_KEY))

    clock = TaskClock(queue, read=hub.get_app, quiet_range=quiet_range)
    install_task_clock(clock)
    service = _tasks_service(app, store, queue, hub, _governs(queue, hub))
    provide(app, tasks.SERVICE, service)
    tasks.register_handlers(service.rehearse)
    queue.switchboard.declare_quiet_hours(service.quiet_hold)

    async def quiet_open() -> bool:
        return (await service.quiet_hours()).open

    store.database.declare_quiet_hours(quiet_open)
    for task in registered_schedules().values():
        if task.records_runs and task.job_type is not None:
            queue.record_runs_of(
                task.job_type,
                task_id=task.id,
                title=task.title,
                pressed_title=task.pressed_title,
                only_what_it_did=task.records_only_what_it_did,
            )
    queue.record_runs_of(tasks.TASK_DRY_RUN, task_id=tasks.TASK_DRY_RUN, title=DRY_RUN_TITLE)
    if not store.database.damage.writing_stopped:
        with suppress(LibraryDamaged):
            await clock.ensure_all()
        if await starts_on_its_own(hub, "update-check"):
            await check_for_an_update_at_start(clock)
    return service, clock
