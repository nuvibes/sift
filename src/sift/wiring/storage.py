# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from contextlib import AsyncExitStack, suppress

from fastapi import FastAPI

from sift.kernel import wiring
from sift.kernel.access import Repository
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, EntityStateStore, LibraryStore, UserStateStore
from sift.kernel.covers import CoverPictures
from sift.kernel.db import Database, readers_for
from sift.kernel.db_damage import LibraryDamaged
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobQueue, recover
from sift.kernel.jobs.recovery import IN_HAND_FILENAME
from sift.kernel.wiring import provide
from sift.wiring.built import Storage


async def build_storage(
    app: FastAPI, settings: Settings, hardware: HardwareReport, teardown: AsyncExitStack
) -> Storage:
    database = Database.for_data_dir(
        settings.data_dir, readers=readers_for(hardware.worker_concurrency)
    )
    teardown.push_async_callback(database.close)
    await database.connect()
    await database.initialize_schema()
    content = ContentStore(database, settings)
    await content.tidy_incoming()
    access = Repository(database, content)
    library = LibraryStore(database, settings)
    user_state = UserStateStore(database)
    entity_state = EntityStateStore(database)

    provide(app, wiring.DATABASE, database)
    provide(app, wiring.CONTENT, content)
    provide(app, wiring.ACCESS, access)
    provide(app, wiring.COVER_PICTURES, CoverPictures(database, settings))
    provide(app, wiring.LIBRARY, library)
    provide(app, wiring.USER_STATE, user_state)
    provide(app, wiring.ENTITY_STATE, entity_state)
    return Storage(
        database=database,
        content=content,
        access=access,
        library=library,
        user_state=user_state,
    )


async def open_the_queue(store: Storage) -> JobQueue:
    queue = JobQueue(store.database)
    if not store.database.damage.writing_stopped:
        with suppress(LibraryDamaged):
            await recover(queue, in_hand_at=store.database.path.parent / IN_HAND_FILENAME)
    return queue
