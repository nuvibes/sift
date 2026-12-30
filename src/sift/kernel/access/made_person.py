# SPDX-License-Identifier: AGPL-3.0-or-later
"""A press that put a person or a tag on files, as one receipt; and a person a press made, who
goes with that press's Undo unless something else is kept for them."""

from __future__ import annotations

import json
import time
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field

from sift.kernel.access import gone_from_hidden
from sift.kernel.access.catalog.holding import BY_AN_ACT, first_holding
from sift.kernel.access.catalog.people import person_is_bare_on, remove_person_on
from sift.kernel.access.catalog.take_back import remove_shell_on
from sift.kernel.access.sentences import many
from sift.kernel.changes import About, announce, who_may_see_this_thing
from sift.kernel.db import Connection, Database
from sift.kernel.ledger import (
    Actor,
    Object,
    Reversal,
    extend_receipt,
    record_event,
    record_press,
)
from sift.kernel.vocabulary import Subject
from sift.kernel.workbench import payload_held

#: On a press's record: it made the person it is about, so its Undo lets them go.
MADE_FOR_THIS = "made_person"
#: The tag a press made. On a receipt of `record_put_on` both hold the id of the one made.
MADE_TAG = "made_tag"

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


def _removed_too(name: str) -> str:
    return f"{name} is removed too, because nothing else was filed for {name}"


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
    return True, _removed_too(name)


async def let_go_of_made(database: Database, person_id: str, name: str) -> tuple[bool, str]:
    """`let_go_of_made_on` in a write of its own, telling whoever saw the person."""
    async with database.write() as connection:
        told = await who_may_see_this_thing(connection, "person", person_id)
        went, said = await let_go_of_made_on(connection, person_id, name)
        if went:
            announce(told, About.LIBRARY)
    return went, said


async def let_go_of_made_tag(database: Database, tag_id: str, name: str) -> tuple[bool, str]:
    """`let_go_of_made`, for a tag a press made."""
    async with database.write() as connection:
        told = await who_may_see_this_thing(connection, "tag", tag_id)
        held = await first_holding(
            connection, "tag", tag_id, first=("asset_tags",), not_acts=_THE_PRESS
        )
        if held is not None:
            await gone_from_hidden.forget(connection, "tag", tag_id)
            by, count = held
            return False, _stays(name, count) if by == "asset_tags" else _held(name, by, count)
        await gone_from_hidden.keep(connection, "tag", tag_id)
        await remove_shell_on(connection, "tag", tag_id)
        announce(told, About.LIBRARY)
    return True, _removed_too(name)


async def about_to_undo_made_on(connection: Connection, person_id: str) -> None:
    """Before an Undo takes the files off a person its press made: whose Hidden holds them now,
    which the files say only while they are on."""
    await gone_from_hidden.keep(connection, "person", person_id)


async def about_to_undo_made(database: Database, made_id: str, kind: str = "person") -> None:
    """`about_to_undo_made_on` in a write of its own, for a person or a tag."""
    async with database.write() as connection:
        await gone_from_hidden.keep(connection, kind, made_id)


#: On a receipt of `record_put_on`: the first few files, for the pictures of its line.
FIRST_FILES = "first"
_PICTURED = 4

_MADE = {"person": MADE_FOR_THIS, "tag": MADE_TAG}

#: A receipt this user wrote and nobody has taken back, how many rows it keeps for its Undo, and
#: the act written under it.
_STANDING = (
    "SELECT d.payload AS payload, d.object_id AS thing_id,"
    " (SELECT COUNT(*) FROM undo_rows u WHERE u.receipt_id = d.id) AS kept,"
    " (SELECT a.id FROM workbench_decisions a WHERE a.under = d.id AND a.verb = 'linked'"
    "   ORDER BY a.id LIMIT 1) AS act"
    " FROM workbench_decisions d"
    " WHERE d.id = ? AND d.queue = ? AND d.user_id = ? AND d.reversed_at IS NULL"
)
_FILES_PUT_ON = (
    "SELECT subject_id FROM workbench_decision_subjects"
    " WHERE decision_id = ? AND kind = 'asset' ORDER BY rowid"
)


@dataclass(slots=True)
class PutOn:
    """One press putting people or tags on files: a receipt each, however many writes it takes."""

    queue: str
    #: The moment on every row the press writes, which its Undo knows them by.
    at: int
    #: Whom or what the press made.
    made: frozenset[str] = frozenset()
    #: The receipt of each, by the person's or the tag's id.
    receipts: dict[str, str] = field(default_factory=dict)


async def press_putting_on(
    database: Database,
    queue: str,
    user_id: str,
    *,
    made: Collection[str] = (),
    begun: Sequence[str] = (),
) -> PutOn:
    """A new press, or the one whose receipts are `begun`: only this user's own, still standing."""
    press = PutOn(queue, int(time.time()), frozenset(made))
    for receipt_id in dict.fromkeys(begun):
        row = await database.fetch_one(_STANDING, (receipt_id, queue, user_id))
        if row is not None:
            press.receipts[str(row["thing_id"])] = receipt_id
            press.at = int(payload_held(str(row["payload"]))["at"])
    return press


async def record_put_on(
    connection: Connection,
    press: PutOn,
    *,
    actor: Actor,
    thing: Object,
    files: Sequence[str],
) -> tuple[str, int]:
    """These files on the press's receipt, and the act of putting them on under it: the receipt,
    and how many rows it already keeps for its Undo. A receipt taken back between two pages is
    left, and another begun."""
    subjects = [Subject(kind="asset", id=one) for one in files]
    receipt = press.receipts.get(thing.id, "")
    standing = await (
        await connection.execute(_STANDING, (receipt, press.queue, actor.id))
    ).fetchone()
    if standing is not None:
        await extend_receipt(
            connection,
            receipt,
            title=_put_on_title(thing, None),
            payload=str(standing["payload"]),
            subjects=subjects,
        )
    else:
        receipt = press.receipts[thing.id] = await record_event(
            connection,
            actor=actor,
            verb="linked",
            subject=subjects,
            object=thing,
            payload=json.dumps(
                {
                    "at": press.at,
                    FIRST_FILES: list(files[:_PICTURED]),
                    **({_MADE[thing.kind]: thing.id} if thing.id in press.made else {}),
                }
            ),
            receipt=Reversal(press.queue, _put_on_title(thing, len(files)), ""),
        )
    await record_press(
        connection,
        actor=actor,
        verb="linked",
        files=files,
        object=thing,
        into=None if standing is None else standing["act"],
        under=receipt,
    )
    return receipt, 0 if standing is None else int(standing["kept"])


def _put_on_title(thing: Object, files: int | None) -> str:
    """The stored words, for a reader that can't word the line."""
    where = "the selected files" if files is None else _one_or(files, "1 file", "files")
    if thing.kind == "tag":
        return f"You added the tag {thing.name} to {where}"
    return f"You named {thing.name} in {where}"


async def files_put_on(database: Database, receipt_id: str) -> list[str]:
    """Every file the press put its person or tag on."""
    rows = await database.fetch_all(_FILES_PUT_ON, (receipt_id,))
    return [str(row["subject_id"]) for row in rows]
