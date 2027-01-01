# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deleting a large folder from the disk, as a task: the press is answered once the folder is
checked, and its files go here, a page at a time, where the Task Queue shows it.

**It deletes what was in the folder when it was asked to, and nothing that came later.** The files
are written down with the task, each with its copies there: it may wait behind another delete, or
start again days later, and by then a file may have been put in the folder, or the folder made
again under the same name.

**A page is finished once it is begun.** A cancel ends a task's work wherever it is, which here
would be between a file going from the disk and Sift forgetting it, so the page runs to its end
first. What went is counted in the task's own folder, page by page, so a stop loses no count.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.job_lines import MOST_KEPT, SAID, Kept, Run, kept, plain
from sift.kernel.jobs import (
    STOP_TO_CANCEL,
    Ended,
    Ending,
    JobContext,
    JobFailedPermanently,
    JobQueue,
    JobState,
    register_handler,
)
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.kernel.seams import ForgetGoneSeam
from sift.slices.delete.outcome import FolderCleared, Removal, WhyKept
from sift.slices.delete.refusals import DeleteRefused, NotFound, why_kept
from sift.slices.delete.service import Deleter
from sift.slices.delete.task import SoFar, held_copies, held_of, note_of, said_of
from sift.slices.delete.unlinking import HeldWait, held_by_sift, held_open

log = get_logger(__name__)

DELETE_FOLDER: Final = "delete_folder"

_NAME: Final = "Deleting a folder"

#: What went so far, in the task's own folder.
_COUNT: Final = "deleted.json"

#: How many of its files a row may take the name of a deleted folder from.
_NAMED_BY: Final = 20

#: How many of the newest folder deletes a press looks among for one that covers it.
_LOOKED_AMONG: Final = 100

_NO_LONGER_AN_ADMIN: Final = (
    "The person who started this isn't an admin anymore, so Sift stopped deleting."
)

#: Each file of a folder, by id, with the ids of its copies there.
Files = Mapping[str, Sequence[str]]


async def start(
    queue: JobQueue,
    folder_id: str,
    *,
    files: Files,
    inside: Sequence[str],
    deleter: Deleter,
    actor: Viewer,
) -> str:
    """Hand a checked folder to the task; the task's id, or that of one waiting or under way that
    deletes all of these files already. `inside` are the folders under it, for the saved filters
    that name them."""
    for job in await queue.newest_of(DELETE_FOLDER, limit=_LOOKED_AMONG):
        if (
            job.state in (JobState.QUEUED, JobState.RUNNING)
            and job.payload.get("folder_id") == folder_id
            and _covers(job.payload["files"], files)
        ):
            return job.id
    copies = {asset_id: len(there) for asset_id, there in files.items()}
    title: list[Run] = [
        "Delete ",
        Kept("folder", folder_id, "a folder", tuple(sorted(files)[:_NAMED_BY])),
        *said_of(
            len(files),
            sum(copies.values()),
            " and the {n} file inside",
            " and the {n} files inside",
            held=await deleter.held_among(list(files)),
            held_copies=await held_copies(copies, deleter),
        ),
    ]
    return await queue.enqueue(
        DELETE_FOLDER,
        {
            "actor_id": actor.id,
            # Checked again as the task starts, with Hidden as it stood at the press.
            "show_hidden": actor.show_hidden,
            "folder_id": folder_id,
            "inside": list(inside),
            "files": {asset_id: list(copies) for asset_id, copies in files.items()},
            "total": len(files),
            "title": plain(title),
            **kept(title=title),
        },
        requested_by=actor.id,
        dedupe=True,
    )


def _covers(given: Files, files: Files) -> bool:
    return all(set(copies) <= set(given.get(asset_id, ())) for asset_id, copies in files.items())


@dataclass
class _Count:
    """What a folder's delete has come to over every stretch of it."""

    at: Path
    deleted: int = 0
    #: How many of those each person's Hidden held, by their id.
    held: Counter[str] = field(default_factory=Counter)
    #: The copies those files had in the folder, and how many of them each person's Hidden held.
    copies: int = 0
    held_copies: Counter[str] = field(default_factory=Counter)
    #: The page in hand: written before its first file goes, struck off once it is counted.
    page: list[str] = field(default_factory=list)

    @classmethod
    def read(cls, at: Path, payload: Mapping[str, Any]) -> _Count:
        """As the last stretch left it, or as the row says of a task tried again."""
        try:
            kept_as = json.loads(at.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept_as = payload
        page = kept_as.get("page")
        deleted, held = kept_as.get("deleted", 0), kept_as.get("held", {})
        return cls(
            at,
            deleted,
            Counter(held),
            # A task begun before copies were counted says its files alone.
            kept_as.get("copies", deleted),
            Counter(kept_as.get("held_copies", held)),
            [str(one) for one in page] if isinstance(page, list) else [],
        )

    def said(self) -> dict[str, Any]:
        return {
            "deleted": self.deleted,
            "held": dict(self.held),
            "copies": self.copies,
            "held_copies": dict(self.held_copies),
        }

    async def write(self) -> None:
        body = json.dumps({**self.said(), "page": self.page})
        await asyncio.to_thread(_write_whole, self.at, body)


def _write_whole(at: Path, body: str) -> None:
    beside = at.with_suffix(".new")
    beside.write_text(body, encoding="utf-8", newline="\n")
    beside.replace(at)


@dataclass(frozen=True, slots=True)
class _Ended:
    """How a stretch ended: what its row says and keeps, and why it failed where it did."""

    note: Sequence[Run]
    failed: Sequence[Run] | None = None
    #: Some of its files went and some stayed.
    partly: bool = False
    keeps: Mapping[str, Any] = field(default_factory=dict)
    stayed: Sequence[str] = ()
    handed_back: bool = False

    def added(self) -> dict[str, Any]:
        return {
            **self.keeps,
            **kept(note=self.note, error=self.failed or (), which=("asset", self.stayed)),
        }


async def delete_folder(
    context: JobContext,
    *,
    deleter: Deleter,
    access: Repository,
    forgets: Callable[[], ForgetGoneSeam],
) -> Ended | None:
    """Carry out a folder delete handed to a task. Canceled, it keeps what it did and says
    so; a pause, or Sift stopping, leaves the files not yet reached for its next run."""
    called_off = asyncio.Event()
    stretch = asyncio.create_task(
        _stretch(context, called_off, deleter=deleter, access=access, forgets=forgets)
    )
    try:
        ended = await asyncio.shield(stretch)
        # Handed back, the next run goes on from the count, and says what it did itself.
        added = ended.keeps if ended.handed_back else _with_title(context, ended.added())
        await context.keep(added)
        await context.set_note(plain(ended.note))
    except asyncio.CancelledError:
        called_off.set()
        ended = await stretch
        await context.say_canceled(_with_title(context, ended.added()), plain(ended.note))
        raise
    if ended.handed_back:
        context.put_down()
    if ended.failed is not None:
        raise JobFailedPermanently(plain(ended.failed))
    return Ended(Ending.PARTLY) if ended.partly else None


def _with_title(context: JobContext, added: dict[str, Any]) -> dict[str, Any]:
    """The lines a stretch ends with, beside the title the row already keeps."""
    said = context.payload.get(SAID)
    title = said.get("title") if isinstance(said, dict) else None
    return {**added, SAID: {**({"title": title} if title else {}), **added.get(SAID, {})}}


async def _stretch(
    context: JobContext,
    called_off: asyncio.Event,
    *,
    deleter: Deleter,
    access: Repository,
    forgets: Callable[[], ForgetGoneSeam],
) -> _Ended:
    """One run at the folder, as far as a stop or its end."""
    actor_id = context.require_str(
        "actor_id", "Sift couldn't tell who started this task. Start the task again."
    )
    folder_id = context.require_str("folder_id", "This task needs a folder.")
    actor = await access.load_viewer(
        actor_id, show_hidden=context.payload.get("show_hidden") is True
    )
    files: Files = context.payload["files"]
    count = await _counted_before(context, files, deleter)
    if actor is None or not actor.is_admin:
        said = [*_went(count), " "] if count.deleted else []
        return _Ended([*said, _NO_LONGER_AN_ADMIN], keeps=count.said())
    most = max(len(files), 1)
    await context.set_units(most)

    async def starting(page: list[str]) -> None:
        count.page = page
        await count.write()

    async def progress(_reached: int, gone: list[str]) -> bool:
        await _counted(count, _copies_of(gone, files), deleter)
        await counting.say(count.deleted)
        return going_on()

    def going_on() -> bool:
        return context.stopping() is None and not called_off.is_set()

    async def waiting(held: Sequence[str], by_sift: bool) -> None:
        await counting.waiting(count.deleted, len(held), by_sift)

    before = count.deleted
    hidden = bool(count.held or await deleter.held_among(list(files)))
    counting = SoFar(context, most, "disk", hidden)
    try:
        cleared = await deleter.clear_folder(
            folder_id,
            actor=actor,
            only=files,
            resumed=before > 0,
            starting=starting,
            progress=progress,
            wait=HeldWait(going_on, waiting),
        )
    except DeleteRefused as refused:
        if not (isinstance(refused, NotFound) and await deleter.folder_is_gone(folder_id)):
            said = [*_went(count), f" {refused}"]
            nothing_went = count.deleted == 0
            failed = said if nothing_went else None
            return _Ended(said, failed, not nothing_went, keeps=count.said())
        if count.deleted == 0:
            return _Ended(["That folder isn't in Sift anymore."])
        # The stretch before a stop had taken the folder itself.
        cleared = FolderCleared(files=0, directories=0, left_behind=False)
    handed_back = bool(cleared.left) and context.stopping() != STOP_TO_CANCEL
    if not (cleared.left or cleared.kept or cleared.added or cleared.changed):
        await _forget_the_folder(context, folder_id, forgets(), actor)
    ended = await _ended(cleared, count, deleter=deleter, access=access, actor=actor)
    log.info("delete.folder_task_ended", deleted=count.deleted, left=len(cleared.left))
    going_on_later = _Ended(ended.note, keeps=count.said(), handed_back=True)
    return going_on_later if handed_back else ended


async def _counted_before(context: JobContext, files: Files, deleter: Deleter) -> _Count:
    """What the stretches before this one came to."""
    count = await asyncio.to_thread(_Count.read, context.workspace / _COUNT, context.payload)
    if count.page:
        # Cut short in this page: what is no longer there went, and the rest is met again.
        gone = await deleter.gone_from({one: files.get(one, []) for one in count.page})
        await _counted(count, _copies_of(gone, files), deleter)
    return count


async def _forget_the_folder(
    context: JobContext, folder_id: str, forgets: ForgetGoneSeam, actor: Viewer
) -> None:
    """The folder gone from what names it, with the folders that were under it."""
    inside = context.payload.get("inside")
    also = [str(one) for one in inside] if isinstance(inside, list) else []
    await forgets.forget_gone("folder", folder_id, name=None, by=actor, also=also)


def _copies_of(gone: Sequence[str], files: Files) -> dict[str, int]:
    """How many copies each of these files had in the folder when its delete was asked for."""
    return {one: len(files.get(one, ())) for one in gone}


async def _counted(count: _Count, gone: Mapping[str, int], deleter: Deleter) -> None:
    count.deleted += len(gone)
    count.held.update(await deleter.held_among(list(gone)))
    count.copies += sum(gone.values())
    count.held_copies.update(await held_copies(gone, deleter))
    count.page = []
    await count.write()


def _went(count: _Count) -> list[Run]:
    if count.deleted == 0:
        return ["Nothing was deleted."]
    return said_of(
        count.deleted,
        count.copies,
        "Deleted {n} file from disk.",
        "Deleted {n} files from disk.",
        held=count.held,
        held_copies=count.held_copies,
    )


async def _ended(
    cleared: FolderCleared, count: _Count, *, deleter: Deleter, access: Repository, actor: Viewer
) -> _Ended:
    """The row of a stretch that ran to its end or to a stop."""
    why: dict[str, WhyKept] = {
        one: "in_use" if held_open(error) else "other" for one, error in cleared.kept.items()
    }
    errors = list(cleared.kept.values())
    reason, many = why_kept(errors) if errors else (None, None)
    shown = await access.standing_of(actor, list(why)[:MOST_KEPT]) if why else {}
    removal = Removal(
        count.deleted,
        len(why),
        reason,
        many,
        False,
        in_use=sum(one == "in_use" for one in why.values()),
        in_use_by_sift=held_by_sift(errors),
        stayed=tuple(one for one, concealed in shown.items() if not concealed),
        kept=why,
    )
    held = {**await held_of(deleter, removal), "went": count.held}
    held["left"] = await deleter.held_among(cleared.left)
    note = note_of(removal, "disk", left=len(cleared.left), held=held, went=_went(count))
    for stayed, one, more in (
        (
            cleared.added,
            " Sift kept {n} file that someone added to the folder after you started.",
            " Sift kept {n} files that someone added to the folder after you started.",
        ),
        (
            cleared.changed,
            " Sift kept {n} file that changed after the last scan.",
            " Sift kept {n} files that changed after the last scan.",
        ),
    ):
        if stayed:
            note += said_of(
                len(stayed),
                sum(stayed.values()),
                one,
                more,
                held=await deleter.held_among(list(stayed)),
                held_copies=await held_copies(stayed, deleter),
            )
    if cleared.left_behind and not (cleared.left or why or cleared.added or cleared.changed):
        note.append(
            " The folder is still on your disk because it contains files Sift doesn't support."
        )
    stays = bool(why) and not cleared.left
    failed = note if stays and count.deleted == 0 else None
    # What is left to do is kept for a row that may be tried again, and is a long list.
    done: dict[str, Any] = {} if cleared.left or why or cleared.changed else {"files": {}}
    partly = failed is None and (stays or (bool(cleared.changed) and not cleared.left))
    return _Ended(note, failed, partly, {**count.said(), **done}, removal.stayed)


def register(
    *, deleter: Deleter, access: Repository, forgets: Callable[[], ForgetGoneSeam]
) -> None:
    """Claim the folder delete. Called once, at boot, by whoever built the deleter."""

    async def handle(context: JobContext) -> Ended | None:
        return await delete_folder(context, deleter=deleter, access=access, forgets=forgets)

    # One at a time, as a delete of files is.
    register_handler(DELETE_FOLDER, handle, name=_NAME, family=Family.OTHER, alone=True)
