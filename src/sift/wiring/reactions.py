# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import contextlib

from fastapi import FastAPI

from sift.kernel import wiring
from sift.kernel.front_door import PUBLIC_ADDRESS_KEY
from sift.kernel.jobs import JobQueue, JobSwitchedOff
from sift.kernel.jobs.clock import TaskClock
from sift.kernel.jobs.schedules import registered_schedules, when_key
from sift.kernel.settings_registry import get_retired
from sift.kernel.wiring import provide
from sift.slices import (
    faces,
    importing,
    library_roots,
    semantic,
    settings_hub,
    suggestions,
    tasks,
)
from sift.wiring.built import Understanding
from sift.wiring.catch_up import SCAN_TASK
from sift.wiring.imports import import_switches
from sift.wiring.sign_in import open_front_door
from sift.wiring.watching import watch_as_scan_starts


class _Reactions:
    def __init__(
        self,
        app: FastAPI,
        queue: JobQueue,
        hub: settings_hub.SettingsService,
        watcher: library_roots.LibraryWatcher,
        understanding: Understanding,
        task_clock: TaskClock,
    ) -> None:
        self.app = app
        self.queue = queue
        self.hub = hub
        self.watcher = watcher
        self.understanding = understanding
        self.task_clock = task_clock

    async def __call__(self, changed: set[str]) -> None:
        if PUBLIC_ADDRESS_KEY in changed:
            await open_front_door(self.app, self.hub)
        await self._features(changed)
        await self._schedules(changed)

    async def _features(self, changed: set[str]) -> None:
        hub, queue, understanding = self.hub, self.queue, self.understanding
        if faces.ENABLED_KEY in changed and not await hub.get_app(faces.ENABLED_KEY):
            understanding.faces.release()
        if semantic.ENABLED_KEY in changed and not await hub.get_app(semantic.ENABLED_KEY):
            understanding.semantic.release()
        if faces.MODEL_KEY in changed and await understanding.faces.ready():
            await queue.enqueue_when_settled(faces.FACE_REMEASURE, delay=0)
        if suggestions.READ_METADATA_KEY in changed and await hub.get_app(
            suggestions.READ_METADATA_KEY
        ):
            with contextlib.suppress(JobSwitchedOff):
                await queue.enqueue_when_settled(suggestions.SUGGESTION_SCAN, delay=0)
        for key in (faces.PEOPLE_FROM_FILES_KEY, faces.ENABLED_KEY):
            if key in changed and await hub.get_app(key):
                with contextlib.suppress(JobSwitchedOff):
                    await queue.enqueue_when_settled(faces.FACE_PEOPLE_FROM_FILES, delay=0)

    async def _schedules(self, changed: set[str]) -> None:
        queue, task_clock = self.queue, self.task_clock
        expanded = set(changed)
        for key in changed:
            retired = get_retired(key)
            if retired is not None:
                expanded.update(retired.into)
        quiet_range = {tasks.FROM_KEY, tasks.UNTIL_KEY}
        whens = {task.when_key for task in registered_schedules().values()}
        if expanded & (quiet_range | whens):
            queue.forget_quiet_hours()
        if saved := expanded & (whens | import_switches()):
            await importing.ask_for_older_files(queue, settings=saved)
        if when_key(SCAN_TASK) in expanded:
            await watch_as_scan_starts(self.watcher, self.hub)
        if expanded & quiet_range:
            await task_clock.reschedule_all()
        else:
            await task_clock.reschedule_reading(expanded)


def build_settings_reactions(
    app: FastAPI,
    queue: JobQueue,
    hub: settings_hub.SettingsService,
    watcher: library_roots.LibraryWatcher,
    understanding: Understanding,
    task_clock: TaskClock,
) -> None:

    provide(
        app,
        wiring.ON_SETTINGS_CHANGED,
        _Reactions(app, queue, hub, watcher, understanding, task_clock),
    )
