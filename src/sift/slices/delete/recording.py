# SPDX-License-Identifier: AGPL-3.0-or-later
"""The History lines a delete leaves."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Final

from sift.kernel.access import Viewer
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.content import FolderRow, Location
from sift.kernel.db import Connection, Database
from sift.kernel.ledger import MOST_SUBJECTS, Actor, Object, record_event
from sift.kernel.vocabulary import Subject
from sift.slices.delete.copies import copies_there
from sift.slices.delete.outcome import Mode
from sift.slices.delete.was_on import WasOn

#: How many things a file was on one delete event names: the door's ceiling, less the file.
MOST_ENTITIES: Final = MOST_SUBJECTS - 1


def first_filename(locations: Sequence[Location]) -> str | None:
    """The name a file was known by, read off the places it sat, or None when it sat nowhere."""
    return locations[0].filename if locations else None


def as_object(folder: FolderRow) -> Object:
    """A folder as its files' lines name it."""
    return Object(kind="folder", id=folder.id, name=folder.rel_path or folder.name)


async def write_deletions(
    connection: Connection,
    actor: Viewer,
    gone: Sequence[tuple[str, str | None]],
    was_on: WasOn,
    *,
    removed_from: Mode,
    within: Object | None = None,
    archived: Sequence[str] = (),
    copies: Mapping[str, int] | None = None,
    elsewhere: bool = False,
) -> None:
    """One event per file that ended, by its name, naming what it was on and which tier, on a write
    the caller holds. `archived` marks a picture inside an archive, `copies` is how many of each
    file the disk lost, and `elsewhere` is said of files that stay, with a copy in another folder."""
    for asset_id, name in gone:
        named = was_on.on.get(asset_id, [])[:MOST_ENTITIES]
        said: dict[str, object] = {"from": removed_from}
        if asset_id in archived:
            said["archive"] = True
        if copies is not None and copies.get(asset_id, 0) > 1:
            said["copies"] = copies[asset_id]
        if elsewhere:
            said["elsewhere"] = True
        said.update(was_on.facts.get(asset_id, {}))
        await record_event(
            connection,
            actor=Actor.user(actor.id),
            verb="deleted",
            subject=[Subject(kind="asset", id=asset_id, name=name), *named],
            object=within,
            payload=json.dumps(said),
        )


async def record_elsewhere(
    database: Database, stays: Mapping[str, Sequence[Location]], *, within: Object, actor: Viewer
) -> None:
    """The lines of the files whose copies in a folder went and that stay in Sift, since a copy of
    each is in another folder."""
    async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
        await write_deletions(
            connection,
            actor,
            [(one, first_filename(here)) for one, here in stays.items()],
            WasOn({}, {}),
            removed_from="disk",
            within=within,
            copies=copies_there(stays),
            elsewhere=True,
        )


async def record_folder(database: Database, folder: FolderRow, *, actor: Viewer) -> None:
    """The line of a deleted folder that no ended file's line names."""
    async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
        await record_event(
            connection,
            actor=Actor.user(actor.id),
            verb="deleted",
            subject=Subject(kind="folder", id=folder.id, name=folder.rel_path or folder.name),
            payload=json.dumps({"from": "disk"}),
        )
