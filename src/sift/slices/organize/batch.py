# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path
from typing import Literal, Protocol

from sift.kernel import lanes
from sift.kernel.access import Repository, Viewer
from sift.kernel.access.sentences import names_before
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.db import Database
from sift.kernel.jobs import STOP_TO_CANCEL, JobContext, JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.ledger import extend_receipt
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path
from sift.kernel.naming import MOST_COLLISIONS, Facts, fill, numbered, without_unsafe
from sift.kernel.storage_waits import NOT_ANSWERING
from sift.kernel.vocabulary import RENAME_QUEUE, Subject
from sift.kernel.workbench import (
    DOER,
    Named,
    Preview,
    Recorded,
    Recorder,
    Reversal,
    Worded,
    payload_held,
)
from sift.slices.organize.asking import ask
from sift.slices.organize.held import TASK_WAIT_SECONDS, waiting_for_held
from sift.slices.organize.service import (
    SEVERAL_COPIES,
    SEVERAL_COPIES_EACH,
    HeldOpen,
    LeftAlone,
    Organizer,
    OrganizeRefused,
    Place,
    check_filename,
    rename_receipt,
)

log = get_logger(__name__)

OnClash = Literal["number", "skip"]

State = Literal["renamed", "numbered", "same", "taken", "twice", "refused"]

MOST_FILES = 1000

MOST_WHILE_WAITING = 200

PREVIEW_ROWS = 100

QUEUE = RENAME_QUEUE

RENAME_BATCH = "organize_rename_batch"

WORDS: dict[str, str] = {
    "name": "The current filename, without its extension.",
    "n": "The file's number in this batch, such as 1, 2, 3.",
    "creator": "The file's username. This is empty if it doesn't have one.",
    "site": "The Site of the file's username. This is empty if it doesn't have one.",
    "title": "The file's title. This is empty if it doesn't have one.",
    "date": "The date you added the file to your library, such as 2026-08-13.",
    "time": "The time you added the file, such as 14-05.",
    "posted": "The file's release date, such as 2026-08-13. This is empty if Sift doesn't have"
    " one.",
    "id": "The Site's code for the file. This is empty if Sift doesn't have one.",
}


@dataclass(frozen=True, slots=True)
class Planned:
    asset_id: str
    before: str
    after: str
    state: State
    reason: str | None = None
    location_id: str | None = None

    @property
    def moves(self) -> bool:
        return self.state in ("renamed", "numbered")


@dataclass(frozen=True, slots=True)
class Plan:
    rows: tuple[Planned, ...]
    remote: bool = False

    def count(self, *states: State) -> int:
        return sum(1 for row in self.rows if row.state in states)

    @property
    def moving(self) -> int:
        return self.count("renamed", "numbered")

    @property
    def as_task(self) -> bool:
        return self.moving > MOST_WHILE_WAITING or (self.remote and self.moving > 0)


@dataclass(frozen=True, slots=True)
class Kept:
    asset_id: str
    name: str
    reason: str


@dataclass(frozen=True, slots=True)
class Applied:
    renamed: int = 0
    skipped: int = 0
    receipt_id: str | None = None
    job_id: str | None = None
    reason: str | None = None
    first: tuple[str, str] | None = None
    kept: tuple[Kept, ...] = ()

    @property
    def kept_because(self) -> str | None:
        shared = len(self.kept) > 1 and {one.reason for one in self.kept} == {SEVERAL_COPIES}
        return SEVERAL_COPIES_EACH if shared else None


@dataclass(slots=True)
class Done:
    moves: list[str] = field(default_factory=list)
    renamed: list[tuple[str, str]] = field(default_factory=list)
    was: dict[str, str] = field(default_factory=dict)
    skipped: int = 0
    reason: str | None = None
    stopped_at: int | None = None
    unreached: int = 0
    receipt_id: str | None = None
    receipt_from: int = 0
    kept: list[Kept] = field(default_factory=list)
    fresh: list[str] = field(default_factory=list)


@dataclass(slots=True)
class _Folder:
    held: set[str]
    claimed: set[str] = field(default_factory=set)


def _folded(name: str) -> str:
    return name.casefold()


def _listing(directory: Path) -> set[str]:
    try:
        with os.scandir(system_path(directory)) as entries:
            return {_folded(entry.name) for entry in entries}
    except OSError:
        return set()


def plan(
    places: Sequence[tuple[str, Place | LeftAlone]],
    stems: dict[str, str],
    folders: dict[Path, set[str]],
    *,
    on_clash: OnClash,
) -> Plan:
    state = {directory: _Folder(held=set(names)) for directory, names in folders.items()}
    rows: list[Planned] = []
    remote = False
    for asset_id, place in places:
        if isinstance(place, LeftAlone):
            named = place.filename
            rows.append(Planned(asset_id, named, named, "refused", place.reason))
            continue
        location = place.location
        before = location.filename
        remote = remote or place.remote
        stem = stems.get(asset_id, "")
        suffix = Path(before).suffix
        wanted = f"{stem}{suffix}" if stem else before
        folder = state.setdefault(place.directory, _Folder(held=set()))
        row = _one(asset_id, location.id, before, wanted, stem, suffix, folder, on_clash)
        if row.moves:
            folder.held.discard(_folded(before))
            folder.held.add(_folded(row.after))
            folder.claimed.add(_folded(row.after))
        rows.append(row)
    return Plan(rows=tuple(rows), remote=remote)


def _one(
    asset_id: str,
    location_id: str,
    before: str,
    wanted: str,
    stem: str,
    suffix: str,
    folder: _Folder,
    on_clash: OnClash,
) -> Planned:
    if _folded(wanted) == _folded(before):
        return Planned(asset_id, before, before, "same", location_id=location_id)
    try:
        wanted = check_filename(wanted)
    except OrganizeRefused as refused:
        return Planned(asset_id, before, before, "refused", str(refused), location_id)
    if _folded(wanted) not in folder.held:
        return Planned(asset_id, before, wanted, "renamed", location_id=location_id)
    clash: State = "twice" if _folded(wanted) in folder.claimed else "taken"
    if on_clash == "number":
        for nth in range(1, MOST_COLLISIONS + 1):
            candidate = f"{numbered(stem, nth)}{suffix}"
            if _folded(candidate) == _folded(before):
                return Planned(asset_id, before, before, "same", location_id=location_id)
            if _folded(candidate) not in folder.held:
                return Planned(asset_id, before, candidate, "numbered", location_id=location_id)
    return Planned(asset_id, before, before, clash, location_id=location_id)


class ReadsNamingFacts(Protocol):
    async def naming_facts(self, asset_ids: Sequence[str]) -> dict[str, dict[str, object]]: ...


async def library_facts(
    organizer: ReadsNamingFacts, placed: Sequence[tuple[str, Place]], *, first: int = 1
) -> dict[str, Facts]:
    rows = await organizer.naming_facts([asset_id for asset_id, _ in placed])
    facts: dict[str, Facts] = {}
    for nth, (asset_id, place) in enumerate(placed, start=first):
        found = rows.get(asset_id, {})
        added = found.get("added_at")
        facts[asset_id] = Facts(
            site=_text(found.get("site")),
            username=_text(found.get("creator")),
            original=Path(place.location.filename).stem,
            when=datetime.fromtimestamp(int(added), UTC) if isinstance(added, int) else None,
            id=_text(found.get("site_code")),
            n=nth,
            title=_text(found.get("title")),
            posted=_day(found.get("release_date")),
        )
    return facts


def _text(value: object) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def _day(value: object) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


Touched = Callable[[Sequence[str]], Awaitable[None]]


class BatchRenamer:
    def __init__(
        self,
        organizer: Organizer,
        database: Database,
        recorder: Recorder,
        *,
        touched: Touched,
        queue: JobQueue | None = None,
    ) -> None:
        self._organizer = organizer
        self._db = database
        self._recorder = recorder
        self._touched = touched
        self._queue = queue

    async def plan(
        self,
        asset_ids: Sequence[str],
        template: str,
        *,
        on_clash: OnClash,
        actor: Viewer,
        first: int = 1,
        location_id: str | None = None,
    ) -> Plan:
        wanted = list(dict.fromkeys(asset_ids))
        places = await self._organizer.places(wanted, actor=actor, location_id=location_id)
        ordered = [(one, places[one]) for one in wanted]
        placed = [(one, place) for one, place in ordered if isinstance(place, Place)]
        facts = await library_facts(self._organizer, placed, first=first)
        stems = {one: fill(template, facts[one]) for one, _ in placed}
        directories = {place.directory for _, place in placed}
        folders = {
            directory: await ask(directory, partial(_listing, directory))
            for directory in sorted(directories)
        }
        return plan(ordered, stems, folders, on_clash=on_clash)

    async def apply(
        self,
        asset_ids: Sequence[str],
        template: str,
        *,
        on_clash: OnClash,
        actor: Viewer,
        location_id: str | None = None,
    ) -> Applied:
        planned = await self.plan(
            asset_ids, template, on_clash=on_clash, actor=actor, location_id=location_id
        )
        if planned.moving == 0:
            return Applied(
                skipped=len(planned.rows) - planned.count("same"), kept=_refused(planned)
            )
        if planned.as_task and self._queue is not None:
            job_id = await self._queue.enqueue(
                RENAME_BATCH,
                {
                    "actor_id": actor.id,
                    "asset_ids": list(dict.fromkeys(asset_ids)),
                    "template": without_unsafe(template),
                    "on_clash": on_clash,
                    **({} if location_id is None else {"location_id": location_id}),
                },
                max_attempts=1,
                requested_by=actor.id,
            )
            return Applied(job_id=job_id, kept=_refused(planned))
        return await self.carry_out(planned, template, actor=actor)

    async def carry_out(
        self,
        planned: Plan,
        template: str,
        *,
        actor: Viewer,
        progress: Callable[[int, int], Awaitable[bool]] | None = None,
    ) -> Applied:
        done = await self.stretch(planned, template, actor=actor, progress=progress)
        return replace(self.finish(done), kept=(*_refused(planned), *done.kept))

    async def stretch(
        self,
        planned: Plan,
        template: str,
        *,
        actor: Viewer,
        progress: Callable[[int, int], Awaitable[bool]] | None = None,
        done: Done | None = None,
    ) -> Done:
        done = done or Done()
        moving = [(at, row) for at, row in enumerate(planned.rows) if row.moves]
        try:
            for reached, (at, row) in enumerate(moving, start=1):
                try:
                    organized = await self._organizer.rename(
                        row.asset_id,
                        new_name=row.after,
                        actor=actor,
                        location_id=row.location_id,
                        batched=True,
                    )
                except OrganizeRefused as refused:
                    done.skipped += 1
                    done.reason = done.reason or str(refused)
                    done.kept.append(Kept(row.asset_id, row.before, str(refused)))
                except lanes.StoppedAnswering:
                    done.skipped += 1
                    done.reason = done.reason or NOT_ANSWERING
                    done.kept.append(Kept(row.asset_id, row.before, NOT_ANSWERING))
                else:
                    done.was[organized.asset_id] = row.before
                    await self._noted(
                        done, organized.move_id, (organized.asset_id, organized.filename),
                        template, actor,
                    )  # fmt: skip
                if progress is not None and not await progress(reached, len(moving)):
                    if reached < len(moving):
                        done.stopped_at = at + 1
                        done.unreached = len(moving) - reached
                    break
        finally:
            if done.fresh:
                await self._touched(done.fresh)
        return done

    def finish(self, done: Done) -> Applied:
        skipped = done.skipped + done.unreached
        log.info("organize.renamed_batch", renamed=len(done.renamed), skipped=skipped)
        return Applied(
            renamed=len(done.renamed),
            skipped=skipped,
            receipt_id=done.receipt_id,
            reason=done.reason,
            first=done.renamed[0] if done.renamed else None,
        )

    async def _noted(
        self, done: Done, move_id: str, renamed: tuple[str, str], template: str, actor: Viewer
    ) -> None:
        done.moves.append(move_id)
        done.renamed.append(renamed)
        done.fresh.append(renamed[0])
        subject = Subject(kind="asset", id=renamed[0], name=renamed[1])
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            title, payload = _said(done, template)
            if done.receipt_id is not None and await extend_receipt(
                connection, done.receipt_id, title=title, payload=payload, subjects=[subject]
            ):
                return
            done.receipt_from = len(done.moves) - 1
            title, payload = _said(done, template)
            done.receipt_id = await self._recorder.record_on(
                connection,
                queue=QUEUE,
                user_id=actor.id,
                title=title,
                detail="Undo changes every filename back.",
                payload=payload,
                subjects=[subject],
                verb="renamed",
            )


def _refused(planned: Plan) -> tuple[Kept, ...]:
    return tuple(
        Kept(row.asset_id, row.before, row.reason or "")
        for row in planned.rows
        if row.state == "refused"
    )


def _said(done: Done, template: str) -> tuple[str, str]:
    moves = done.moves[done.receipt_from :]
    was = {one: done.was[one] for one, _ in done.renamed[done.receipt_from :] if one in done.was}
    return rename_receipt(moves, was, template)


KEPT_SINCE = "because something changed after the rename"


def undone_in_part(put_back: int, of: int, open_now: str | None = None) -> str | None:
    if put_back == of:
        return None
    why = f". {open_now}" if open_now else f", {KEPT_SINCE}."
    if put_back == 0:
        return f"Sift couldn't change any of the {of:,} filenames back{why}"
    return (
        f"Sift changed {put_back:,} of {of:,} filenames back. The others keep their"
        f" current names{why}"
    )


class BatchRenameReceipts:
    name = QUEUE
    reversible = True

    def __init__(self, organizer: Organizer, *, touched: Touched) -> None:
        self._organizer = organizer
        self._touched = touched

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> Reversal:
        with waiting_for_held():
            return await self._put_back(viewer, moves_of(payload))

    async def _put_back(self, viewer: Viewer, moves: Sequence[str]) -> Reversal:
        put_back: list[str] = []
        refused: list[OrganizeRefused] = []
        for move_id in reversed(moves):
            try:
                undone = await self._organizer.undo(move_id, actor=viewer)
            except OrganizeRefused as refusal:
                refused.append(refusal)
                continue
            put_back.append(undone.asset_id)
        if put_back:
            await self._touched(put_back)
        log.info("organize.batch_undone", put_back=len(put_back), refused=len(refused))
        held = [one.counted for one in refused if isinstance(one, HeldOpen)]
        open_now = held[0] if held and len(held) == len(refused) else None
        return Reversal(
            put_back=len(put_back),
            of=len(moves),
            said=str(refused[0])
            if len(refused) == len(moves) == 1
            else undone_in_part(len(put_back), len(moves), open_now),
        )

    def worded(self, recorded: Recorded) -> Worded | None:
        count = len(moves_of(recorded.payload))
        if count == 0:
            return None
        if count == 1:
            return _one_said(recorded)
        return Worded(said=(DOER, f" renamed {count:,} files together"))


def _one_said(recorded: Recorded) -> Worded:
    subject = next((one for one in recorded.subjects if one.kind == "asset"), None)
    if subject is None:
        return Worded(said=(DOER, " renamed ", Named(kind="asset", id="")))
    file = Named(kind="asset", id=subject.id, recorded=subject.name, name_then=True)
    was = names_before(recorded.held()).get(subject.id)
    return Worded(said=(DOER, " renamed ", *((f"{was} to ",) if was else ()), file))


def moves_of(payload: str) -> list[str]:
    moves = payload_held(payload).get("moves")
    if not isinstance(moves, list):
        return []
    return [one for one in moves if isinstance(one, str) and one]


def register_handlers(
    *,
    organizer: Organizer,
    database: Database,
    recorder: Recorder,
    access: Repository,
    touched: Touched,
) -> None:
    renamer = BatchRenamer(organizer, database, recorder, touched=touched)

    async def handle(context: JobContext) -> None:
        with waiting_for_held(TASK_WAIT_SECONDS):
            await rename_batch(context, renamer=renamer, access=access)

    register_handler(RENAME_BATCH, handle, name="Renaming files", family=Family.OTHER)


async def rename_batch(context: JobContext, *, renamer: BatchRenamer, access: Repository) -> None:
    actor_id = context.require_str(
        "actor_id", "Sift couldn't tell who started this task. Start the task again."
    )
    template = context.require_str("template", "This task needs the template to fill.")
    raw_ids = context.payload.get("asset_ids")
    asset_ids = (
        [one for one in raw_ids if isinstance(one, str)] if isinstance(raw_ids, list) else []
    )
    on_clash: OnClash = "skip" if context.payload.get("on_clash") == "skip" else "number"
    actor = await access.load_viewer(actor_id, show_hidden=True)
    if actor is None:
        await context.set_note(
            "The person who started this task doesn't exist anymore, so Sift didn't change anything."
        )
        return
    first = _counted(context.payload.get("first"), 1)
    copy = context.payload.get("location_id")
    planned = await renamer.plan(
        asset_ids,
        template,
        on_clash=on_clash,
        actor=actor,
        first=first,
        location_id=copy if isinstance(copy, str) else None,
    )
    await context.set_units(planned.moving)

    async def progress(done: int, of: int) -> bool:
        await context.report_progress(done / of)
        return context.stopping() is None

    done = await renamer.stretch(
        planned, template, actor=actor, progress=progress, done=_done_of(context.payload)
    )
    if done.stopped_at is not None and context.stopping() != STOP_TO_CANCEL:
        renamed = Applied(renamed=len(done.renamed), skipped=done.skipped, reason=done.reason)
        await context.carry_forward(_carried(context.payload, planned, done, first), _note(renamed))
    await context.set_note(_note(renamer.finish(done)))


def _counted(value: object, least: int) -> int:
    return value if isinstance(value, int) and value >= least else least


def _done_of(payload: dict[str, object]) -> Done:
    moves = payload.get("moves")
    renamed = payload.get("renamed")
    reason = payload.get("reason")
    receipt_id = payload.get("receipt_id")
    return Done(
        receipt_id=receipt_id if isinstance(receipt_id, str) and receipt_id else None,
        receipt_from=_counted(payload.get("receipt_from"), 0),
        moves=[one for one in moves if isinstance(one, str)] if isinstance(moves, list) else [],
        renamed=[
            (str(pair[0]), str(pair[1]))
            for pair in (renamed if isinstance(renamed, list) else [])
            if isinstance(pair, list) and len(pair) == 2
        ],
        was=names_before(payload),
        skipped=_counted(payload.get("skipped"), 0),
        reason=reason if isinstance(reason, str) else None,
    )


def _carried(
    payload: dict[str, object], planned: Plan, done: Done, first: int
) -> dict[str, object]:
    at = done.stopped_at or len(planned.rows)
    placed_before = sum(1 for row in planned.rows[:at] if row.location_id is not None)
    return {
        **payload,
        "asset_ids": [row.asset_id for row in planned.rows[at:]],
        "first": first + placed_before,
        "moves": done.moves,
        "renamed": [[asset_id, name] for asset_id, name in done.renamed],
        "was": done.was,
        "skipped": done.skipped,
        "reason": done.reason,
        "receipt_id": done.receipt_id,
        "receipt_from": done.receipt_from,
    }


def _note(applied: Applied) -> str:
    files = "file" if applied.renamed == 1 else "files"
    said = f"Renamed {applied.renamed:,} {files}."
    if applied.skipped:
        said += (
            " 1 file kept its name."
            if applied.skipped == 1
            else f" {applied.skipped:,} files kept their names."
        )
    return said


__all__ = [
    "MOST_FILES",
    "MOST_WHILE_WAITING",
    "PREVIEW_ROWS",
    "QUEUE",
    "RENAME_BATCH",
    "WORDS",
    "Applied",
    "BatchRenameReceipts",
    "BatchRenamer",
    "Kept",
    "OnClash",
    "Plan",
    "Planned",
    "State",
    "library_facts",
    "plan",
    "register_handlers",
]
