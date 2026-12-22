# SPDX-License-Identifier: AGPL-3.0-or-later
"""Do not swap: the mark that keeps a file, person, Site, tag or folder out of every swap."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Literal, cast

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.catalog import (
    Refuser,
    refused_here,
    refused_over,
    refusers_of_file,
    refusers_of_folder,
    set_refused_on,
)
from sift.kernel.access.sentences_things import KIND_BEFORE, KIND_WORDS
from sift.kernel.changes import About, announce_now, who_may_see_this_thing
from sift.kernel.db import Database
from sift.kernel.ledger import Actor, record_event
from sift.kernel.vocabulary import Subject as DecisionSubject
from sift.slices.swap.models import RefusedBy
from sift.slices.swap.request_things import Key, seen_things

Kind = Literal["asset", "person", "site", "tag", "folder"]
KINDS: tuple[Kind, ...] = ("asset", "person", "site", "tag", "folder")

BY_ENRICHMENT = "Kept out by Don't enrich, which keeps its details on the computer running Sift"


async def name_for(access: Repository, viewer: Viewer, kind: Kind, local_id: str) -> str | None:
    """What this thing is called, for this viewer, or None where they may not see it."""
    if kind == "asset":
        asset = await access.open_asset(viewer, local_id)
        if asset is None:
            return None
        # A title, the name on disk now, then the name it arrived under: the file page's order.
        on_disk = (await access.names_on_disk(viewer, [local_id])).get(local_id)
        return asset.title or on_disk or asset.original_filename or ""
    if kind == "person":
        person = await access.visible_person(viewer, local_id)
        return None if person is None else person.name
    if kind == "site":
        site = await access.visible_site(viewer, local_id)
        return None if site is None else site.name
    if kind == "folder":
        # The scoped read the folder pages use: a folder in a shut vault is not there.
        folder = await access.get_folder(viewer, local_id)
        return None if folder is None else folder.name
    tag = await access.visible_tag(viewer, local_id)
    return None if tag is None else tag.name


async def state_of(database: Database, kind: Kind, local_id: str) -> tuple[bool, bool, str]:
    """(its own switch, whether it is out of swaps at all, and why where Don't enrich on the thing
    itself keeps it out). What above it does is `refused_by`'s, which `why_by` says."""
    here = await refused_here(database, "swap", kind, local_id)
    if here:
        return True, True, ""
    if await refused_here(database, "enrich", kind, local_id):
        return False, True, BY_ENRICHMENT
    if await refused_over(database, "swap", kind, local_id):
        return False, True, ""
    return False, False, ""


async def names_seen(
    access: Repository, viewer: Viewer, found: Sequence[Refuser]
) -> Mapping[Key, str]:
    """The names of these this viewer may be told: `told` says the rest by their kind."""
    things = await seen_things(
        access, viewer, ((one.kind, one.id) for one in found if one.kind != "folder")
    )
    folders = await access.visible_folders_of(
        viewer, [one.id for one in found if one.kind == "folder"]
    )
    return {key: one.name for key, one in things.items()} | {
        ("folder", key): one.name
        for key, one in folders.items()
        if viewer.show_hidden or not one.concealed
    }


def told(found: Iterable[Refuser], names: Mapping[Key, str]) -> list[RefusedBy]:
    """What keeps a thing out, each by name, or by its kind alone where the viewer may not see it
    (their Hidden is locked, say)."""
    said: list[RefusedBy] = []
    for one in found:
        name = names.get((one.kind, one.id)) or None
        said.append(
            RefusedBy(
                kind=cast(Literal["folder", "person", "site", "tag"], one.kind),
                id=one.id if name else None,
                name=name,
                mark="local" if one.kept_local else "swap",
            )
        )
    return said


async def refused_by(
    access: Repository, database: Database, viewer: Viewer, kind: Kind, local_id: str
) -> list[RefusedBy]:
    """What a file is filed under, or a folder is inside, that keeps it out of swaps, as this
    viewer may be told it."""
    if kind == "asset":
        found = await refusers_of_file(database, local_id)
    elif kind == "folder":
        found = await refusers_of_folder(database, local_id)
    else:
        return []
    return told(found, await names_seen(access, viewer, found))


def _said(one: RefusedBy) -> str:
    if one.name is None:
        return f"a {KIND_WORDS[one.kind][0]}"
    return one.name if one.kind == "person" else f"{KIND_BEFORE[one.kind]}{one.name}"


def why_by(by: Sequence[RefusedBy]) -> str:
    """ "Kept out by the folder Beach days": two are both named, and of more the first is."""
    if not by:
        return ""
    if len(by) == 2:
        return f"Kept out by {_said(by[0])} and {_said(by[1])}"
    more = f" and {len(by) - 1} more things" if len(by) > 2 else ""
    return f"Kept out by {_said(by[0])}{more}"


async def set_kept_from_swaps(
    database: Database, viewer: Viewer, kind: Kind, local_id: str, kept: bool, *, name: str | None
) -> bool:
    """Put the mark on or take it off and record who did, in one transaction; False if no row."""
    # Read before the write opens; a press that changes nothing answers True and records nothing.
    moved = await refused_here(database, "swap", kind, local_id) != kept
    async with database.write() as connection:
        if not await set_refused_on(connection, "swap", kind, local_id, kept):
            return False
        told = await who_may_see_this_thing(connection, kind, local_id)
        if moved:
            await record_event(
                connection,
                actor=Actor.user(viewer.id),
                verb="kept_from_swaps" if kept else "allowed_in_swaps",
                subject=DecisionSubject(kind=kind, id=local_id, name=name),
            )
    if moved:
        announce_now(told, About.LIBRARY)
    return True
