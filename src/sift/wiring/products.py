# SPDX-License-Identifier: AGPL-3.0-or-later
"""The products a Build can make, and the music feature that is one of them."""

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
    """Whether a press of this work would make it: the feature and the picture switched on."""

    def __call__(self, job_type: str, asset_id: str | None = None) -> Awaitable[bool]: ...


async def _music_waiting(service: music.MusicService, viewer: Viewer) -> int:
    """How many files this user can see that still want an audio fingerprint.

    The scoped count. A card that stated the library's own total would publish, in the
    difference, how much this user is not being shown. That is the rule for every card on this
    board.
    """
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

    # One product per picture, so the Generate row can say how many of each are missing and a
    # person can ask for the still alone. The three on one task still read the file once.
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
                # A press on a file that has this picture makes it again: `build_picture` honours
                # the key. See `Product.again`.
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
            # `fingerprint_one` measures the file every time it is asked.
            again=True,
            # What reads the fingerprints, asked for once a run's files stop landing: the same
            # three the fingerprint chain asks for after its last page.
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
            # A press on a finished scan looks at it again from the first moment; one on a pass
            # the time limit cut short reads on from where it stopped (see
            # `FaceService._resume_point`). Either way the press looks again.
            again=True,
            # The device AND the chosen models: a press with the models missing would start a pass
            # whose every file waited on a download nobody asked for. See `cannot_scan`.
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
        # A deleted file cannot reach its own descriptions (they live in a table that takes
        # no foreign key), so each run of the Build drops them first.
        before_run=meaning.prune_index,
        governed_by=semantic.SEMANTIC_DESCRIBE,
        never_made=meaning.never_described(),
        doing="Describing",
        # A file described since it was last read is not described again (`describe_asset`),
        # so a press offers it only where the description is missing or out of date.
        again=False,
        cannot_run=partial(meaning_cannot_run, meaning),
    )
    products.register(product)
    # A switch to new models describes the files a run by hand would.
    meaning.follow_folders(partial(products.within, product))


def _register_watermarks(products: importing.ProductRegistry, app: FastAPI, wanted: Wanted) -> None:
    async def marks_switched_on() -> bool:
        return await wanted(watermarks.WATERMARK_READ)

    # The third identification pass. "Identify now" runs what the stage's switches say, and the
    # watermark switch sits among them (`IDENTIFY_KEYS` on the client, `generate_keys` in
    # `build_imports`), so the button's own sentence, "for each thing switched on above", needs a
    # product behind it. `switched_on` is the import policy's answer, not a second one: a folder
    # can already say no to this read, and the Build must honour that the same way a file arriving
    # does.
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
        # `read_asset` reads the file every time it is asked.
        again=True,
        cannot_run=partial(marks_cannot_run, marks_service),
        # Its one frame, the two crops cut by a graph of its own, which a task's one decode
        # carries as it carries the faces' and meaning's moments.
        frames=marks_frame_requests,
    )
    products.register(product)
    # Settings' count of what is left asks the folders as the pass does.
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
    # WHAT A FILE'S SONG IS CALLED, once its pairs settle: the name spreads through the group that
    # shares the song (one undoable receipt per file), and a file still without one is looked up on
    # AcoustID by the lookup's own task, where an admin allowed it. The lookup goes out through the guarded connector and
    # the downloads' own tunnel resolver, as a stash-box does, so a tunnel id means one thing to
    # both. See `slices/music/names.py` and `slices/music/lookup.py`.
    song_names_store = music.NameStore(store.database)
    acoustid = music.AcoustIDClient(
        guarded_session, through=wiring.part_of_app(app, EGRESS).through
    )
    # One starter for both ways a file comes to be asked about: its pairing settling, where the
    # lookup task's own When starts it, and a press of that task (`build_tasks`).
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
    # The shared names' receipts, taken back from a file's History. A reverser with no card.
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
    # WHAT SONG IS IN A FILE. Built here because this is the only place that has all four of the
    # things it needs: the switches the import policy answers, the content store the count spans,
    # the board the card sits on, and the ledger the card's price is read from.
    #
    # THE SERVICE IS HANDED THE PRESS'S ANSWER (`wanted`), because every one of its questions is
    # asked for a press: the Build's count and page, a file's Run task, the card's count and the
    # job those start. The music task is "Only when you press Run now" out of the box, and asked the
    # arrival way every one of those would answer off: the Build would count nothing, the card
    # would never appear and a pressed job would return without reading. The scan's follow-on reaches the same
    # job and is kept from reading by `CLAIM_ONLY`, not by the switch.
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
    # And the arrival's own question for the read taken at staging, asked of the folder the file is
    # going INTO: see `slices/music/landing.py`. Installed rather than passed for the reason
    # written there.
    music.install_gate(policy.allows_for_root)

    async def music_on_arrival() -> bool:
        """Whether the library starts this on its own: what the Build sheet ticks the row from.
        The one question here that is the arrival's rather than a press's: see above."""
        return await policy.allows(music.AUDIO_FINGERPRINT, None)

    products.register(
        importing.Product(
            key=music.PRODUCT,
            # GENERATE, while the JOB is in the Fingerprint family, and the two are different
            # questions: a family is what somebody watches on the Activity screen and a product is
            # which of the two runs makes it. The stash-box fingerprints are split the same way.
            family=Family.GENERATE,
            label="Music fingerprints",
            help="Used to identify the Song in a file.",
            switched_on=music_on_arrival,
            lack=music_service.lack,
            lacking_among=music_service.lacking_among,
            build=partial(music.fingerprint_one, service=music_service, settings=settings),
            # No frames: this reads the sound and never a picture, so there is no moment for the
            # kernel's one-decode reader to prepare.
            before_run=music_service.before_run,
            governed_by=music.AUDIO_FINGERPRINT,
            never_made=music_service.never_fingerprinted(),
            doing="Generating a music fingerprint for",
            # A file that has its sound fingerprint is not read again (`MusicService.fingerprint`).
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

    # The self-test's runner answers two questions for the Build: has this machine been measured,
    # and what are its rates for reading a file at a path. The one-pass reader turns the second
    # into one decode per file where that is the cheaper shape.
    machine = wiring.part_of_app(app, performance.SELF_TEST_RUNNER)
    return importing.ProductRegistry(
        night_start=night_start,
        quiet_opens=quiet_opens,
        machine=machine,
        measured_by=performance.BENCHMARK,
        # So a folder's own answer for a product's work counts for its files: see
        # `Product.governed_by`, named on each registration below.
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
    """The files a task's When says start by themselves and nothing got to."""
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
    # Models that came by download: what waited for them has files to go to now.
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
    """The products a Build can make, each answered for by the feature that owns the work.

    After the understanding, because three of the products are its passes, and the music feature is
    built here because its only way in is as a product and a card on the same board.
    """
    # THE PRODUCTS A BUILD CAN MAKE, declared where the three features that answer for them meet.
    # Each is four questions (is it wanted, what lacking it looks like, which of these lack it,
    # make it for this file) answered by the feature that owns the work, through the same
    # handlers an arriving file gets and the same switches, so a Build cannot make something the
    # switches refuse or miss something they want.
    policy = wiring.part_of_app(app, importing.SERVICE)
    accelerator = wiring.part_of_app(app, wiring.ACCELERATOR)

    # WHAT A PRODUCT READS IS THE PRESS'S ANSWER. A product is made by a Build, a Run now or a
    # file's Run task, every one of them somebody pressing, so it is asked whether the WHAT is on
    # (the feature, the picture) and never whether the task starts on its own. Asked the arrival
    # way, "Generate thumbnails automatically" off would refuse a press of Generate and draw every
    # picture on the Build sheet as off with nothing to make.
    async def wanted(job_type: str, asset_id: str | None = None) -> bool:
        return await policy.allows(job_type, asset_id, pressed=True)

    products = _registry(app, settings, store, hub)
    _register_pictures(products, app, settings, hardware, store, hub, accelerator, wanted)
    _register_fingerprints(products, settings, store, wanted)
    _register_faces_and_meaning(products, understanding, wanted)
    _register_watermarks(products, app, wanted)
    _register_music(products, app, settings, store, hub, queue, understanding.workbench, wanted)
    # WHAT "Scan now" MEANS FOR ONE FILE: reading it again from disk (how big, how long, what
    # kind), which is the arriving file's own first job. Offered beside the products on a file's
    # "Run task", and nowhere on the Build: nothing lacks it. See `importing.Reading`.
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
    # The pass's run and task, registered once the products they read are there. A file's task
    # decodes a still once for its passes, and a file that just landed is asked for by the import
    # switches (`arriving_products`), the way `build_imports` hands its task out.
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
