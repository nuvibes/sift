# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi import FastAPI

from sift.kernel import wiring
from sift.kernel.config import Settings
from sift.kernel.jobs import JobQueue, WorkerPool
from sift.kernel.wiring import provide
from sift.slices import backup, settings_hub
from sift.wiring.built import Storage
from sift.wiring.sign_in import open_front_door


async def build_backup(
    app: FastAPI,
    settings: Settings,
    store: Storage,
    hub: settings_hub.SettingsService,
    pool: WorkerPool,
    queue: JobQueue,
) -> None:
    service = backup.BackupService(
        store.database,
        settings,
        hub.get_app,
        hub.apply,
        workers=pool,
        library=store.library,
        on_restored=lambda: open_front_door(app, hub),
    )
    provide(app, backup.SERVICE, service)
    store.library.use_grants_for(
        "Sift saves backups in that folder. Choose another backup folder first, then"
        " remove this one.",
        service.folders_in_use,
    )
    hub.check_with(backup.FOLDER_KEY, service.folder_refusal)
    backup.register_handlers(service=service, queue=queue)


async def build_libraries(app: FastAPI, settings: Settings, store: Storage) -> None:
    service = backup.LibrariesService(
        store.database, settings, wiring.part_of_app(app, backup.SERVICE)
    )
    provide(app, backup.LIBRARIES, service)
    backup.register_library_handlers(service)
    await service.forget_stale_note()
    await service.record_origin()
