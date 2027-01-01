# SPDX-License-Identifier: AGPL-3.0-or-later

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
    FILES_OF_A_RECEIPT,
    STANDING_RECEIPT,
    Actor,
    Object,
    Reversal,
    extend_receipt,
    record_event,
    record_press,
)
from sift.kernel.vocabulary import Subject
from sift.kernel.workbench import payload_held

MADE_FOR_THIS = "made_person"
MADE_TAG = "made_tag"

_THE_PRESS = ("decided", "linked", "unlinked", "removed")

_FILED = "SELECT COUNT(*) AS total FROM asset_people WHERE person_id = ?"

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
    why = {
        "face_tracks": f"{_one_or(count, '1 face is', 'faces are')} named as {name}",
        "face_references": f"{_one_or(count, '1 reference picture is', 'reference pictures are')}"
        f" kept for {name}",
        "pack_entries": f"facial fingerprints are kept for {name}",
        "person_tags": f"{name} has {_one_or(count, '1 Tag', 'Tags')}",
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
    if not await person_is_bare_on(connection, person_id):
        await gone_from_hidden.forget(connection, "person", person_id)
        row = await (await connection.execute(_FILED, (person_id,))).fetchone()
        return False, _stays(name, int(row["total"]) if row is not None else 0)
    held = await first_holding(connection, "person", person_id, first=_ORDER, not_acts=_THE_PRESS)
    if held is not None:
        await gone_from_hidden.forget(connection, "person", person_id)
        return False, _held(name, *held)
    await gone_from_hidden.keep(connection, "person", person_id)
    await remove_person_on(connection, person_id)
    return True, _removed_too(name)


async def let_go_of_made(database: Database, person_id: str, name: str) -> tuple[bool, str]:
    async with database.write() as connection:
        told = await who_may_see_this_thing(connection, "person", person_id)
        went, said = await let_go_of_made_on(connection, person_id, name)
        if went:
            announce(told, About.LIBRARY)
    return went, said


async def let_go_of_made_tag(database: Database, tag_id: str, name: str) -> tuple[bool, str]:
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
    await gone_from_hidden.keep(connection, "person", person_id)


async def about_to_undo_made(database: Database, made_id: str, kind: str = "person") -> None:
    async with database.write() as connection:
        await gone_from_hidden.keep(connection, kind, made_id)


FIRST_FILES = "first"
_PICTURED = 4

_MADE = {"person": MADE_FOR_THIS, "tag": MADE_TAG}


@dataclass(slots=True)
class PutOn:
    queue: str
    at: int
    made: frozenset[str] = frozenset()
    receipts: dict[str, str] = field(default_factory=dict)


async def press_putting_on(
    database: Database,
    queue: str,
    user_id: str,
    *,
    made: Collection[str] = (),
    begun: Sequence[str] = (),
) -> PutOn:
    press = PutOn(queue, int(time.time()), frozenset(made))
    for receipt_id in dict.fromkeys(begun):
        row = await database.fetch_one(STANDING_RECEIPT, (receipt_id, queue, user_id))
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
    subjects = [Subject(kind="asset", id=one) for one in files]
    receipt = press.receipts.get(thing.id, "")
    standing = await (
        await connection.execute(STANDING_RECEIPT, (receipt, press.queue, actor.id))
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
    where = "the selected files" if files is None else _one_or(files, "1 file", "files")
    if thing.kind == "tag":
        return f"You added the Tag {thing.name} to {where}"
    return f"You named {thing.name} in {where}"


async def files_put_on(database: Database, receipt_id: str) -> list[str]:
    rows = await database.fetch_all(FILES_OF_A_RECEIPT, (receipt_id,))
    return [str(row["subject_id"]) for row in rows]
