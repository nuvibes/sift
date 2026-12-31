# SPDX-License-Identifier: AGPL-3.0-or-later
"""This pass's switches, global to the install; switching one off stops the pass and undoes
nothing."""

from __future__ import annotations

from sift.kernel.settings_registry import register_setting

#: The master over the key below; on by default since reading names opens no file.
SCAN_KEY = "suggestions.scan"

FILE_FROM_FILENAMES_KEY = "suggestions.file_from_filenames"

#: Separate because it is the one part of the pass that opens a file.
READ_METADATA_KEY = "suggestions.read_metadata"


def register() -> None:
    # Retired into the suggestions task's When; the key stays as a name the switchboard asks by.
    register_setting(
        key=READ_METADATA_KEY,
        scope="app",
        default=True,
        section="Importing",
        label="Find usernames in photo details",
        disclosure=(
            "Sift checks the Artist and ImageDescription fields of a few photos, and only if"
            " it can't find the ID in your library. It doesn't check their location or any"
            " other details. If you turn this off, the files wait until you add the ID to a"
            " username yourself."
        ),
        help=("Check a photo's details for a username if its filename only contains an ID."),
    )
    register_setting(
        key=FILE_FROM_FILENAMES_KEY,
        scope="app",
        default=True,
        section="Importing",
        # The gate allows six words of label and twenty of help.
        label="Add usernames from filenames",
        disclosure=(
            "If you turn this off, your existing Sites and usernames stay. This doesn't slow"
            " down scans, and it never adds People."
        ),
        help=(
            "Add the Site and username in a filename to the file. Many download tools include"
            " these."
        ),
    )
