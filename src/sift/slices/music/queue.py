# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable

from sift.kernel.access import Viewer
from sift.kernel.jobs.schedules import when_key
from sift.kernel.log import get_logger
from sift.kernel.workbench import Band, Preview, Summary

log = get_logger(__name__)

QUEUE = "music"

PRODUCT = "music"

TASK = "music"

Waiting = Callable[[Viewer], Awaitable[int]]

AnyWaiting = Callable[[], Awaitable[bool]]


class MusicQueue:
    name = QUEUE
    title = "Music"
    band = Band.DECISION
    group = None
    group_title = None
    purpose = "Use music recognition to match Songs to your files."
    reversible = False
    moved_by = None

    def __init__(self, *, waiting: Waiting, any_waiting: AnyWaiting) -> None:
        self._waiting = waiting
        self._any_waiting = any_waiting

    async def available(self) -> bool:
        return True

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        return False

    async def survey(self, viewer: Viewer) -> Summary:
        files = await self._waiting(viewer) if await self._any_waiting() else 0
        return Summary(
            name=QUEUE,
            title=self.title,
            verb="files to match with a Song",
            verb_one="file to match with a Song",
            decision=(
                "Sift creates a music fingerprint of each file in the background, and matches"
                " files with the same Song. This doesn't change your files."
            ),
            icon="music_note_2",
            count=files,
            opens=f"/settings/tasks#{when_key(TASK)}",
        )
