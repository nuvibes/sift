# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi import FastAPI

from sift.kernel import wiring
from sift.kernel.jobs import JobQueue
from sift.kernel.wiring import provide
from sift.slices import (
    browse,
    collections,
    library_roots,
    loops,
    media_jobs,
    people,
    photo_sets,
    sharing,
    songs,
    tags_ratings,
)
from sift.wiring.built import Storage


def build_catalog(app: FastAPI, store: Storage) -> library_roots.LibraryService:
    library_service = library_roots.LibraryService(store.database, store.library, store.access)
    provide(app, library_roots.SERVICE, library_service)

    provide(
        app,
        browse.SERVICE,
        browse.BrowseService(store.database, store.access, store.user_state, store.content),
    )
    provide(app, tags_ratings.SERVICE, tags_ratings.TagService(store.database, store.access))
    provide(app, people.SERVICE, people.PeopleService(store.database, store.access))
    provide(app, collections.SERVICE, collections.CollectionService(store.database, store.access))
    provide(app, photo_sets.SERVICE, photo_sets.PhotoSetService(store.database, store.access))
    provide(app, songs.SERVICE, songs.SongService(store.database))
    provide(app, sharing.SERVICE, sharing.SharingService(store.database, store.access))
    return library_service


class _Stills:
    def __init__(self, queue: JobQueue) -> None:
        self._queue = queue

    async def wants_still(self, asset_id: str, at_ms: int) -> None:
        await self._queue.enqueue(
            media_jobs.LOOP_THUMBNAIL,
            {"asset_id": asset_id, "at_ms": at_ms},
            dedupe=True,
            requested_by=None,
        )


def build_loops(app: FastAPI, store: Storage, queue: JobQueue) -> loops.LoopService:

    stills = _Stills(queue)
    provide(app, wiring.STILLS, stills)
    service = loops.LoopService(store.database, wants_still=stills.wants_still)
    provide(app, loops.SERVICE, service)
    loops.register_handlers(service=service)
    return service


async def build_merges(app: FastAPI, store: Storage, queue: JobQueue) -> None:
    reindexer = wiring.part_of_app(app, wiring.REINDEXER)

    async def recognized(person_id: str) -> None:
        await wiring.part_of_app(app, wiring.RECOGNITION).merged(person_id)

    people.register_handlers(
        database=store.database,
        access=store.access,
        service=wiring.part_of_app(app, people.SERVICE),
        reindexer=reindexer,
        recognized=recognized,
    )

    async def released() -> None:
        await wiring.part_of_app(app, wiring.RECOGNITION).released()

    people.register_deletes(
        database=store.database, access=store.access, reindexer=reindexer, released=released
    )
    songs.register_handlers(
        database=store.database,
        service=wiring.part_of_app(app, songs.SERVICE),
        reindexer=reindexer,
    )
    if not store.database.damage.writing_stopped:
        await people.resume_merges(queue, store.database)
        await people.resume_deletes(queue, store.database)
        await songs.resume_merges(queue, store.database)
