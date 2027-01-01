# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from sift.kernel.content.library import NotAllowed as FolderNotAllowed
from sift.kernel.library_write import LibraryWriteRefused
from sift.kernel.reach import VAULT_LOCKED, ConcealedByVault
from sift.kernel.refused import Answered
from sift.slices.delete.unlinking import held_by_sift, held_open, silent_among

INSIDE_AN_ARCHIVE: Final = (
    "Sift doesn't change .zip files, so you can't delete this picture from disk. Use"
    " Remove from Sift instead."
)
INSIDE_AN_ARCHIVE_MANY: Final = (
    "Sift doesn't change .zip files, so you can't delete these pictures from disk."
    " Use Remove from Sift instead."
)


class DeleteRefused(Answered):
    status = 409


class NotFound(DeleteRefused):
    status = 404


class NotAllowed(DeleteRefused):
    status = 403


class InsideAnArchive(DeleteRefused):
    many = INSIDE_AN_ARCHIVE_MANY


NOT_ALLOWED_TO: Final = (
    "Sift doesn't have permission to delete the file. Check the permissions of the"
    " file and its folder."
)
NOT_ALLOWED_TO_MANY: Final = (
    "Sift doesn't have permission to delete the files. Check the permissions of the"
    " files and their folder."
)


class KeptByItsFolder(DeleteRefused):
    many = NOT_ALLOWED_TO_MANY


class VaultLocked(NotFound, ConcealedByVault):
    status = 423
    says = VAULT_LOCKED


MOVED: Final = "Sift couldn't find that file. If you moved it, scan its new location."
MOVED_MANY: Final = "Sift couldn't find those files. If you moved them, scan their new location."


class Moved(DeleteRefused):
    many = MOVED_MANY


def refused_of(refusal: LibraryWriteRefused) -> DeleteRefused:
    if isinstance(refusal.__cause__, FolderNotAllowed):
        return KeptByItsFolder(NOT_ALLOWED_TO)
    return DeleteRefused(str(refusal))


def said_of_many(refusal: DeleteRefused) -> str:
    return (
        refusal.many
        if isinstance(refusal, (InsideAnArchive, Moved, KeptByItsFolder))
        else str(refusal)
    )


IN_USE: Final = "Another app is using the file. Close the file in that app, then try again."
IN_USE_MANY: Final = "Another app is using the files. Close the files in that app, then try again."

IN_USE_BY_SIFT: Final = "Sift is using the file for a task or a player. Try again in a moment."
IN_USE_BY_SIFT_MANY: Final = (
    "Sift is using the files for a task or a player. Try again in a moment."
)

CHANGED: Final = "Sift didn't delete the file because it changed after the last scan."
CHANGED_MANY: Final = "Sift didn't delete the files because they changed after the last scan."

SILENT: Final = (
    "Sift lost the connection to the drive and can't tell whether the file was"
    " deleted. Check that the drive is connected, then scan the folder."
)
SILENT_MANY: Final = (
    "Sift lost the connection to the drive and can't tell whether the files were"
    " deleted. Check that the drive is connected, then scan the folder."
)
FOLDER_SILENT: Final = (
    "Sift deleted the files, but lost its connection to the drive before it deleted"
    " the folder. Check that the drive is connected, then delete the folder again."
)

NOT_DELETED: Final = "Sift couldn't delete the file."
NOT_DELETED_MANY: Final = "Sift couldn't delete the files."


def why_kept(errors: Sequence[OSError]) -> tuple[str, str]:
    if silent_among(errors) is not None:
        return SILENT, SILENT_MANY
    if not all(held_open(error) for error in errors):
        return NOT_DELETED, NOT_DELETED_MANY
    if held_by_sift(errors):
        return IN_USE_BY_SIFT, IN_USE_BY_SIFT_MANY
    return IN_USE, IN_USE_MANY
