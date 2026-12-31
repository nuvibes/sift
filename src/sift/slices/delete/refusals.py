# SPDX-License-Identifier: AGPL-3.0-or-later
"""Why a delete is not carried out, or a file stayed, in the words a person reads."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from sift.kernel.content.library import NotAllowed as FolderNotAllowed
from sift.kernel.library_write import LibraryWriteRefused
from sift.kernel.reach import ConcealedByVault
from sift.slices.delete.unlinking import held_by_sift, held_open, silent_among

#: A picture inside an archive is not deleted from disk: Sift does not rewrite an archive, and
#: the next scan would bring the picture back.
INSIDE_AN_ARCHIVE: Final = (
    "Sift doesn't change .zip files, so you can't delete this picture from disk. Use"
    " Remove from Sift instead."
)
INSIDE_AN_ARCHIVE_MANY: Final = (
    "Sift doesn't change .zip files, so you can't delete these pictures from disk."
    " Use Remove from Sift instead."
)


class DeleteRefused(Exception):
    """A delete will not be carried out, and the message says why, for the person who pressed it."""


class NotFound(DeleteRefused):
    """There is nothing here to delete: no such asset and an unseen asset answer alike on purpose."""


class NotAllowed(DeleteRefused):
    """The user may see the file but may not do this to it."""


class InsideAnArchive(DeleteRefused):
    """A disk delete of a picture that lives inside an archive: refused, with what works instead."""

    #: The same refusal said of a selection, which only the bulk route has.
    many = INSIDE_AN_ARCHIVE_MANY


#: A file this account may not delete. The folder may let others of its files go.
NOT_ALLOWED_TO: Final = (
    "Sift doesn't have permission to delete the file. Check the permissions of the"
    " file and its folder."
)
NOT_ALLOWED_TO_MANY: Final = (
    "Sift doesn't have permission to delete the files. Check the permissions of the"
    " files and their folder."
)


class KeptByItsFolder(DeleteRefused):
    """Neither the file's permissions nor its folder's let this account delete it."""

    many = NOT_ALLOWED_TO_MANY


class VaultLocked(NotFound, ConcealedByVault):
    """The one refusal a person is owed the truth about: their own vault is concealing it."""


#: A file that is not where Sift last saw it. It is never looked for and deleted somewhere else:
#: its entry stays, and the next scan finds where it went or that it is gone.
MOVED: Final = "Sift couldn't find that file. If you moved it, scan its new location."
MOVED_MANY: Final = "Sift couldn't find those files. If you moved them, scan their new location."


class Moved(DeleteRefused):
    """A disk delete of a file that is not at its place, or whose folder is not: the entry stays."""

    many = MOVED_MANY


def refused_of(refusal: LibraryWriteRefused) -> DeleteRefused:
    """Why a file stays that its folder keeps: about the file where others there may go."""
    if isinstance(refusal.__cause__, FolderNotAllowed):
        return KeptByItsFolder(NOT_ALLOWED_TO)
    return DeleteRefused(str(refusal))


def said_of_many(refusal: DeleteRefused) -> str:
    """A refusal said of a selection; most name no count, an archive's carries its own plural."""
    return (
        refusal.many
        if isinstance(refusal, (InsideAnArchive, Moved, KeptByItsFolder))
        else str(refusal)
    )


#: A file another program has open stays, and the selection says so.
IN_USE: Final = "Another app is using the file. Close the file in that app, then try again."
IN_USE_MANY: Final = "Another app is using the files. Close the files in that app, then try again."

#: The same where the program is Sift: closing another program would change nothing.
IN_USE_BY_SIFT: Final = "Sift is using the file for a task or a player. Try again in a moment."
IN_USE_BY_SIFT_MANY: Final = (
    "Sift is using the files for a task or a player. Try again in a moment."
)

#: A file written to between one try at it and the next.
CHANGED: Final = "Sift didn't delete the file because it changed after the last scan."
CHANGED_MANY: Final = "Sift didn't delete the files because they changed after the last scan."

#: A drive that did not answer. What it was asked last may still happen once it does.
SILENT: Final = (
    "Sift lost the connection to the drive and can't tell whether the file was"
    " deleted. Check that the drive is connected, then scan the folder."
)
SILENT_MANY: Final = (
    "Sift lost the connection to the drive and can't tell whether the files were"
    " deleted. Check that the drive is connected, then scan the folder."
)
#: The same once every file of a folder had gone.
FOLDER_SILENT: Final = (
    "Sift deleted the files, but lost its connection to the drive before it deleted"
    " the folder. Check that the drive is connected, then delete the folder again."
)

#: Any other refusal from the disk itself.
NOT_DELETED: Final = "Sift couldn't delete the file."
NOT_DELETED_MANY: Final = "Sift couldn't delete the files."


def why_kept(errors: Sequence[OSError]) -> tuple[str, str]:
    """What kept these files on the disk, worded for one file and for more than one."""
    if silent_among(errors) is not None:
        return SILENT, SILENT_MANY
    if not all(held_open(error) for error in errors):
        return NOT_DELETED, NOT_DELETED_MANY
    if held_by_sift(errors):
        return IN_USE_BY_SIFT, IN_USE_BY_SIFT_MANY
    return IN_USE, IN_USE_MANY
