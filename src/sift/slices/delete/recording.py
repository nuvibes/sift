# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Final

from sift.kernel.access import Viewer
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.content import ContentStore, FolderRow, Location
from sift.kernel.db import Connection, Database
from sift.kernel.forgetting import RemovedFile
from sift.kernel.ledger import MOST_SUBJECTS, Actor, Object, record_event
from sift.kernel.vocabulary import Subject
from sift.slices.delete.copies import copies_there
from sift.slices.delete.outcome import Mode
from sift.slices.delete.unlinking import NANOSECONDS
from sift.slices.delete.was_on import WasOn

MOST_ENTITIES: Final = MOST_SUBJECTS - 1


def first_filename(locations: Sequence[Location]) -> str | None:
    return locations[0].filename if locations else None


def as_object(folder: FolderRow) -> Object:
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
    async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
        await record_event(
            connection,
            actor=Actor.user(actor.id),
            verb="deleted",
            subject=Subject(kind="folder", id=folder.id, name=folder.rel_path or folder.name),
            payload=json.dumps({"from": "disk"}),
        )


async def removed_files(content: ContentStore, locations: Sequence[Location]) -> list[RemovedFile]:
    identities: dict[str, str | None] = {}
    for asset_id in dict.fromkeys(location.asset_id for location in locations):
        asset = await content.get(asset_id)
        identities[asset_id] = asset.identity if asset and asset.identity_version else None
    return [
        RemovedFile(
            root_id=location.root_id,
            rel_path=location.rel_path,
            size_bytes=location.size_bytes or 0,
            mtime_ns=0 if location.inside_an_archive else (location.mtime or 0) * NANOSECONDS,
            identity=identities[location.asset_id],
            asset_id=location.asset_id,
        )
        for location in locations
    ]
