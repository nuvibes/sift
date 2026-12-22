# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large delete, carried out as a task: a page of files at a time, each page in one short write.

A selection of more than `MOST_WHILE_WAITING` files is handed here rather than held in a request
while a share answers one unlink after another. The checks are the same as a delete that waits:
every file is checked as allowed when the task starts, and each copy's folder as it is reached.

**A stop never leaves a file gone from the disk and still listed.** Before a page's files are
unlinked their copies are written down in the task's own folder, and struck off once the write that
forgets them has landed. Sift stopping between the two hands the task back with that list still
there, and the next stretch forgets the copies on it that are not on the disk any more: those went,
where any other copy that is not there has moved, and stays.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.constraints import FILES_LEAVING_TASK
from sift.kernel.access.job_lines import MOST_KEPT, Kept, Run, kept, plain
from sift.kernel.jobs import (
    STOP_TO_HAND_BACK,
    JobContext,
    JobFailedPermanently,
    JobQueue,
    register_handler,
)
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.slices.delete.service import Deleter, Mode, Removal, _Tally

log = get_logger(__name__)

#: The task, by the name the queue knows it by: the kernel's, as every wall leaves its files out
#: while it waits or runs.
DELETE_FILES: Final = FILES_LEAVING_TASK

#: The most files a delete carries out while the request waits. Past it, a task with progress.
MOST_WHILE_WAITING: Final = 20

#: The copies of the page being unlinked, in the task's own folder.
_JOURNAL: Final = "unlinking.json"


async def start(queue: JobQueue, asset_ids: Sequence[str], *, mode: Mode, actor: Viewer) -> str:
    """Hand a selection to the task; the id of the task."""
    wanted = list(dict.fromkeys(asset_ids))
    return await queue.enqueue(
        DELETE_FILES,
        {
            "actor_id": actor.id,
            "mode": mode,
            "asset_ids": wanted,
            "total": len(wanted),
            "title": plain(title_of(len(wanted), mode)),
        },
        requested_by=actor.id,
    )


async def record(
    queue: JobQueue, removal: Removal, *, mode: Mode, actor: Viewer, total: int, started_at: int
) -> str:
    """Write down a delete carried out while the request waited, as its row on Activity: titled,
    noted and ended as the task's would be. Its files are kept by id, never by name."""
    title = title_of(total, mode, (*removal.went, *removal.stayed))
    note, error = note_of(removal, mode), failed_of(removal)
    return await queue.record_settled(
        DELETE_FILES,
        {
            "mode": mode,
            "total": total,
            "title": plain(title),
            **_named(removal, title=title, note=note, error=error),
        },
        units=total,
        started_at=started_at,
        requested_by=actor.id,
        note=plain(note),
        error=None if error is None else plain(error),
    )


def _named(
    removal: Removal,
    *,
    title: Sequence[Run] = (),
    note: Sequence[Run],
    error: Sequence[Run] | None,
) -> dict[str, Any]:
    """What a delete's row names: its lines, and which files stayed where several did."""
    stayed = removal.stayed if removal.skipped > 1 else ()
    # A file nobody may be shown is not counted in the list either.
    unlisted = removal.skipped - len(removal.stayed) if len(removal.stayed) < MOST_KEPT else 0
    return kept(
        title=title,
        note=note,
        error=error or (),
        which=("asset", stayed),
        total=removal.skipped - unlisted,
    )


def _files(count: int) -> str:
    return f"{count:,} {'file' if count == 1 else 'files'}"


def _files_or_name(count: int, ids: Sequence[str]) -> Run:
    """How many files, or the one there is by its name, where a row may name it."""
    return Kept("asset", ids[0], _files(1)) if count == 1 and ids else _files(count)


def title_of(count: int, mode: Mode, ids: Sequence[str] = ()) -> list[Run]:
    """A delete's row, in the words its confirm asked them in."""
    files = _files_or_name(count, ids)
    return ["Delete ", files, " from disk"] if mode == "disk" else ["Remove ", files, " from Sift"]


def _ids(value: object) -> list[str]:
    return [one for one in value if isinstance(one, str)] if isinstance(value, list) else []


def _count(value: object) -> int:
    return value if isinstance(value, int) and value >= 0 else 0


def _read_journal(path: Path) -> frozenset[str]:
    """The copies an earlier stretch was unlinking when it stopped, or none."""
    try:
        return frozenset(_ids(json.loads(path.read_text(encoding="utf-8"))))
    except (OSError, ValueError):
        return frozenset()


def _write_journal(path: Path, location_ids: list[str]) -> None:
    """Write the page down before its first file goes, on the disk and not in a cache; an empty
    page once the page is recorded, so a stop after it reads as nothing in flight."""
    with path.open("w", encoding="utf-8") as out:
        json.dump(location_ids, out)
        out.flush()
        os.fsync(out.fileno())


def note_of(removal: Removal, mode: Mode, *, left: int = 0) -> list[Run]:
    """What a delete did, in a sentence or a few: what went, and why anything stayed."""
    went = _files_or_name(removal.removed, removal.went)
    said: list[Run]
    if removal.removed == 0:
        said = ["Nothing was deleted." if mode == "disk" else "Nothing was removed from Sift."]
    elif mode == "disk":
        said = ["Deleted ", went, " from disk."]
    else:
        stays = "It stays" if removal.removed == 1 else "They stay"
        said = ["Removed ", went, f" from Sift. {stays} on disk."]
    said += _why_kept(removal, counted=True)
    if left:
        said.append(f" Stopped with {_files(left)} still to do.")
    return said


def failed_of(removal: Removal) -> list[Run] | None:
    """Why a delete ended Failed: how many files stayed and why, or None when every file went."""
    if removal.skipped == 0:
        return None
    stayed = _files_or_name(removal.skipped, removal.stayed)
    return [stayed, " failed.", *_why_kept(removal, counted=False)]


def _why_kept(removal: Removal, *, counted: bool) -> list[Run]:
    """Why files stayed: moved, held open, or refused; `counted` says the refused ones' count."""
    said: list[Run] = []
    other = removal.skipped - removal.moved - removal.in_use
    if removal.moved:
        said.append(
            f" {removal.moved:,} {'has' if removal.moved == 1 else 'have'} moved or "
            f"{'is' if removal.moved == 1 else 'are'} gone. If a file was moved, the next scan "
            f"finds {'it' if removal.moved == 1 else 'them'}."
        )
    if removal.in_use:
        said.append(
            f" {removal.in_use:,} {'is' if removal.in_use == 1 else 'are'} open in another "
            "program and stayed."
        )
    if other > 0:
        why = removal.reason if other == 1 else removal.reason_many or removal.reason
        why = why if why and not removal.moved and not removal.in_use else None
        another = " for another reason" if removal.moved or removal.in_use else ""
        if counted:
            only = removal.stayed if removal.skipped == 1 else ()
            said += [" ", _files_or_name(other, only), f" failed{another}."]
        if why:
            said.append(f" {why}")
    return said


async def delete_files(context: JobContext, *, deleter: Deleter, access: Repository) -> None:
    """Carry out a delete handed to a task. Stopped by a pause or a cancel, it keeps what it did
    and says so; Sift stopping hands it back with the files not yet reached."""
    actor_id = context.require_str("actor_id", "this task needs the user that asked for it")
    mode: Mode = "disk" if context.payload.get("mode") == "disk" else "sift"
    asset_ids = _ids(context.payload.get("asset_ids"))
    total = max(_count(context.payload.get("total")), len(asset_ids))
    before = total - len(asset_ids)
    # The vault open, as the files were chosen with it.
    actor = await access.load_viewer(actor_id, show_hidden=True)
    if actor is None or not actor.is_admin:
        await context.set_note(
            "The person who asked for this delete is no longer an admin, so Sift stopped the delete."
        )
        return
    await context.set_units(total)
    journal_at = context.workspace / _JOURNAL
    ours = await asyncio.to_thread(_read_journal, journal_at)
    carried: dict[str, Any] = context.payload
    tally = _Tally(
        removed=_count(carried.get("removed")),
        skipped=_count(carried.get("skipped")),
        reason=carried.get("reason") if isinstance(carried.get("reason"), str) else None,
        many=carried.get("reason_many") if isinstance(carried.get("reason_many"), str) else None,
        locked=carried.get("vault_locked") is True,
        in_use=_count(carried.get("in_use")),
        moved=_count(carried.get("moved")),
        went=_ids(carried.get("went")),
        stayed=_ids(carried.get("stayed")),
    )
    # Checked again now, as when it was pressed: a file hidden since is counted out, and one no
    # longer there at all was finished by an earlier stretch.
    standing = await deleter.standing_of(asset_ids, actor=actor, tally=tally)
    done_before = before + len(asset_ids) - len(standing)

    async def journal(location_ids: list[str]) -> None:
        # With what an earlier stretch left, or a second stop would forget those went.
        await asyncio.to_thread(_write_journal, journal_at, [*location_ids, *sorted(ours)])

    async def progress(reached: int) -> bool:
        await context.report_progress(min(1.0, (done_before + reached) / max(total, 1)))
        return context.stopping() is None

    reached = await deleter.carry_out(
        standing, mode=mode, actor=actor, tally=tally, progress=progress, journal=journal, ours=ours
    )
    left = standing[reached:]
    if not left:
        await asyncio.to_thread(_write_journal, journal_at, [])
    removal = tally.removal()
    if left and context.stopping() == STOP_TO_HAND_BACK:
        await context.carry_forward(
            {
                **context.payload,
                "asset_ids": left,
                "total": total,
                "removed": removal.removed,
                "skipped": removal.skipped,
                "in_use": removal.in_use,
                "moved": removal.moved,
                "went": list(removal.went),
                "stayed": list(removal.stayed),
                "reason": removal.reason,
                "reason_many": removal.reason_many,
                "vault_locked": removal.vault_locked,
            }
        )
    note, failed = note_of(removal, mode, left=len(left)), None if left else failed_of(removal)
    await context.keep(_named(removal, note=note, error=failed))
    await context.set_note(plain(note))
    log.info("delete.task_ended", mode=mode, removed=removal.removed, left=len(left))
    if failed is not None:
        raise JobFailedPermanently(plain(failed))


def register(*, deleter: Deleter, access: Repository) -> None:
    """Claim the delete task. Called once, at boot, beside the task that clears gone entries."""

    async def handle(context: JobContext) -> None:
        await delete_files(context, deleter=deleter, access=access)

    # One at a time: a second press waits behind the first rather than racing it for the writer.
    register_handler(DELETE_FILES, handle, name="Deleting files", family=Family.OTHER, alone=True)
