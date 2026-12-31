# SPDX-License-Identifier: AGPL-3.0-or-later
"""Photo Sets a person creates from the folders and ZIP files they chose: one set each, one receipt
per press.

The press writes its receipt and every set in one write and answers; a folder too large for that
write is filled behind it by a task (`filling`). The acts that put the photos in are written under
the receipt, so History says the press once. The receipt is what Undo reads: it names the sets
the press created, and with their filling rows the acts written on them, so taking it back deletes
exactly those sets and never one somebody has changed since. An Undo of many pictures is finished
by a task (`deleting`), its sets off the walls from the press on."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal

from sift.kernel.access import ObjectType, Repository, Viewer
from sift.kernel.access.photo_sets_deleting import not_being_deleted
from sift.kernel.access.sentences_pieces import Line, Piece, capitalized, said, text_of, thing
from sift.kernel.access.sentences_things import Kinded, things_named
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling, whoever_sees
from sift.kernel.content import ContentStore
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import (
    PRESS_FIRST_PAGE,
    PRESS_HOLD_TARGET_MS,
    PRESS_MOST_PAGE,
    PagePacer,
)
from sift.kernel.jobs import JobQueue
from sift.kernel.ledger import Actor, extend_receipt
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import LEDGER_QUEUE
from sift.kernel.wiring import Part
from sift.kernel.workbench import DOER, Named, Preview, Recorded, Recorder, Reversal, Worded
from sift.slices.photo_sets import deleting
from sift.slices.photo_sets.filling import Filling
from sift.slices.photo_sets.kept_out import ZipFile, is_kept_out, let_in_on, zip_of_set
from sift.slices.photo_sets.service import PhotoSetService
from sift.slices.photo_sets.service_deleting import NONE_LEFT, delete_pacer

log = get_logger(__name__)

#: The receipts of these presses, and the name their Undo answers to.
QUEUE = "photo-sets-created"

#: Why a folder chosen was left without a set, in the words the client says them by.
Why = Literal["already", "no_photos", "not_found"]

#: The most photos a press puts in sets itself, in its one write, whole folders in the order given;
#: a folder past what is left of it is filled by the task. A photo put in holds the writer about
#: 3 ms, so 30 keep the write near the hold a press aims for.
IN_THE_PRESS = 30

#: The most an Undo deletes before it answers: a photo let go costs 1 to 2 ms, a set a few writes.
UNDO_PHOTOS_IN_THE_PRESS = 200
UNDO_SETS_IN_THE_PRESS = 10

#: The set already over this folder, whoever made it: read inside the press's write, so no other
#: press can create one between the read and the insert.
_FOLDER_IS_A_SET = "SELECT 1 FROM photo_sets WHERE folder_id = ?"
_ARCHIVE_IS_A_SET = "SELECT 1 FROM photo_sets WHERE archive_root_id = ? AND archive_rel_path = ?"

#: The sets over these archives of one library, as the import keys them.
_SETS_OF_ARCHIVES = (
    "SELECT id, archive_rel_path FROM photo_sets WHERE archive_root_id = ?"
    " AND archive_rel_path IN (SELECT value FROM json_each(?))"
)

#: The receipt's moment, which "changed since" is read from.
_DECIDED_AT = "SELECT decided_at FROM workbench_decisions WHERE id = ?"

#: Whether anybody changed the set after the press: an act this press did not write or a tag
#: (which is not in the ledger), so Undo leaves it and says so. A share is asked of the access
#: layer (`_changed_since`).
_CHANGED_SINCE = """
SELECT 1 FROM photo_sets ps
 WHERE ps.id = :set
   AND (EXISTS (SELECT 1 FROM photo_set_tags t WHERE t.photo_set_id = ps.id)
        OR EXISTS (SELECT 1 FROM workbench_decisions d
                    WHERE d.queue = :ledger AND d.reversed_at IS NULL AND d.decided_at >= :at
                      AND d.id NOT IN (SELECT value FROM json_each(:own))
                      AND ((d.object_kind = 'photo_set' AND d.object_id = ps.id)
                           OR EXISTS (SELECT 1 FROM workbench_decision_subjects s
                                       WHERE s.decision_id = d.id AND s.kind = 'photo_set'
                                         AND s.subject_id = ps.id))))
"""

#: The most sets an Undo's sentence names of those it kept.
MOST_KEPT_NAMED = 100

_STILL_THERE = splice(
    "SELECT 1 FROM photo_sets ps WHERE ps.id = ? AND {{STANDS}}", STANDS=not_being_deleted("ps.id")
)


@dataclass(frozen=True, slots=True)
class Created:
    id: str
    name: str
    folder_id: str
    #: The photos it takes in, and whether the task is still putting them in.
    pictures: int = 0
    filling: bool = False
    #: The ZIP file's name in the folder, where the set was created from one.
    zip: str | None = None


@dataclass(frozen=True, slots=True)
class _Chosen:
    folder_id: str
    name: str
    stills: list[str]
    #: A ZIP file's `(root_id, rel_path)` and its name, or None for the folder itself.
    archive: tuple[str, str] | None = None
    zip: str | None = None


@dataclass(frozen=True, slots=True)
class Left:
    folder_id: str
    name: str
    why: Why
    zip: str | None = None


@dataclass(frozen=True, slots=True)
class Pressed:
    """What one press came to: the sets, the folders left and why, and the receipt to undo."""

    created: tuple[Created, ...]
    left: tuple[Left, ...]
    receipt: str | None


class SetsByHand:
    """One Photo Set from each chosen folder, and the receipts that take them back."""

    name = QUEUE
    reversible = True

    def __init__(
        self,
        *,
        database: Database,
        service: PhotoSetService,
        content: ContentStore,
        access: Repository,
        recorder: Recorder,
        filling: Filling,
        queue: JobQueue,
    ) -> None:
        self._db = database
        self._service = service
        self._content = content
        self._access = access
        self._recorder = recorder
        self._filling = filling
        self._queue = queue

    async def from_folders(
        self,
        viewer: Viewer,
        folder_ids: Sequence[str],
        zips: Sequence[tuple[str, str]] = (),
    ) -> Pressed:
        """One set per folder, named after it, of the photos directly in it that this viewer may
        change, and one per ZIP file, given as its folder and its name there, of the photos in it;
        one already a set, with no photos, or out of reach is left and said."""
        chosen: list[_Chosen] = []
        left: list[Left] = []
        asked: list[tuple[str, str | None]] = [
            *((one, None) for one in dict.fromkeys(folder_ids)),
            *dict.fromkeys(zips),
        ]
        for folder_id, zip_name in asked:
            found = await (
                self._folder_chosen(viewer, folder_id)
                if zip_name is None
                else self._zip_chosen(viewer, folder_id, zip_name)
            )
            if isinstance(found, Left):
                left.append(found)
            else:
                chosen.append(found)
        created: list[Created] = []
        receipt: str | None = None
        if chosen:
            async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
                fresh = await self._not_sets_yet(connection, chosen, left)
                if fresh:
                    # The receipt first: every act of the press is written under it.
                    receipt = await self._receipt_on(connection, viewer, fresh)
                    own = await self._create_on(connection, viewer, fresh, created, receipt)
                    await extend_receipt(
                        connection,
                        receipt,
                        title=_title(fresh),
                        payload=_payload(created, own),
                        subjects=(),
                    )
        if any(one.filling for one in created):
            await self._filling.start(self._queue, by=viewer.id)
        log.info("photo_sets.created_by_hand", created=len(created), left=len(left))
        # Said in the order chosen, whichever read or write left each one.
        place = {key: at for at, key in enumerate(asked)}
        left.sort(key=lambda one: place[(one.folder_id, one.zip)])
        return Pressed(tuple(created), tuple(left), receipt)

    async def _folder_chosen(self, viewer: Viewer, folder_id: str) -> _Chosen | Left:
        folder = await self._access.get_folder(viewer, folder_id)
        if folder is None:
            return Left(folder_id, "", "not_found")
        media = await self._content.folder_media(folder_id)
        stills = list((await self._access.actionable_of(viewer, media.still_ids)).allowed)
        if not stills:
            return Left(folder_id, folder.name, "no_photos")
        return _Chosen(folder_id, folder.name, stills)

    async def _zip_chosen(self, viewer: Viewer, folder_id: str, name: str) -> _Chosen | Left:
        """The ZIP file of this name directly in the folder, named after it as an import names
        one, with its photos on disk that this viewer may change. A file gone from the disk has
        its photos marked missing, so it reads as gone, and so does one `zips_in` leaves out."""
        folder = None if "/" in name else await self._access.get_folder(viewer, folder_id)
        if folder is None:
            return Left(folder_id, name, "not_found", zip=name)
        archive = (folder.root_id, f"{folder.rel_path}/{name}" if folder.rel_path else name)
        members = await self._content.archive_members(*archive)
        present = [one.asset_id for one in members if one.status == "present"]
        if not await self._access.standing_of(viewer, present):
            return Left(folder_id, name, "not_found", zip=name)
        stills = await self._content.stills_among(present)
        allowed = list((await self._access.actionable_of(viewer, stills)).allowed)
        if not allowed:
            return Left(folder_id, name, "no_photos", zip=name)
        # Kept out before its folder left Sift, it is known by this folder's row from here on, which
        # is what lets it in.
        await is_kept_out(self._db, self._content, *archive)
        return _Chosen(folder_id, PurePosixPath(name).stem, allowed, archive=archive, zip=name)

    async def zips_in(self, viewer: Viewer, folder_id: str) -> list[tuple[str, str | None]]:
        """The ZIP files directly in a folder that this viewer is shown a picture of, by name,
        each with the Photo Set it already is, where this viewer may see that set."""
        folder = await self._access.get_folder(viewer, folder_id)
        if folder is None:
            return []
        found = await self._content.archives_in(folder_id)
        shown = await self._access.standing_of(
            viewer, [one for ids in found.values() for one in ids]
        )
        drawn = [rel for (_, rel), ids in found.items() if any(one in shown for one in ids)]
        rows = await self._db.fetch_all(_SETS_OF_ARCHIVES, (folder.root_id, json.dumps(drawn)))
        sets = {str(row["archive_rel_path"]): str(row["id"]) for row in rows}
        zips: list[tuple[str, str | None]] = []
        for rel_path in drawn:
            made = sets.get(rel_path)
            if made is not None and await self._access.visible_photo_set(viewer, made) is None:
                made = None
            zips.append((PurePosixPath(rel_path).name, made))
        return sorted(zips, key=lambda one: one[0].casefold())

    async def _not_sets_yet(
        self, connection: Connection, chosen: Sequence[_Chosen], left: list[Left]
    ) -> list[_Chosen]:
        """The folders and ZIP files chosen that no set is over yet; the others are left, said."""
        fresh: list[_Chosen] = []
        for one in chosen:
            if await self._already(connection, one):
                left.append(Left(one.folder_id, one.zip or one.name, "already", zip=one.zip))
            else:
                fresh.append(one)
        return fresh

    async def _create_on(
        self,
        connection: Connection,
        viewer: Viewer,
        chosen: Sequence[_Chosen],
        created: list[Created],
        receipt: str,
    ) -> list[str]:
        """Each set, in the press's one write: a folder within what is left of `IN_THE_PRESS` is
        filled here, a larger one is written down for the task. Answers the acts written, each
        under the press's receipt. The cover is the default one, since nobody chose it."""
        room = IN_THE_PRESS
        actor = Actor.user(viewer.id)
        acts: dict[str, str] = {}
        for one in chosen:
            made = await self._service.create_on(
                connection,
                one.name,
                origin="folder" if one.archive is None else "archive",
                folder_id=one.folder_id if one.archive is None else None,
                archive_root_id=None if one.archive is None else one.archive[0],
                archive_rel_path=None if one.archive is None else one.archive[1],
                by_user=viewer.id,
            )
            if one.zip is not None:
                await let_in_on(connection, ZipFile(one.folder_id, one.zip))
            here = len(one.stills) <= room
            if here:
                room -= len(one.stills)
                await self._service.add_on(
                    connection,
                    made.id,
                    one.stills,
                    now=int(time.time()),
                    actor=actor,
                    named=made.name,
                    acts=acts,
                    under=receipt,
                )
            await self._filling.record(
                connection,
                made.id,
                one.stills,
                done=len(one.stills) if here else 0,
                act_id=acts.get(made.id),
                user_id=viewer.id,
                receipt_id=receipt,
            )
            created.append(
                Created(made.id, made.name, one.folder_id, len(one.stills), not here, one.zip)
            )
        return list(acts.values())

    @staticmethod
    async def _already(connection: Connection, one: _Chosen) -> bool:
        """Whether a set is over this folder or ZIP file already, whoever made it."""
        if one.archive is None:
            found = await connection.execute_fetchall(_FOLDER_IS_A_SET, (one.folder_id,))
        else:
            found = await connection.execute_fetchall(_ARCHIVE_IS_A_SET, one.archive)
        return bool(list(found))

    async def _receipt_on(
        self, connection: Connection, viewer: Viewer, chosen: Sequence[_Chosen]
    ) -> str:
        """The press's receipt, before its sets: what it holds is written once they are there."""
        return await self._recorder.record_on(
            connection,
            queue=QUEUE,
            user_id=viewer.id,
            # The fold reads the title: two sets are two lines, never one "2 times".
            title=_title(chosen),
            detail=", ".join(one.name for one in chosen[:3]),
            payload=_payload((), []),
        )

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        """No pictures: the line names the sets, and each set's page shows its own."""
        del viewer, payload
        return ()

    def is_final(self, payload: str) -> bool:
        """No Undo where every set the press created has been deleted: it would undo nothing."""
        return bool(_held(payload).get(NONE_LEFT))

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> Reversal:
        """Delete the sets the press created that nobody has changed since; their photos stay."""
        held = _held(payload)
        sets = held.get("sets", [])
        acts = [str(one) for one in held.get("acts", [])]
        at_row = await self._db.fetch_one(_DECIDED_AT, (receipt_id,))
        at = 0 if at_row is None else int(at_row["decided_at"])
        going: list[str] = []
        kept: list[str] = []
        for one in sets:
            set_id = str(one.get("id") or "")
            if not set_id or await self._db.fetch_one(_STILL_THERE, (set_id,)) is None:
                continue
            # The act the task's pages wrote is the press's too, though the receipt came first.
            filled = await self._filling.act_of(set_id)
            own = json.dumps([*acts, filled] if filled else acts)
            if await self._changed_since(set_id, at, own):
                kept.append(set_id)
                continue
            going.append(set_id)
        if going:
            await self._delete_all(viewer, going)
        why = _kept_said(kept, await self._access.photo_set_names(viewer, kept[:MOST_KEPT_NAMED]))
        return Reversal(put_back=len(going), of=len(sets), said=text_of(why) or None, pieces=why)

    async def _begin_page(
        self, viewer: Viewer, page: Sequence[str], zips: dict[str, ZipFile | None]
    ) -> float:
        """One write of an Undo's first half; answers how long it held the writer."""
        actor = Actor.user(viewer.id)
        async with telling(self._db, whoever_sees("photo_set", *page), About.LIBRARY) as connection:
            began = time.monotonic()
            for one in page:
                # The receipt, drawn as undone, is the line: no "deleted" beside it.
                await self._service.begin_delete_on(
                    connection, one, actor=actor, recorded=False, kept_out=zips[one]
                )
        return (time.monotonic() - began) * 1000

    async def _delete_all(self, viewer: Viewer, going: Sequence[str]) -> None:
        """Every set taken off the walls in paced pages, then deleted here where they are few, by
        the task where they are not."""
        zips = {one: await zip_of_set(self._db, self._content, one) for one in going}
        pacer = PagePacer(PRESS_FIRST_PAGE, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        start = 0
        while start < len(going):
            page = going[start : start + pacer.size]
            start += len(page)
            pacer.held(await self._begin_page(viewer, page, zips))
        few = len(going) <= UNDO_SETS_IN_THE_PRESS
        if few and await self._service.pictures_in(going) <= UNDO_PHOTOS_IN_THE_PRESS:
            pictures = delete_pacer()
            for one in going:
                await self._delete_now(viewer, one, recorded=False, pacer=pictures)
        else:
            await deleting.start(self._queue, by=viewer.id)

    async def delete(self, viewer: Viewer, photo_set_id: str) -> None:
        """Delete one set as its own act; a ZIP file's is not created again by the next scan."""
        kept_out = await zip_of_set(self._db, self._content, photo_set_id)
        await self._delete_now(viewer, photo_set_id, kept_out=kept_out)

    async def _delete_now(
        self,
        viewer: Viewer,
        photo_set_id: str,
        *,
        recorded: bool = True,
        kept_out: ZipFile | None = None,
        pacer: PagePacer | None = None,
    ) -> None:
        """The delete inside the request. Once begun it is off the walls, so one that fails part
        way goes to the task rather than waiting there for the next start."""
        try:
            await self._service.delete(
                photo_set_id,
                actor=Actor.user(viewer.id),
                recorded=recorded,
                kept_out=kept_out,
                pacer=pacer,
            )
        except Exception as failed:
            if not await self._service.being_deleted(photo_set_id):
                raise
            log.warning("photo_sets.delete_handed_on", error_kind=type(failed).__name__)
            await deleting.start(self._queue, by=viewer.id)

    async def _changed_since(self, set_id: str, at: int, own: str) -> bool:
        """Whether the set was shared, tagged or acted on by anything but its own press."""
        if await self._access.grants_on(ObjectType.PHOTO_SET, set_id):
            return True
        changed = await self._db.fetch_one(
            _CHANGED_SINCE, {"set": set_id, "ledger": LEDGER_QUEUE, "at": at, "own": own}
        )
        return changed is not None

    def worded(self, recorded: Recorded) -> Worded | None:
        """The History line of the press, for one set by its name and for several by their count."""
        sets = _held(recorded.payload).get("sets", [])
        if not sets:
            return None
        if len(sets) == 1:
            one = sets[0]
            named = Named(
                kind="photo_set", id=str(one.get("id")), recorded=one.get("name"), kind_said=True
            )
            return Worded(said=(DOER, " created ", named, _from([one.get("zip")])))
        said = f" created {_sets(len(sets))}"  # nosemgrep: sift-no-asset-sql-outside-kernel
        return Worded(said=(DOER, said + _from([one.get("zip") for one in sets])))


def _payload(created: Sequence[Created], own: list[str]) -> str:
    """The receipt as Undo reads it: the sets the press created and the acts written on them."""
    sets = [
        {"id": one.id, "name": one.name, "folder_id": one.folder_id}
        | ({} if one.zip is None else {"zip": one.zip})
        for one in created
    ]
    return json.dumps({"sets": sets, "acts": own})


def _title(created: Sequence[_Chosen | Created]) -> str:
    came = _from([one.zip for one in created])
    if len(created) == 1:
        return f"Created the Photo Set {created[0].name}{came}"
    return f"Created {_sets(len(created))}{came}"  # nosemgrep: sift-no-asset-sql-outside-kernel


def _from(zips: Sequence[str | None]) -> str:
    """Where the sets came from, by whether each had a ZIP file's name."""
    some = sum(1 for one in zips if one)
    if len(zips) == 1:
        return " from a .zip file" if some else " from a folder"
    if some == len(zips):
        return " from .zip files"
    mixed = " from folders and .zip files"  # nosemgrep: sift-no-asset-sql-outside-kernel
    return mixed if some else " from folders"  # nosemgrep: sift-no-asset-sql-outside-kernel


def _sets(count: int) -> str:
    return "1 Photo Set" if count == 1 else f"{count:,} Photo Sets"


def _kept_said(kept: Sequence[str], names: Mapping[str, str]) -> Line:
    """Why Undo left some sets, or nothing where it took them all: each set by its name now, linked,
    a long list folded, and by their count where this viewer may be told no name."""
    if not kept:
        return ()
    ending = "the Photo Set" if len(kept) == 1 else "the Photo Sets"
    named: list[Kinded] = [
        ("photo_set", thing("photo_set", one, names[one])) for one in kept if one in names
    ]
    unnamed = len(kept) - len(named)
    if named and unnamed:
        named.append(("photo_set", Piece(f"{unnamed:,} more")))
    which = capitalized(things_named(named, kind_said=True)) if named else said(_sets(len(kept)))
    were = "was" if len(kept) == 1 else "were"
    return said(which, f" {were} changed since, so Sift kept {ending}.")


def _held(payload: str) -> dict[str, list[dict[str, str]]]:
    try:
        found = json.loads(payload)
    except (TypeError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


#: Held as a part so nothing imports this slice to reach it.
BY_HAND: Part[SetsByHand] = Part("photo_sets_by_hand")
