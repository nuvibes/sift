# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from typing import Self

from fastapi import HTTPException, status

from sift.kernel.access import Actionable, Repository, Viewer
from sift.kernel.content.dashboard_names import names_for_assets
from sift.kernel.db import Database
from sift.kernel.wire import Wire

VAULT_LOCKED = "This item is hidden. Unlock Hidden to include it."

VAULT_LOCKED_MANY = "These items are hidden. Unlock Hidden to include them."

OUT_OF_REACH = "Sift couldn't find the file."

OUT_OF_REACH_MANY = "Sift couldn't find the files."

KEPT_LOCAL_LEFT_OUT = (
    "Lookups are off for this file, so Sift doesn't send anything about it to"
    " stash-boxes or other online services."
)

KEPT_LOCAL_LEFT_OUT_MANY = (
    "Lookups are off for these files, so Sift doesn't send anything about them to"
    " stash-boxes or other online services."
)


class FileNamed(Wire):
    """One file, by the name it goes by."""

    id: str
    name: str


class BulkWriteDone(Wire):
    changed: int = 0
    skipped: int = 0
    reason: str | None = None
    reason_many: str | None = None
    vault_locked: bool = False

    @classmethod
    def after(cls, actionable: Actionable, changed: int) -> Self:
        if actionable.concealed:
            reason: str | None = VAULT_LOCKED
            many: str | None = VAULT_LOCKED_MANY
        elif actionable.refused:
            reason, many = OUT_OF_REACH, OUT_OF_REACH_MANY
        else:
            reason = many = None
        return cls(
            changed=changed,
            skipped=actionable.skipped,
            reason=reason,
            reason_many=many,
            vault_locked=bool(actionable.concealed),
        )


class BulkWriteStarted(BulkWriteDone):
    """The reply of a write that takes a whole selection as well, which a task does."""

    job_id: str | None = None


class FileLeft(Wire):
    """One file a write left as it was, by a name this viewer may read."""

    asset_id: str
    name: str


MOST_LEFT_NAMED = 100


async def files_left(
    access: Repository, database: Database, viewer: Viewer, asset_ids: Sequence[str]
) -> list[FileLeft]:
    asked = list(dict.fromkeys(asset_ids))[:MOST_LEFT_NAMED]
    if not asked:
        return []
    standing = await access.standing_of(viewer, asked)
    shown = [one for one in asked if one in standing and (viewer.show_hidden or not standing[one])]
    names = await names_for_assets(database, shown)
    return [FileLeft(asset_id=one, name=names[one]) for one in shown if one in names]


class FilesAdded(BulkWriteDone):
    only: FileNamed | None = None


class FilesAddedStarted(FilesAdded):
    """`BulkWriteStarted` for a press that puts files on or in one thing."""

    job_id: str | None = None


async def naming_the_one(
    database: Database, done: BulkWriteDone, landed: Collection[str]
) -> FilesAddedStarted:
    files = list(set(landed))
    names = await names_for_assets(database, files) if len(files) == 1 else {}
    only = FileNamed(id=files[0], name=names[files[0]]) if names else None
    return FilesAddedStarted(**{**done.model_dump(), "only": only})


class ConcealedByVault(Exception):
    pass


async def conceals(access: Repository, viewer: Viewer, asset_id: str) -> bool:
    return not viewer.show_hidden and await access.is_concealed(viewer.id, asset_id)


def vault_locked() -> HTTPException:
    return HTTPException(status.HTTP_423_LOCKED, VAULT_LOCKED)


async def require_reachable(
    access: Repository, viewer: Viewer, asset_id: str, missing: Callable[[], HTTPException]
) -> str:
    asset = await access.open_asset(viewer, asset_id)
    if asset is not None:
        return asset.id
    raise await refuse_one(access, viewer, asset_id, missing)


async def refuse_one(
    access: Repository, viewer: Viewer, asset_id: str, missing: Callable[[], HTTPException]
) -> HTTPException:
    if await conceals(access, viewer, asset_id):
        return vault_locked()
    return missing()


__all__ = [
    "MOST_LEFT_NAMED",
    "OUT_OF_REACH",
    "OUT_OF_REACH_MANY",
    "VAULT_LOCKED",
    "VAULT_LOCKED_MANY",
    "BulkWriteDone",
    "BulkWriteStarted",
    "ConcealedByVault",
    "FileLeft",
    "conceals",
    "files_left",
    "refuse_one",
    "require_reachable",
    "vault_locked",
]
