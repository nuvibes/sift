# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from pathlib import PurePosixPath

from sift.kernel.access import Viewer
from sift.kernel.access.sentences_things import heading
from sift.kernel.config import Settings
from sift.kernel.seams import SettingsSeam
from sift.kernel.workbench import DOER, Band, Named, Preview, Recorded, Summary, Worded
from sift.slices.library_roots import quarantine
from sift.slices.library_roots.service import LibraryService

QUARANTINE_QUEUE = "quarantine"
SKIPPED_QUEUE = "skipped"

REFUSED_GROUP = "refused"


class QuarantineQueue:
    name = QUARANTINE_QUEUE
    title = "Quarantine"
    band = Band.LOG
    group = REFUSED_GROUP
    group_title = "Quarantined and skipped files"
    purpose = "Files Sift didn't download or process."
    reversible = False
    moved_by = None

    def __init__(self, settings: Settings, preferences: SettingsSeam) -> None:
        self._settings = settings
        self._preferences = preferences

    async def available(self) -> bool:
        return True

    async def survey(self, viewer: Viewer) -> Summary:
        held = await asyncio.to_thread(quarantine.listing, self._settings)
        keep_days = quarantine.keep_days_from(
            await self._preferences.get_app(quarantine.KEEP_DAYS_KEY)
        )
        return Summary(
            name=QUARANTINE_QUEUE,
            title=self.title,
            verb="quarantined files",
            verb_one="quarantined file",
            decision=_kept_for(keep_days),
            icon="shield",
            count=len(held),
        )

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        return False


class SkippedQueue:
    name = SKIPPED_QUEUE
    title = "Skipped"
    band = Band.LOG
    group = REFUSED_GROUP
    group_title = None
    purpose = "Files in your folders that Sift couldn't import."
    reversible = False
    moved_by = None

    def __init__(self, service: LibraryService) -> None:
        self._service = service

    async def available(self) -> bool:
        return True

    async def survey(self, viewer: Viewer) -> Summary:
        return Summary(
            name=SKIPPED_QUEUE,
            title=self.title,
            verb="skipped files",
            verb_one="skipped file",
            decision=(
                "Sift couldn't import these files, or you removed them from Sift. To include a"
                " file in the next scan, choose Try again. If you removed the file, it comes back"
                " without its Tags, People, Collections, Loops, ratings, Favorites, views, sharing"
                " or Hidden status."
            ),
            icon="rule_folder",
            count=await self._service.rejection_count(viewer),
        )

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        return False

    def worded(self, recorded: Recorded) -> Worded | None:
        held = recorded.held()
        paths = held.get("files")
        if isinstance(paths, list) and paths:
            total = int(str(held.get("brought_back") or len(paths)))
            listed = total - int(str(held.get("unlisted") or 0))
            words = heading("asset", len(paths), listed, newest=False)
            return Worded(
                said=(DOER, f" asked Sift to include {total:,} skipped files in the next scan"),
                listed=(words, tuple(str(one) for one in paths)),
            )
        path = held.get("rel_path")
        if not isinstance(path, str) or not path.strip():
            brought = held.get("brought_back")
            if not isinstance(brought, int) or brought < 1:
                return None
            what = "a skipped file" if brought == 1 else f"{brought:,} skipped files"
            return Worded(said=(DOER, f" asked Sift to include {what} in the next scan"))
        name = PurePosixPath(path.replace("\\", "/")).name or path
        folder = _folder_said(recorded, path)
        if folder is None:
            return Worded(said=(DOER, f" asked Sift to include {name} in the next scan"))
        return Worded(
            said=(DOER, f" asked Sift to include {name} from ", folder, " in the next scan")
        )


def _folder_said(recorded: Recorded, path: str) -> Named | None:
    named = next((one for one in recorded.subjects if one.kind == "folder"), None)
    folder = path.replace("\\", "/").rpartition("/")[0]
    if named is None and not folder:
        return None
    return Named(
        kind="folder",
        id="" if named is None else named.id,
        recorded=folder or None,
        name_then=True,
        kind_said=True,
    )


def _kept_for(keep_days: int) -> str:
    if keep_days <= 0:
        return (
            f"{_WHAT_IS_HELD}. Sift keeps these files until you delete them. {_ALSO_HELD} Deleting a"
            " file here is permanent."
        )
    days = "day" if keep_days == 1 else "days"
    return (
        f"{_WHAT_IS_HELD}. Sift keeps each one for {keep_days} {days}. {_ALSO_HELD}"
        " Deleting a file here is permanent."
    )


_WHAT_IS_HELD = "Downloads that turned out not to be a photo or video"
_ALSO_HELD = "Files you upload, drop or paste also appear here if Sift can't import them."


__all__ = [
    "QUARANTINE_QUEUE",
    "SKIPPED_QUEUE",
    "QuarantineQueue",
    "SkippedQueue",
]
