# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person a press made goes with that press's Undo, unless something else is kept for them."""

from __future__ import annotations

from sift.kernel.access import gone_from_hidden
from sift.kernel.access.catalog.holding import BY_AN_ACT, first_holding
from sift.kernel.access.catalog.people import person_is_bare_on, remove_person_on
from sift.kernel.access.sentences import many
from sift.kernel.changes import About, announce, who_may_see_this_thing
from sift.kernel.db import Connection, Database

#: On a press's record: it made the person it is about, so its Undo lets them go.
MADE_FOR_THIS = "made_person"

#: The acts that are the press itself and its Undo: a naming's record, a join's, the join and the
#: name it wrote taken off. What any of them left standing is a row, and a row holds; a removal
#: leaves none.
_THE_PRESS = ("decided", "linked", "unlinked", "removed")

_FILED = "SELECT COUNT(*) AS total FROM asset_people WHERE person_id = ?"

#: The order the Undo looks in, after files, other names and usernames: what a person would miss
#: most first. A holder not listed here is asked after these and has the last sentence.
_ORDER = (
    "face_tracks",
    "face_references",
    "pack_entries",
    "person_tags",
    "person_user_state",
    "downloads",
    "acl_grants",
    "acl_group_grants",
    "folder_people",
    "folder_claims",
    "face_rejections",
    "face_rejected",
)


def _one_or(count: int, one: str, more: str) -> str:
    return one if count == 1 else f"{many(count)} {more}"


def _stays(name: str, files: int) -> str:
    if files == 0:
        return f"{name} stays, because another name or a username is kept for {name}"
    return f"{name} stays, because {_one_or(files, '1 file is', 'files are')} filed for {name}"


def _held(name: str, by: str, count: int) -> str:
    """Why the wider list keeps them, by what holds first."""
    why = {
        "face_tracks": f"{_one_or(count, '1 face is', 'faces are')} named as {name}",
        "face_references": f"{_one_or(count, '1 reference picture is', 'reference pictures are')}"
        f" kept for {name}",
        "pack_entries": f"facial fingerprints are kept for {name}",
        "person_tags": f"{name} has {_one_or(count, '1 tag', 'tags')}",
        "person_user_state": f"{name} has a rating or is a favorite",
        "downloads": f"{_one_or(count, '1 download is', 'downloads are')} kept for {name}",
        "acl_grants": f"{name} is shared with or kept from a guest",
        "acl_group_grants": f"{name} is shared with or kept from a group",
        "folder_people": f"a folder is read as {name}",
        "folder_claims": f"a folder is read as {name}",
        "face_rejections": f"a face was refused as {name}",
        "face_rejected": f"a face was refused as {name}",
        BY_AN_ACT: f"{name} was changed by hand",
    }.get(by, f"something else in your library is kept for {name}")
    return f"{name} stays, because {why}"


async def let_go_of_made_on(connection: Connection, person_id: str, name: str) -> tuple[bool, str]:
    """Whether the person went, and what to tell whoever pressed Undo. The caller announces."""
    if not await person_is_bare_on(connection, person_id):
        await gone_from_hidden.forget(connection, "person", person_id)
        row = await (await connection.execute(_FILED, (person_id,))).fetchone()
        return False, _stays(name, int(row["total"]) if row is not None else 0)
    # Everything else that holds a person: a face, a rating, a share, what a pack gave.
    held = await first_holding(connection, "person", person_id, first=_ORDER, not_acts=_THE_PRESS)
    if held is not None:
        await gone_from_hidden.forget(connection, "person", person_id)
        return False, _held(name, *held)
    await gone_from_hidden.keep(connection, "person", person_id)
    await remove_person_on(connection, person_id)
    return True, f"{name} is removed too, because nothing else was filed for {name}"


async def let_go_of_made(database: Database, person_id: str, name: str) -> tuple[bool, str]:
    """`let_go_of_made_on` in a write of its own, telling whoever saw the person."""
    async with database.write() as connection:
        told = await who_may_see_this_thing(connection, "person", person_id)
        went, said = await let_go_of_made_on(connection, person_id, name)
        if went:
            announce(told, About.LIBRARY)
    return went, said


async def about_to_undo_made_on(connection: Connection, person_id: str) -> None:
    """Before an Undo takes the files off a person its press made: whose Hidden holds them now,
    which the files say only while they are on."""
    await gone_from_hidden.keep(connection, "person", person_id)


async def about_to_undo_made(database: Database, person_id: str) -> None:
    """`about_to_undo_made_on` in a write of its own."""
    async with database.write() as connection:
        await about_to_undo_made_on(connection, person_id)
