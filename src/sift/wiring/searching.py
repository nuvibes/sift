# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi import FastAPI

from sift.kernel import wiring
from sift.kernel.jobs import JobQueue
from sift.kernel.wiring import provide
from sift.slices import search, theater
from sift.wiring.built import Storage


async def build_search(app: FastAPI, store: Storage, queue: JobQueue) -> None:
    compiler = search.FilterCompiler(
        store.access,
        semantic=wiring.part_of_app(app, wiring.SEMANTIC_SEARCH),
        settings=wiring.part_of_app(app, wiring.SETTINGS_HUB),
    )
    provide(app, wiring.FILTER_ENGINE, compiler)
    searching = search.SearchService(store.database, store.access, compiler, queue=queue)
    provide(app, search.SERVICE, searching)
    provide(app, wiring.FORGET_GONE, searching)
    provide(app, theater.SERVICE, theater.TheaterService(store.database, compiler))
    await search.jobs.ensure_scheduled(queue=queue, database=store.database)
