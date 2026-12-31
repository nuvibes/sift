# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a viewer can reach, and the one wording for what they cannot, so screens agree."""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from typing import Self

from fastapi import HTTPException, status

from sift.kernel.access import Actionable, Repository, Viewer
from sift.kernel.content.dashboard_names import names_for_assets
from sift.kernel.db import Database
from sift.kernel.wire import Wire

VAULT_LOCKED = "This item is hidden. Unlock Hidden to include it."
"""Why an item was left out, when the reason is the viewer's own locked vault.

One sentence, here, because seven routes and one screen have to say the same thing about the same
situation. Addressed to the person who put the file there: the vault conceals from onlookers, not
from its owner, so this tells them something they already know and can act on.

Singular. `VAULT_LOCKED_MANY` is the same sentence about more than one; see `BulkWriteDone.reason`
for why both are sent rather than the screen inflecting one.
"""

VAULT_LOCKED_MANY = "These items are hidden. Unlock Hidden to include them."
"""The same refusal, about more than one item."""

OUT_OF_REACH = "Sift couldn't find the file."
"""Why an item was left out, for every reason that is not the vault.

Deliberately one sentence for two situations (a file that is not there, and a file belonging to
somebody else) because telling those apart is exactly what the access model refuses to do. A
message that said "you may not have this one" would confirm to a stranger that the id names
something real.

**It says what SIFT could not do, never what is or is not there, and that is the whole of the
wording.** *"There is no such file."* is a correct sentence in one of the two situations and a
false statement in the other: told to somebody being denied, it asserts that a file they can see
the padlock of does not exist. The whole point of one wording for both is that the wording gives
nothing away, and one that lies in half the cases gives away that it is lying. So there is one of
these, here, and every service imports it.

Singular; `OUT_OF_REACH_MANY` is its plural. See `BulkWriteDone.reason`.
"""

OUT_OF_REACH_MANY = "Sift couldn't find the files."
"""The same refusal, about more than one file."""

KEPT_LOCAL_LEFT_OUT = (
    "Lookups are off for this file, so Sift doesn't send anything about it to"
    " stash-boxes or other online services."
)
"""Why a file was left out of a question to a stash-box: somebody said "Do not enrich".

Here beside the other two reasons because it answers in the same place and the same shape (a
selection of five where one was held back says "Asking about 4 of 5." and then this) and the
screens pick between the singular and the plural the way they already do for the vault.

Not `OUT_OF_REACH`, which would tell somebody who marked a file kept local that Sift could not FIND
it: a lie about the one file whose whereabouts they are sure of, and no hint that the switch they
pressed is doing its job. It says where the thing stays rather
than which switch to press, because the switch may not be on the file at all: a file under a
Site, a person or a tag that is kept local is kept local too, and "Allow enrichment on it" would
send somebody to a row that changes nothing.
"""

KEPT_LOCAL_LEFT_OUT_MANY = (
    "Lookups are off for these files, so Sift doesn't send anything about them to"
    " stash-boxes or other online services."
)
"""The same reason, about more than one file."""


class FileNamed(Wire):
    """One file, by the name it goes by."""

    id: str
    name: str


class BulkWriteDone(Wire):
    """How much a write over a selection changed, how many items it skipped, and one reason."""

    changed: int = 0
    skipped: int = 0
    #: The first skip's words for one item; only the client knows the count, so both are sent.
    reason: str | None = None
    #: The same reason worded for more than one; set exactly when `reason` is.
    reason_many: str | None = None
    #: The viewer's own vault, the one reason they can undo; a flag, as `reason` is free text.
    vault_locked: bool = False

    @classmethod
    def after(cls, actionable: Actionable, changed: int) -> Self:
        """The reply from what access allowed; the vault wins, the only reason one can act on."""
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

    #: The task, with nothing done yet; None for a list of files, done before this answered.
    job_id: str | None = None


class FileLeft(Wire):
    """One file a write left as it was, by a name this viewer may read."""

    asset_id: str
    name: str


#: The most files one answer names; its count says how many more there were.
MOST_LEFT_NAMED = 100


async def files_left(
    access: Repository, database: Database, viewer: Viewer, asset_ids: Sequence[str]
) -> list[FileLeft]:
    """The files of these this viewer may be shown, named in the order given. One out of their
    reach, or in their Hidden while Hidden is locked, is left to the count beside the list."""
    asked = list(dict.fromkeys(asset_ids))[:MOST_LEFT_NAMED]
    if not asked:
        return []
    standing = await access.standing_of(viewer, asked)
    shown = [one for one in asked if one in standing and (viewer.show_hidden or not standing[one])]
    names = await names_for_assets(database, shown)
    return [FileLeft(asset_id=one, name=names[one]) for one in shown if one in names]


class FilesAdded(BulkWriteDone):
    """The reply of a press that puts files on or in one thing, or takes them off."""

    #: The one file the press added or took off, so a screen names it; None for none or several.
    only: FileNamed | None = None


class FilesAddedStarted(FilesAdded):
    """`BulkWriteStarted` for a press that puts files on or in one thing."""

    job_id: str | None = None


async def naming_the_one(
    database: Database, done: BulkWriteDone, landed: Collection[str]
) -> FilesAddedStarted:
    """The reply, naming the file that landed where exactly one did. `landed` is among the files
    access allowed this viewer, so its name is theirs to read."""
    files = list(set(landed))
    names = await names_for_assets(database, files) if len(files) == 1 else {}
    only = FileNamed(id=files[0], name=names[files[0]]) if names else None
    return FilesAddedStarted(**{**done.model_dump(), "only": only})


class ConcealedByVault(Exception):
    """A service's refusal that is the asker's own locked vault, so it is not told as missing."""


async def conceals(access: Repository, viewer: Viewer, asset_id: str) -> bool:
    """Whether this viewer's own vault keeps the file from them; asked on the refusal path only."""
    return not viewer.show_hidden and await access.is_concealed(viewer.id, asset_id)


def vault_locked() -> HTTPException:
    """423 for one item in the viewer's own vault, which hides from onlookers, not its owner."""
    return HTTPException(status.HTTP_423_LOCKED, VAULT_LOCKED)


async def require_reachable(
    access: Repository, viewer: Viewer, asset_id: str, missing: Callable[[], HTTPException]
) -> str:
    """The asset id if this viewer may act on it: 423 for their own vault, else `missing`."""
    asset = await access.open_asset(viewer, asset_id)
    if asset is not None:
        return asset.id
    raise await refuse_one(access, viewer, asset_id, missing)


async def refuse_one(
    access: Repository, viewer: Viewer, asset_id: str, missing: Callable[[], HTTPException]
) -> HTTPException:
    """423 for the viewer's own vault, else the caller's own 404, so no two 404s differ."""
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
