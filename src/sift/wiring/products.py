# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Awaitable
from functools import partial
from typing import Protocol

from fastapi import FastAPI

from sift.kernel import wiring
from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.content import (
    Lack,
    lacks_fingerprint,
    without_derivative,
    without_fingerprint,
)
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobContext, JobQueue
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.quiet_hours import WHEN_WORK, next_opening
from sift.kernel.jobs.schedules import when_key
from sift.kernel.media import Accelerator
from sift.kernel.ml.pictures import OnePicture
from sift.kernel.tunnels import EGRESS
from sift.kernel.wiring import provide
from sift.kernel.workbench import Workbench
from sift.slices import (
    dedup,
    download,
    faces,
    importing,
    media_jobs,
    music,
    performance,
    semantic,
    settings_hub,
    stash_boxes,
    stash_migration,
    tasks,
    watermarks,
)
from sift.slices.download.sources.net import guarded_session
from sift.slices.media_jobs.shared import with_tools_that_run
from sift.slices.watermarks.frames import frame_requests as marks_frame_requests
from sift.wiring.built import Storage, Understanding
from sift.wiring.imports import arriving_products
from sift.wiring.readiness import marks_cannot_run, meaning_cannot_run
from sift.wiring.tasks import task_products_of


class Wanted(Protocol):
    def __call__(self, job_type: str, asset_id: str | None = None) -> Awaitable[bool]: ...


async def _music_waiting(service: music.MusicService, viewer: Viewer) -> int:
    return await service.waiting_for(viewer.id)


def _register_pictures(
    products: importing.ProductRegistry,
    app: FastAPI,
    settings: Settings,
    hardware: HardwareReport,
    store: Storage,
    hub: settings_hub.SettingsService,
    accelerator: Accelerator,
    wanted: Wanted,
) -> None:
    anywhere = wiring.part_of_app(app, importing.SERVICE).wanted_anywhere

    async def chosen_preview_shape() -> str:
        return str(await hub.get_app(performance.PREVIEW_SHAPE_KEY))

    for picture in media_jobs.PICTURES:
        products.register(
            importing.Product(
                key=picture.key,
                label=picture.label,
                family=Family.GENERATE,
                help=picture.help,
                switched_on=partial(
                    media_jobs.picture_switched_on, picture=picture, allowed=wanted
                ),
                lack=partial(media_jobs.picture_lack, picture=picture, anywhere=anywhere),
                lacking_among=partial(
                    media_jobs.picture_lacking_among,
                    store.content,
                    picture=picture,
                    anywhere=anywhere,
                ),
                build=partial(
                    media_jobs.build_picture,
                    picture=picture,
                    settings=settings,
                    hardware=hardware,
                    allowed=wanted,
                    chosen_shape=chosen_preview_shape,
                    accelerator=accelerator,
                ),
                frames=partial(
                    media_jobs.picture_frames,
                    kind=picture.kind,
                    content=store.content,
                    allowed=wanted,
                ),
                governed_by=picture.job_type,
                never_made=without_derivative(picture.kind),
                doing=f"Creating {picture.label.lower()} for",
                again=True,
            )
        )


def _register_fingerprints(
    products: importing.ProductRegistry, settings: Settings, store: Storage, wanted: Wanted
) -> None:
    async def fingerprints_switched_on() -> bool:
        return await wanted(media_jobs.FINGERPRINT_FILE)

    async def fingerprint_file(context: JobContext) -> None:
        await media_jobs.fingerprint_one(
            store.content, str(context.payload["asset_id"]), settings=settings, has_retries=True
        )

    async def _lacks_fingerprint() -> Lack:
        return lacks_fingerprint()

    products.register(
        importing.Product(
            key="fingerprints",
            family=Family.GENERATE,
            label="Fingerprints",
            help="Used to find duplicates and stash-box matches.",
            switched_on=fingerprints_switched_on,
            lack=_lacks_fingerprint,
            lacking_among=store.content.unfingerprinted_among,
            build=fingerprint_file,
            frames=media_jobs.fingerprint_frames,
            governed_by=media_jobs.FINGERPRINT_FILE,
            never_made=without_fingerprint(),
            made_while_off=True,
            doing="Fingerprinting",
            again=True,
            settles_into=(
                dedup.DEDUP_SCAN,
                stash_boxes.STASH_SWEEP,
                stash_migration.STASH_ARRIVED,
            ),
        )
    )


def _register_faces_and_meaning(
    products: importing.ProductRegistry, understanding: Understanding, wanted: Wanted
) -> None:
    face_service = understanding.faces
    meaning = understanding.semantic

    async def faces_switched_on() -> bool:
        return await wanted(faces.FACE_SCAN)

    async def meaning_switched_on() -> bool:
        return await wanted(semantic.SEMANTIC_DESCRIBE)

    products.register(
        importing.Product(
            key=faces.PRODUCT,
            family=Family.IDENTIFY,
            label="Faces",
            help="The People in each file.",
            switched_on=faces_switched_on,
            lack=face_service.lack,
            lacking_among=face_service.needs_scanning_among,
            build=partial(faces.scan_file, service=face_service),
            frames=face_service.frame_requests,
            governed_by=faces.FACE_SCAN,
            never_made=face_service.never_looked_at(),
            doing="Looking for faces in",
            again=True,
            cannot_run=face_service.cannot_scan,
        )
    )
    product = importing.Product(
        key="meaning",
        family=Family.IDENTIFY,
        label="Smart Search",
        help="What each file shows, for Smart Search.",
        switched_on=meaning_switched_on,
        lack=meaning.lack,
        lacking_among=meaning.waiting_among,
        build=partial(semantic.describe_file, service=meaning),
        frames=semantic.frame_requests,
        # quirk: A SQLite virtual table takes no foreign key, so no delete cascades into it
        before_run=meaning.prune_index,
        governed_by=semantic.SEMANTIC_DESCRIBE,
        never_made=meaning.never_described(),
        doing="Describing",
        again=False,
        cannot_run=partial(meaning_cannot_run, meaning),
    )
    products.register(product)
    meaning.follow_folders(partial(products.within, product))


def _register_watermarks(products: importing.ProductRegistry, app: FastAPI, wanted: Wanted) -> None:
    async def marks_switched_on() -> bool:
        return await wanted(watermarks.WATERMARK_READ)

    marks_service = wiring.part_of_app(app, watermarks.SERVICE)
    product = importing.Product(
        key=watermarks.PRODUCT,
        family=Family.IDENTIFY,
        label="Watermarks",
        help="The Site on a file's watermark.",
        switched_on=marks_switched_on,
        lack=marks_service.lack,
        lacking_among=marks_service.unread_among,
        build=partial(watermarks.read_one, service=marks_service),
        governed_by=watermarks.WATERMARK_READ,
        never_made=marks_service.never_read(),
        doing="Looking for a watermark on",
        again=True,
        cannot_run=partial(marks_cannot_run, marks_service),
        frames=marks_frame_requests,
    )
    products.register(product)
    marks_service.follow_folders(partial(products.within, product))


def _build_song_names(
    app: FastAPI,
    store: Storage,
    hub: settings_hub.SettingsService,
    queue: JobQueue,
    board: Workbench,
    music_store: music.MusicStore,
) -> music.SongNames:
    reindexer = wiring.part_of_app(app, wiring.REINDEXER)
    song_names_store = music.NameStore(store.database)
    acoustid = music.AcoustIDClient(
        guarded_session, through=wiring.part_of_app(app, EGRESS).through
    )
    lookup_starter = music.LookupStarter(song_names_store, hub, enqueue=queue.enqueue)
    song_names = music.SongNames(
        song_names_store,
        group_of=music_store.music_group,
        touched=reindexer.touched_many,
        after_spread=lookup_starter.consider,
    )
    music.register_lookup_handlers(
        music.LookupTask(
            song_names_store,
            hub,
            download.SecretStore(store.database),
            acoustid,
            fingerprint_of=music_store.fingerprint_of,
            spread=song_names.spread,
            touched=reindexer.touched_many,
        ),
        lookup_starter,
    )
    provide(app, music.LOOKUP_STARTER, lookup_starter)
    provide(
        app,
        music.LOOKUP,
        music.LookupSettings(song_names_store, download.SecretStore(store.database), acoustid, hub),
    )
    board.register_reverser(
        music.SharedNameReceipts(song_names_store, touched=reindexer.touched_many)
    )
    return song_names


def _register_music(
    products: importing.ProductRegistry,
    app: FastAPI,
    settings: Settings,
    store: Storage,
    hub: settings_hub.SettingsService,
    queue: JobQueue,
    board: Workbench,
    wanted: Wanted,
) -> None:
    policy = wiring.part_of_app(app, importing.SERVICE)
    music_store = music.MusicStore(store.database)
    song_names = _build_song_names(app, store, hub, queue, board, music_store)
    music_service = music.MusicService(
        store=music_store,
        allowed=wanted,
        job_type=music.AUDIO_FINGERPRINT,
        on_pairs_settled=song_names.on_pairs_settled,
    )
    provide(app, music.SERVICE, music_service)
    music.register_handlers(service=music_service, settings=settings)
    music.install_gate(policy.allows_for_root)

    async def music_on_arrival() -> bool:
        return await policy.allows(music.AUDIO_FINGERPRINT, None)

    products.register(
        importing.Product(
            key=music.PRODUCT,
            family=Family.GENERATE,
            label="Music fingerprints",
            help="Used to identify the Song in a file.",
            switched_on=music_on_arrival,
            lack=music_service.lack,
            lacking_among=music_service.lacking_among,
            build=partial(music.fingerprint_one, service=music_service, settings=settings),
            before_run=music_service.before_run,
            governed_by=music.AUDIO_FINGERPRINT,
            never_made=music_service.never_fingerprinted(),
            doing="Generating a music fingerprint for",
            again=False,
        )
    )
    board.register(
        music.MusicQueue(
            waiting=partial(_music_waiting, music_service),
            any_waiting=music_service.any_waiting,
        )
    )


def _registry(
    app: FastAPI, settings: Settings, store: Storage, hub: settings_hub.SettingsService
) -> importing.ProductRegistry:
    policy = wiring.part_of_app(app, importing.SERVICE)

    async def night_start() -> str:
        return str(await hub.get_app(tasks.FROM_KEY))

    async def quiet_opens() -> int:
        start = str(await hub.get_app(tasks.FROM_KEY))
        end = str(await hub.get_app(tasks.UNTIL_KEY))
        return next_opening(start, end, int(time.time()))

    machine = wiring.part_of_app(app, performance.SELF_TEST_RUNNER)
    return importing.ProductRegistry(
        night_start=night_start,
        quiet_opens=quiet_opens,
        machine=machine,
        measured_by=performance.BENCHMARK,
        policy=policy,
        one_pass=media_jobs.OnePassReader(
            store.content, settings=settings, rates=machine.read_rates
        ),
    )


def _older_files(
    products: importing.ProductRegistry,
    policy: importing.ImportPolicy,
    store: Storage,
    hub: settings_hub.SettingsService,
    queue: JobQueue,
) -> importing.OlderFiles:
    whens = {
        key: when_key(task) for task, keys in task_products_of(products).items() for key in keys
    }

    async def begins(product: str) -> bool:
        return str(await hub.get_app(whens[product])) == WHEN_WORK

    async def folders() -> list[str]:
        return [root.id for root in await store.library.roots()]

    def set_by(product: str) -> set[str]:
        made = products.get(product)
        kind = None if made is None else made.governed_by
        return {whens[product], *(policy.gates.get(kind, ()) if kind else ())}

    async def fetched(_job_id: str) -> None:
        await importing.ask_for_older_files(queue)

    older = importing.OlderFiles(
        products,
        policy,
        store.content,
        queue,
        begins,
        folders,
        importing.CalledOff(store.database),
        set_by,
    )
    importing.register_older_files(older)
    products.pressed = older.pressed
    queue.listen_for_called_off(older.call_off)
    for models in (
        faces.FACE_FETCH_WEIGHTS,
        semantic.SEMANTIC_FETCH_MODELS,
        watermarks.WATERMARK_FETCH_MODELS,
    ):
        queue.listen_for_settled(models, fetched)
    return older


def build_products(
    app: FastAPI,
    settings: Settings,
    hardware: HardwareReport,
    store: Storage,
    hub: settings_hub.SettingsService,
    queue: JobQueue,
    understanding: Understanding,
) -> importing.ProductRegistry:
    policy = wiring.part_of_app(app, importing.SERVICE)
    accelerator = wiring.part_of_app(app, wiring.ACCELERATOR)

    async def wanted(job_type: str, asset_id: str | None = None) -> bool:
        return await policy.allows(job_type, asset_id, pressed=True)

    products = _registry(app, settings, store, hub)
    _register_pictures(products, app, settings, hardware, store, hub, accelerator, wanted)
    _register_fingerprints(products, settings, store, wanted)
    _register_faces_and_meaning(products, understanding, wanted)
    _register_watermarks(products, app, wanted)
    _register_music(products, app, settings, store, hub, queue, understanding.workbench, wanted)
    products.register_reading(
        importing.Reading(
            key="details",
            label="File details",
            help="The file's size, length and format.",
            doing="Reading",
            job_type=media_jobs.PROBE,
        )
    )
    provide(app, importing.PRODUCTS, products)
    importing.register_handlers(
        content=store.content,
        products=products,
        pictures=OnePicture(store.content, settings=settings),
        arriving=partial(arriving_products, policy),
        arrivals_make=partial(arriving_products, policy),
        tools_that_run=partial(with_tools_that_run, settings=settings),
        older=_older_files(products, policy, store, hub, queue),
    )
    return products
