# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything that removes, moves or produces a file."""

from __future__ import annotations

import time
from asyncio import sleep
from collections.abc import Awaitable, Callable, Sequence
from functools import partial

from fastapi import FastAPI

from sift.kernel import wiring
from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.content import DuplicateReads
from sift.kernel.content.transfers import FolderChange
from sift.kernel.db import Connection
from sift.kernel.jobs import JobQueue
from sift.kernel.selections import SELECTIONS
from sift.kernel.wiring import provide
from sift.slices import (
    dedup,
    delete,
    importing,
    library_roots,
    loops,
    media_edit,
    media_jobs,
    organize,
    player,
    settings_hub,
    workbench,
)
from sift.slices.delete.refusals import IN_USE, NOT_DELETED
from sift.slices.delete.unlinking import held_open
from sift.slices.library_roots.jobs import MOST_NAMED_PATHS, naming
from sift.wiring.built import Storage


def _build_media_edit(
    app: FastAPI,
    settings: Settings,
    store: Storage,
    queue: JobQueue,
    hub: settings_hub.SettingsService,
    organizer: organize.Organizer,
    duplicates: dedup.DedupService,
) -> None:
    # Producing a file: written only through the organizer seam, which never overwrites.
    compressor = media_edit.CompressService(
        store.database,
        store.access,
        queue,
        organizer,
        hub.get_app,
        clock=time.time,
    )
    # Cropping, resizing, rotating and cutting, through the same three seams.
    editor = media_edit.EditService(
        store.database,
        store.access,
        queue,
        organizer,
        # The content store, for the camera's orientation note on the file itself.
        store.content,
        settings,
        hub.get_app,
        clock=time.time,
    )
    provide(app, media_edit.COMPRESSOR, compressor)
    provide(app, media_edit.EDITOR, editor)
    media_edit.register_handlers(
        settings=settings,
        access=store.access,
        writer=organizer,
        service=compressor,
        editor=editor,
        duplicates=duplicates,
        reindexer=wiring.part_of_app(app, wiring.REINDEXER),
        database=store.database,
        # What a newly produced file is worth starting: the probe, another feature's job type.
        follow_on=(media_jobs.PROBE,),
        # What "Save as Loop" means, named here so neither slice imports the other.
        also_if_asked=(loops.LOOP_WHOLE,),
    )


def _register_deletes(app: FastAPI, store: Storage, deleter: delete.Deleter) -> None:
    """The tasks a large delete is handed to: of files, and of a folder."""
    delete.register_handlers(
        deleter=deleter,
        content=store.content,
        library=store.library,
        access=store.access,
        # Asked for as a delete runs: the kept selections are built after this.
        whole=lambda: wiring.part_of_app(app, SELECTIONS),
    )
    delete.register_folder_task(
        deleter=deleter,
        access=store.access,
        # Asked for as a delete ends: the saved filters are built after this.
        forgets=lambda: wiring.part_of_app(app, wiring.FORGET_GONE),
    )


def build_file_actions(
    app: FastAPI,
    settings: Settings,
    store: Storage,
    queue: JobQueue,
    hub: settings_hub.SettingsService,
    recorder: workbench.Store,
) -> None:
    """Everything that removes, moves or produces a file, each ability handed to who needs it."""
    # The one thing in Sift that removes a file; nothing else may unlink.
    deleter = delete.Deleter(
        store.database,
        store.content,
        store.library,
        store.access,
        wiring.part_of_app(app, player.SEGMENT_CACHE),
        wiring.part_of_app(app, library_roots.SERVICE),
        tasks=queue,
    )
    provide(app, delete.DELETER, deleter)
    _register_deletes(app, store, deleter)

    # The one thing in Sift that renames or moves a file somebody else put there.
    # A moved archive takes what the scanner remembers of it along.
    organizer = organize.Organizer(
        store.database,
        store.content,
        store.library,
        store.access,
        carried=wiring.part_of_app(app, library_roots.SERVICE).archive_moved,
    )
    provide(app, organize.ORGANIZER, organizer)
    organize.register_handlers(
        organizer=organizer,
        database=store.database,
        recorder=recorder,
        access=store.access,
        touched=wiring.part_of_app(app, wiring.REINDEXER).touched_many,
    )
    # Moves to another disk and folders' rules, on the queue; what counts as finished is handed
    # in once the products are built (`lifespan`).
    mover = organize.Mover(
        organizer,
        organize.RuleStore(store.database, store.library),
        store.content,
        store.library,
        queue,
        store.access,
        store.database,
        touched=wiring.part_of_app(app, wiring.REINDEXER).touched_many,
    )
    provide(app, organize.MOVER, mover)
    organize.register_mover(mover)
    # A folder becoming a library folder of its own elsewhere, run by the same task.
    mover.changer = organize.FolderChanger(
        store.database,
        organizer,
        store.content,
        store.library,
        queue,
        mover.rules,
        settings,
        inherit=(_import_answers,),
        scanning=partial(_scanning, app),
        arrived=partial(_folder_arrived, app, queue),
    )

    duplicates = _build_dedup(app, store, hub, recorder, deleter)

    _build_media_edit(app, settings, store, queue, hub, organizer, duplicates)


def _build_dedup(
    app: FastAPI,
    store: Storage,
    hub: settings_hub.SettingsService,
    recorder: workbench.Store,
    deleter: delete.Deleter,
) -> dedup.DedupService:
    """Duplicate-finding, handed the deleter so it can remove a copy no other way, and removing
    extra copies by themselves through the same remover as a press."""
    duplicates = dedup.DedupService(
        store.database,
        DuplicateReads(store.database),
        _RemovalSeam(deleter),
        # Written inside the transaction that settles the pair, so it can be taken back.
        recorder=recorder,
    )
    provide(app, dedup.SERVICE, duplicates)
    dedup.register_handlers(service=duplicates)
    copies = dedup.ExtraCopies(
        store.database, store.content, _RemovalSeam(deleter), recorder=recorder
    )
    provide(app, dedup.COPIES, copies)
    dedup.register_extra_copies(copies=copies, viewers=store.access, settings=hub)
    return duplicates


#: Places let back in per write: 591 in one held the writer 284 ms.
BROUGHT_BACK_PER_WRITE = 200


class Returning:
    """Copies removed from Sift let back in and their places scanned, for an Undo."""

    def __init__(self, app: FastAPI) -> None:
        self._app = app

    async def bring_back(self, places: Sequence[tuple[str, str]], *, by: str) -> int:
        service = wiring.part_of_app(self._app, library_roots.SERVICE)
        # Asked when somebody presses Undo: the queue is published after the reversers are.
        queue = wiring.part_of_app(self._app, wiring.QUEUE)
        reasons: list[str | None] = []
        for start in range(0, len(places), BROUGHT_BACK_PER_WRITE):
            reasons += await service.bring_back_many(places[start : start + BROUGHT_BACK_PER_WRITE])
            await sleep(0)
        by_root: dict[str, list[str]] = {}
        for root_id, rel_path in places:
            by_root.setdefault(root_id, []).append(rel_path)
        for root_id, paths in by_root.items():
            for start in range(0, len(paths), MOST_NAMED_PATHS):
                await library_roots.queue_scan(
                    queue,
                    naming({"root_id": root_id}, paths[start : start + MOST_NAMED_PATHS]),
                    # The Undo is a press: a scan nobody asked for is refused with Scan turned off.
                    requested_by=by,
                )
        return sum(1 for reason in reasons if reason is not None)


async def _import_answers(connection: Connection, change: FolderChange) -> None:
    """A folder made a library folder of its own answers the import questions as before."""
    await importing.copy_answers(connection, change.from_root_id, change.to_root_id)


async def _scanning(app: FastAPI, root_id: str) -> bool:
    relocations = wiring.part_of_app(app, library_roots.SERVICE).relocations
    return await relocations.scans_running({root_id})


async def _folder_arrived(
    app: FastAPI, queue: JobQueue, root_id: str, finished: bool, asked_by: str | None
) -> None:
    """The watcher follows a new library folder; once every file is there, a scan reads it, asked
    for by whoever moved the folder, so it goes ahead of what Sift started by itself."""
    watcher = wiring.part_of_app_or_none(app, library_roots.WATCHER)
    if watcher is not None:
        await watcher.refresh_if_watching()
    if finished:
        await library_roots.queue_scan(queue, {"root_id": root_id}, requested_by=asked_by)


class _RemovalSeam:
    """The deleter in the shape duplicate-finding asked for, translating its refusals to HTTP."""

    def __init__(self, deleter: delete.Deleter) -> None:
        self._deleter = deleter

    async def is_there(self, asset_id: str) -> bool:
        return await self._deleter.is_there(asset_id)

    async def remove(
        self,
        asset_id: str,
        *,
        mode: delete.Mode,
        actor: Viewer,
        location_id: str | None = None,
        waits: bool = True,
    ) -> None:
        try:
            await self._deleter.remove(
                asset_id, mode=mode, actor=actor, location_id=location_id, waits=waits
            )
        except delete.NotFound as refused:
            raise dedup.NotFound(str(refused)) from refused
        except delete.NotAllowed as refused:
            raise dedup.NotAllowed(str(refused)) from refused
        except delete.DeleteRefused as refused:
            raise dedup.RemovalRefused(str(refused)) from refused
        except OSError as kept:
            # The disk itself said no; the delete flow has logged which program holds it.
            if held_open(kept):
                raise dedup.HeldOpen(IN_USE) from kept
            raise dedup.RemovalRefused(NOT_DELETED) from kept

    async def remove_held(
        self,
        asset_ids: Sequence[str],
        *,
        actor: Viewer,
        may_go: Callable[[str], Awaitable[bool]],
    ) -> list[str]:
        return await self._deleter.remove_held(asset_ids, actor=actor, may_go=may_go)
