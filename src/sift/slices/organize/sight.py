# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whom a rule, or a Move, would bring files into sight for (`kernel.access.into_sight`), asked of
the folders as each names them."""

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.into_sight import (
    FilesIntoSight,
    IntoSight,
    Place,
    between_folders,
    held_inside,
)
from sift.kernel.content import LibraryStore
from sift.kernel.db import Database
from sift.kernel.selections import SelectionAsked, Selections
from sift.slices.organize.rules import Placed, Spot


async def _place_of(library: LibraryStore, spot: Spot) -> Place:
    """The folder at a spot or, where Sift has none there yet, the nearest above it: a new folder
    stands as the one it is created in."""
    path = spot.rel_path
    while True:
        folder = await library.folder_at(spot.root_id, path)
        if folder is not None or not path:
            return Place(spot.root_id, None if folder is None else folder.id)
        path = path.rpartition("/")[0]


async def sight_of_a_rule(
    database: Database,
    library: LibraryStore,
    viewer: Viewer,
    *,
    source: Spot,
    target: Spot | None,
    rules: Sequence[Placed],
) -> IntoSight:
    """Whom a rule from `source` to `target` would show its files to, those of a folder inside the
    source that is itself hidden or restricted among them. No target is one outside the library."""
    folder = await library.folder_at(source.root_id, source.rel_path)

    async def landing(rel_path: str) -> Place:
        if target is None:
            return Place()
        below = "/".join(part for part in (target.rel_path, source.below(rel_path)) if part)
        return await _place_of(library, Spot(target.root_id, below))

    moves = [(await _place_of(library, source), await landing(source.rel_path))]
    nearer = [one.source for one in rules if one.source != source and _inside(one.source, source)]
    for held in [] if folder is None else await held_inside(database, folder.id):
        if any(one.holds(held.root_id, held.rel_path) for one in nearer):
            continue  # that rule moves its files, not this one
        moves.append((Place(held.root_id, held.folder_id), await landing(held.rel_path)))
    return await between_folders(database, viewer, moves)


def _inside(one: Spot, other: Spot) -> bool:
    return other.holds(one.root_id, one.rel_path)


async def sight_of_a_move(
    database: Database,
    access: Repository,
    library: LibraryStore,
    selections: Selections,
    viewer: Viewer,
    *,
    files: Sequence[str],
    selection: SelectionAsked | None,
    folder_id: str,
    copy: str | None,
) -> IntoSight:
    """Whom a Move of these files, or of a whole selection, would show any of them to."""
    folder = await library.get_folder(folder_id)
    if folder is None:
        return IntoSight()
    asked = await FilesIntoSight.to(database, viewer, Place(folder.root_id, folder.id))
    if not asked.anybody:
        return asked.answer
    if selection is None:
        await asked.page(sorted(await access.visible_of(viewer, files)), copy=copy)
        return asked.answer
    for page in range((await selections.of(viewer, selection.id)).pages):
        kept = await selections.ids_on(selection, page) or []
        await asked.page(sorted(await access.visible_of(viewer, kept)))
    return asked.answer
