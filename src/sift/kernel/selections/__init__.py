# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything a wall matches, selected at one press and kept by Sift.

A page of a wall is a few hundred files and a library is hundreds of thousands, so a selection of
all of them is kept here and the browser holds its id, its count and what was unticked. A route
that takes `asset_ids` takes `selection` in its place (`FilesAsked`), and hands it to a task.
"""

from __future__ import annotations

from fastapi import Request

from sift.kernel.selections import schema
from sift.kernel.selections.acting import Action, Actions, Press, Words, words_of_one_thing
from sift.kernel.selections.asked import FilesAsked, SelectionAsked
from sift.kernel.selections.listing import every_file
from sift.kernel.selections.store import (
    SELECTIONS,
    UNDO,
    Kept,
    SelectionRefused,
    Selections,
    WithTask,
)
from sift.kernel.selections.tasks import register_handlers
from sift.kernel.wiring import Part, part_of

ACTIONS: Part[Actions] = Part("selection_actions")


def actions_of(request: Request) -> Actions:
    """What a route hands a whole selection to."""
    return part_of(request, ACTIONS)


__all__ = [
    "ACTIONS",
    "SELECTIONS",
    "UNDO",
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
    "actions_of",
    "every_file",
    "register_handlers",
    "schema",
    "words_of_one_thing",
]
