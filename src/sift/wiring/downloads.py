# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path

from fastapi import FastAPI

from sift.composition import LibraryDropFiling, LibraryFiling, LibraryNaming
from sift.kernel import wiring
from sift.kernel.access.creator_studios import account_for
from sift.kernel.config import Settings
from sift.kernel.enrichment import Enricher
from sift.kernel.jobs import JobQueue, hold_on
from sift.kernel.library_write import Room
from sift.kernel.ml.child import LOST_DEVICE_HOLD_SECONDS
from sift.kernel.ml.runtime import DeviceLost
from sift.kernel.tunnels import EGRESS, TUNNELS, EgressRouter, TunnelStore
from sift.kernel.wiring import provide
from sift.slices import (
    auth,
    capture,
    collections,
    download,
    faces,
    organize,
    people,
    photo_sets,
    search,
    settings_hub,
    songs,
    stash_boxes,
    tags_ratings,
)
from sift.slices.download.sources.net import guarded_session
from sift.wiring.built import Downloads, Storage


def _build_stash_boxes_and_writers(
    app: FastAPI,
    store: Storage,
    queue: JobQueue,
    secrets: download.SecretStore,
    egress: EgressRouter,
) -> None:
    provide(
        app,
        stash_boxes.SERVICE,
        stash_boxes.StashBoxService(
            store.database,
            secrets,
            stash_boxes.StashBoxAdapter(guarded_session, through=egress.through),
        ),
    )

    people_service = wiring.part_of_app(app, people.SERVICE)
    tag_service = wiring.part_of_app(app, tags_ratings.SERVICE)
    naming = LibraryNaming(store.database, tag_service)
    provide(app, wiring.NAMING, naming)
    filing = LibraryFiling(store.database, tag_service)
    enricher = Enricher()
    enricher.register(people.PersonWriter(people_service, naming))
    enricher.register(people.SiteWriter(people_service, naming))
    enricher.register(tags_ratings.TagWriter(tag_service))
    enricher.register(
        stash_boxes.AssetWriter(
            content=store.content,
            filing=filing,
            naming=naming,
            reindex=wiring.part_of_app(app, wiring.REINDEXER),
            people_filed=partial(queue.settle_into, [faces.FACE_BOX_QUESTIONS]),
            studio_account=partial(account_for, store.database),
        )
    )
    provide(app, wiring.ENRICHER, enricher)


def build_downloads(
    app: FastAPI,
    store: Storage,
    queue: JobQueue,
    master_keys: auth.MasterKeyStore,
) -> Downloads:
    reindexer = search.Reindexer(database=store.database, queue=queue)
    provide(app, wiring.REINDEXER, reindexer)
    hold_on(DeviceLost, seconds=LOST_DEVICE_HOLD_SECONDS)

    secrets = download.SecretStore(store.database)
    service = download.DownloadService(store.database, queue, secrets, reindexer, store.content)

    tunnels = TunnelStore(
        store.database,
        secrets,
        read_key=download.AdminMasterKey(store.database, master_keys).master_key,
    )
    egress = EgressRouter(
        tunnels.processes,
        read_default=tunnels.default_route,
        read_site=tunnels.site_route,
        ensure_started=tunnels.ensure_started,
        site_of=download.site_key_of,
        why_down=tunnels.why_down,
    )

    provide(app, download.SERVICE, service)
    provide(app, TUNNELS, tunnels)
    provide(app, EGRESS, egress)

    _build_stash_boxes_and_writers(app, store, queue, secrets, egress)
    return Downloads(secrets=secrets, service=service, tunnels=tunnels, egress=egress)


def _downloader_for(
    store: download.SiteOptionStore,
) -> Callable[[str | None], Awaitable[str | None]]:

    async def read(site_key: str | None) -> str | None:
        return (await store.resolve(site_key)).downloader

    return read


def _download_stores(
    app: FastAPI, settings: Settings, store: Storage
) -> tuple[download.progress.Registry, download.SiteOptionStore, download.ArtStore]:
    watching = download.progress.Registry()
    site_options = download.SiteOptionStore(store.database)
    site_art = download.ArtStore(
        store.database, settings.cache_dir, wiring.part_of_app(app, wiring.COVER_PICTURES)
    )
    provide(app, download.PROGRESS, watching)
    provide(app, download.SITE_OPTIONS, site_options)
    provide(app, download.SITE_ART, site_art)
    stash_boxes.register_picture_handler(
        service=wiring.part_of_app(app, stash_boxes.SERVICE),
        pictures=download.art.CreatorPictures(site_art),
    )
    return watching, site_options, site_art


async def _make_room(app: FastAPI, path: Path, wanted: int) -> Room | None:
    return await wiring.part_of_app(app, organize.MOVER).make_room(path, wanted)


def build_download_handlers(
    app: FastAPI,
    settings: Settings,
    store: Storage,
    downloads: Downloads,
    hub: settings_hub.SettingsService,
) -> None:
    watching, site_options, site_art = _download_stores(app, settings, store)

    download.register_handlers(
        service=downloads.service,
        downloader=download.Downloader(
            read_downloader=_downloader_for(site_options),
            read_policy=partial(download.policy.read_policy, hub.get_app, hub.app_is_stored),
        ),
        import_file=partial(
            capture.import_file,
            settings=settings,
            reindexer=wiring.part_of_app(app, wiring.REINDEXER),
        ),
        may_create_people=partial(hub.get_app, download.PEOPLE_FROM_USERNAMES_KEY),
        remember_downloads=partial(hub.get_app, download.REMEMBER_KEY),
        watching=watching,
        read_site_options=site_options.resolve,
        keep_art=download.art.keeper(site_art),
        router=downloads.egress,
        read_disk_floor=partial(hub.get_app, download.DISK_FLOOR_GB_KEY),
        file_under=LibraryDropFiling(
            store.database,
            people=wiring.part_of_app(app, people.SERVICE),
            tags=wiring.part_of_app(app, tags_ratings.SERVICE),
            collections=wiring.part_of_app(app, collections.SERVICE),
            photo_sets=wiring.part_of_app(app, photo_sets.SERVICE),
            songs=wiring.part_of_app(app, songs.SERVICE),
            user_state=store.user_state,
        ).file_under,
        make_room=partial(_make_room, app),
    )
