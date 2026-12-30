# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything a wall matches, selected at one press and kept by Sift.

A page of a wall is a few hundred files and a library is hundreds of thousands, so a selection of
all of them is kept here and the browser holds its id, its count and what was unticked. A route
that takes `asset_ids` takes `selection` in its place (`FilesAsked`), and hands it to a task.
"""

from __future__ import annotations

from sift.kernel.selections import schema
from sift.kernel.selections.acting import Action, Actions, Press, Words
from sift.kernel.selections.asked import FilesAsked, SelectionAsked
from sift.kernel.selections.listing import every_file
from sift.kernel.selections.store import (
    SELECTIONS,
    Kept,
    SelectionRefused,
    Selections,
    WithTask,
)
from sift.kernel.selections.tasks import register_handlers
from sift.kernel.wiring import Part

ACTIONS: Part[Actions] = Part("selection_actions")

__all__ = [
    "ACTIONS",
    "SELECTIONS",
    "Action",
    "Actions",
    "FilesAsked",
    "Kept",
    "Press",
    "SelectionAsked",
    "SelectionRefused",
    "Selections",
    "WithTask",
    "Words",
    "every_file",
    "register_handlers",
    "schema",
]
