# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking a person off files: one decision with the faces naming her there, and its Undo.

The one door for it. The file, the faces and what they taught Sift go in the write that keeps them,
so a stop between two pages leaves every file on a receipt with its way back.
"""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field

from sift.kernel.access import (
    ObjectType,
    Repository,
    Viewer,
    bump_stamps_for_object,
    clear_refusal_on,
    refuse_person_on,
)
from sift.kernel.access.catalog import (
    files_still_here_on,
    forget_kept_on,
    keep_for_undo_on,
    kept_for_undo_on,
)
from sift.kernel.access.sentences import counted_faces
from sift.kernel.audience import Audience
from sift.kernel.changes import About, announce, announce_taken
from sift.kernel.content.dashboard_names import names_for_assets
from sift.kernel.db import Connection, Database
from sift.kernel.ledger import extend_receipt
from sift.kernel.log import get_logger
from sift.kernel.seams import FileFacesSeam
from sift.kernel.vocabulary import FACE_SAID_NO, OFF_FILES_QUEUE, RECEIPT_FACES, Subject
from sift.kernel.wiring import Part
from sift.kernel.workbench import (
    ASSET,
    DOER,
    Named,
    Piece,
    Preview,
    Recorded,
    Recorder,
    Reversal,
    Worded,
    payload_held,
)
from sift.slices.people.service_files import _in_paced_pages

log = get_logger(__name__)

#: The pictures of files a decision draws.
PREVIEW = 4

_TAKE_OFF = (
    "DELETE FROM asset_people WHERE person_id = ?"
    " AND asset_id IN (SELECT value FROM json_each(?))"
    " RETURNING asset_id, source, decided_at, box_id"
)
_KNOWN = "SELECT 1 FROM people WHERE id = ?"
#: An Undo pressed after the person was deleted: nothing went wrong, and nothing can go back.
GONE_SAID = "The person was deleted after this change, so Sift has nobody to put back."
_REFUSED = (
    "SELECT asset_id, refused_at FROM asset_person_refusals WHERE person_id = ?"
    " AND asset_id IN (SELECT value FROM json_each(?))"
)
_PUT_BACK = (
    "INSERT OR IGNORE INTO asset_people (asset_id, person_id, source, decided_at, box_id)"
    " VALUES (?, ?, ?, ?, ?) RETURNING asset_id"
)


@dataclass(slots=True)
class TakenOff:
    """What one press did for one person: the files she came off, the file of each face un-named,
    and the receipt that undoes it."""

    files: list[str] = field(default_factory=list)
    faces: list[str] = field(default_factory=list)
    starters: list[str] = field(default_factory=list)
    decision_id: str = ""


@dataclass(frozen=True, slots=True)
class _Press:
    """Who pressed, about whom, when, and the files whose names no lasting line may hold."""

    viewer: Viewer
    person_id: str
    name: str
    at: int
    unnamed: Collection[str]


class OffFiles:
    """Takes a person off files, and is the reverser of the receipts that writes."""

    name = OFF_FILES_QUEUE
    reversible = True

    def __init__(
        self,
        database: Database,
        access: Repository,
        *,
        faces: FileFacesSeam,
        recorder: Recorder,
        touched: Callable[[Sequence[str]], Awaitable[None]],
    ) -> None:
        self._db = database
        self._access = access
        self._faces = faces
        self._recorder = recorder
        self._touched = touched

    async def named_faces(self, asset_id: str) -> dict[str, int]:
        """How many faces in this file name each person, for the question asked before a press."""
        return await self._faces.named_in(asset_id)

    async def take_off(
        self,
        viewer: Viewer,
        person_id: str,
        name: str,
        asset_ids: Sequence[str],
        *,
        unnamed: Collection[str] = (),
    ) -> TakenOff:
        """Take one person off these files, and her name off every face in them that carries it.
        `unnamed` is the files in the viewer's own Hidden, which the receipt counts instead."""
        press = _Press(viewer, person_id, name, int(time.time()), unnamed)
        done = TakenOff()
        #: What earlier pages kept that no receipt holds yet, and how many rows the receipt has.
        waiting: list[dict[str, object]] = []
        held = 0

        async def write_page(page: list[str]) -> float:
            nonlocal done, held
            async with self._db.write() as connection:
                began = time.monotonic()
                waiting.extend(await self._people_off_on(connection, press, page))
                gone = await self._faces.unname_on(connection, person_id, page)
                waiting.extend(gone.kept)
                moved = {str(one["asset"]) for one in waiting if one["table"] == "asset_people"}
                moved |= set(gone.files)
                now = TakenOff(
                    files=[*done.files, *(one for one in page if one in moved)],
                    faces=[*done.faces, *gone.files],
                    starters=[*done.starters, *gone.starters],
                    decision_id=done.decision_id,
                )
                if now.files:
                    held = await self._record_on(connection, press, now, page, waiting, held)
                    waiting.clear()
                    told = await bump_stamps_for_object(connection, ObjectType.PERSON, person_id)
                    announce_taken(told | Audience.of_user(viewer.id))
            done = now
            return (time.monotonic() - began) * 1000

        try:
            await _in_paced_pages(list(dict.fromkeys(asset_ids)), write_page)
        finally:
            if done.faces:
                await self._faces.settled(list(dict.fromkeys(done.faces)))
            if done.files:
                await self._touched(done.files)
        log.info(
            "people.off_files", person_id=person_id, files=len(done.files), faces=len(done.faces)
        )
        return done

    async def _people_off_on(
        self, connection: Connection, press: _Press, page: Sequence[str]
    ) -> list[dict[str, object]]:
        """The filings and the refusals of one page: every row as it stood, for the receipt."""
        files = json.dumps(list(page))
        before = {
            str(row["asset_id"]): int(row["refused_at"])
            for row in await connection.execute_fetchall(_REFUSED, (press.person_id, files))
        }
        kept: list[dict[str, object]] = [
            {"table": "asset_person_refusals", "asset": one, "face": None, "row": before.get(one)}
            for one in page
        ]
        for row in await connection.execute_fetchall(_TAKE_OFF, (press.person_id, files)):
            values = [row["source"], row["decided_at"], row["box_id"]]
            kept.append(
                {"table": "asset_people", "asset": row["asset_id"], "face": None, "row": values}
            )
        for asset_id in page:
            await refuse_person_on(
                connection, asset_id=asset_id, person_id=press.person_id, now=press.at
            )
        return kept

    async def _record_on(
        self,
        connection: Connection,
        press: _Press,
        done: TakenOff,
        page: Sequence[str],
        kept: Sequence[Mapping[str, object]],
        held: int,
    ) -> int:
        """The receipt, begun by the first page and extended by each after. How many rows it holds."""
        sayable = [one for one in done.files if one not in press.unnamed]
        only = await names_for_assets(self._db, sayable) if len(done.files) == 1 else {}
        title = (
            f"You removed {press.name} from {only.get(done.files[0]) or _files(len(done.files))}"
        )
        payload = json.dumps(
            {
                "person_id": press.person_id,
                "at": press.at,
                "files": done.files,
                "starters": done.starters,
                RECEIPT_FACES: [
                    {"person_id": press.person_id, "asset_id": one, "how": FACE_SAID_NO}
                    for one in done.faces
                ],
            }
        )
        landed = set(done.files)
        subjects = [Subject(kind="asset", id=one) for one in page if one in landed]
        if not done.decision_id or not await extend_receipt(
            connection, done.decision_id, title=title, payload=payload, subjects=subjects
        ):
            held = 0
            done.decision_id = await self._recorder.record_on(
                connection,
                queue=OFF_FILES_QUEUE,
                user_id=press.viewer.id,
                title=title,
                detail="".join(_undo_said(press.name, len(done.files), len(done.faces))),
                payload=payload,
                subjects=[Subject(kind="person", id=press.person_id, name=press.name), *subjects],
            )
        await keep_for_undo_on(connection, done.decision_id, kept, after=held)
        return held + len(kept)

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        """The files she came off, the first few this viewer may still be shown."""
        files = [str(one) for one in payload_held(payload).get("files") or []][:PREVIEW]
        seen = await self._access.standing_of(viewer, files)
        return tuple(
            Preview(kind=ASSET, id=one, href=f"/asset/{one}")
            for one in files
            if one in seen and (viewer.show_hidden or not seen[one])
        )

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool | Reversal:
        """Put her back on the files and on the faces, every row as it stood. A file or a face
        answered since keeps that answer. True if anything moved."""
        recorded = payload_held(payload)
        person_id = str(recorded.get("person_id") or "")
        if await self._access.visible_person(viewer, person_id) is None:
            # A person this reader may not see is not told apart from one who is there.
            if await self._db.fetch_one(_KNOWN, (person_id,)) is None:
                return Reversal(put_back=0, of=1, said=GONE_SAID)
            return False
        async with self._db.read() as connection:
            kept = await kept_for_undo_on(connection, receipt_id)
        of_file: dict[str, list[dict[str, object]]] = {}
        for one in kept:
            of_file.setdefault(str(one["asset"]), []).append(one)
        when = recorded.get("at")
        files: list[str] = []
        faces = pictures = 0

        async def write_page(page: list[str]) -> float:
            nonlocal faces, pictures
            async with self._db.write() as connection:
                began = time.monotonic()
                standing = {
                    str(row["asset_id"]): row["refused_at"]
                    for row in await connection.execute_fetchall(
                        _REFUSED, (person_id, json.dumps(page))
                    )
                }
                here = await files_still_here_on(connection, page)
                rows = [
                    one
                    for asset_id in page
                    if asset_id in here and standing.get(asset_id, when) == when
                    for one in of_file[asset_id]
                ]
                back = await self._people_back_on(connection, person_id, rows)
                named, taught = await self._faces.name_again_on(
                    connection, person_id, rows, claiming=back
                )
                files.extend(back)
                faces += named
                pictures += taught
                if back or named:
                    told = await bump_stamps_for_object(connection, ObjectType.PERSON, person_id)
                    announce(told | Audience.of_user(viewer.id), About.LIBRARY)
            return (time.monotonic() - began) * 1000

        await _in_paced_pages(list(of_file), write_page)
        if not files and not faces:
            return False
        async with self._db.write() as connection:
            await forget_kept_on(connection, receipt_id)
        if faces:
            await self._faces.settled(list(of_file))
        if faces and (pictures or recorded.get("starters")):
            starters = [str(one) for one in recorded.get("starters") or []]
            await self._faces.pictures_back(person_id, starters)
        await self._touched(list(of_file))
        return True

    async def _people_back_on(
        self, connection: Connection, person_id: str, rows: Sequence[Mapping[str, object]]
    ) -> set[str]:
        """The filings and the refusals of one page as they stood before. The files she is on again."""
        back: set[str] = set()
        for one in rows:
            asset_id, row = str(one["asset"]), one["row"]
            if one["table"] == "asset_person_refusals":
                await clear_refusal_on(connection, asset_id=asset_id, person_id=person_id)
                if isinstance(row, int):
                    await refuse_person_on(
                        connection, asset_id=asset_id, person_id=person_id, now=row
                    )
            elif one["table"] == "asset_people" and isinstance(row, list):
                landed = await connection.execute_fetchall(_PUT_BACK, (asset_id, person_id, *row))
                back.update(str(each["asset_id"]) for each in landed)
        return back

    def worded(self, recorded: Recorded) -> Worded | None:
        """The line as it reads now: her name, and the one file by its name or how many."""
        held = recorded.held()
        files = [one for one in recorded.subjects if one.kind == "asset"]
        person = next((one for one in recorded.subjects if one.kind == "person"), None)
        if person is None or not files:
            return None
        where: Piece = (
            Named(kind="asset", id=files[0].id, recorded=files[0].name)
            if len(files) == 1
            else _files(len(files))
        )
        named = held.get(RECEIPT_FACES)
        faces = len(named) if isinstance(named, list) else 0
        her = Named(kind="person", id=person.id, recorded=person.name)
        return Worded(
            said=(DOER, " removed ", her, " from ", where),
            more=_undo_said(her, len(files), faces),
        )


def _files(count: int) -> str:
    return "1 file" if count == 1 else f"{count:,} files"


def _undo_said[Name](name: Name, files: int, faces: int) -> tuple[Name | str, ...]:
    """What went with the file, and what Undo puts back."""
    file = "the file" if files == 1 else "the files"
    face = "the face" if faces == 1 else "the faces"
    kept = ". No file is touched and nothing is deleted."
    if not faces:
        return ("Undo puts ", name, f" on {file} again{kept}")
    return (
        f"The name was also cleared from {counted_faces(faces)} in {file}. Undo puts ",
        name,
        f" on {file} and on {face} again{kept}",
    )


OFF_FILES: Part[OffFiles] = Part("people_off_files")
