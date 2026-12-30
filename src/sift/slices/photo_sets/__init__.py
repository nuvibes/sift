# SPDX-License-Identifier: AGPL-3.0-or-later
"""Photo sets: the pictures that arrived together, from a ZIP file, a post or a folder you chose."""

from __future__ import annotations

from sift.kernel.jobs.schedules import when_key
from sift.kernel.photo_sets import MIN_PICTURES
from sift.kernel.settings_registry import register_setting, remove_setting
from sift.slices.photo_sets import deleting, schema, shoots_retired
from sift.slices.photo_sets.by_hand import BY_HAND, SetsByHand
from sift.slices.photo_sets.derive import (
    set_from_archive,
    set_from_post,
    set_from_stash_library,
)
from sift.slices.photo_sets.filling import FILL, FILLING, Filling
from sift.slices.photo_sets.filling import register as register_filling
from sift.slices.photo_sets.jobs import DISSOLVE_UNDER_FLOOR, register_handlers
from sift.slices.photo_sets.models import MAX_PHOTO_SET_NAME
from sift.slices.photo_sets.router import router
from sift.slices.photo_sets.service import (
    SERVICE,
    PhotoSetService,
    UnknownItem,
)
from sift.slices.photo_sets.whole_selection import register_actions

# A folder becomes a set when a person chooses it, and nothing proposes sets from loose pictures.
# Declared removed so History lines about the three switches still name them; their stored values
# are dropped by the settings schema.
remove_setting(
    "photo_sets.from_folders",
    label="Create Photo Sets from folders",  # nosemgrep: sift-no-asset-sql-outside-kernel
    why="A folder becomes a Photo Set when you choose Create a Photo Set on it.",
)
remove_setting(
    "shoots.auto_file",
    label="Create Photo Sets from shoots",
    why="Sift no longer looks for shoots.",
)
remove_setting(when_key("shoots"), label="Find shoots", why="Sift no longer looks for shoots.")

#: Whether a ZIP of pictures becomes a photo set; its pictures are indexed either way.
ARCHIVE_SETS_KEY = "photo_sets.from_archives"

register_setting(
    key=ARCHIVE_SETS_KEY,
    scope="app",
    default=True,
    section="Importing",
    label="Create Photo Sets from ZIP files",
    help=(
        f"Turn a ZIP file with {MIN_PICTURES} or more photos inside into a Photo Set named after "
        "it."
    ),
)

__all__ = [
    "ARCHIVE_SETS_KEY",
    "BY_HAND",
    "DISSOLVE_UNDER_FLOOR",
    "FILL",
    "FILLING",
    "MAX_PHOTO_SET_NAME",
    "MIN_PICTURES",
    "SERVICE",
    "Filling",
    "PhotoSetService",
    "SetsByHand",
    "UnknownItem",
    "deleting",
    "register_actions",
    "register_filling",
    "register_handlers",
    "router",
    "schema",
    "set_from_archive",
    "set_from_post",
    "set_from_stash_library",
    "shoots_retired",
]
