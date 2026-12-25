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
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.constraints import FILES_LEAVING_TASK
from sift.kernel.access.job_lines import MOST_KEPT, Counted, Run, kept, plain
from sift.kernel.jobs import (
    STOP_TO_HAND_BACK,
    JobContext,
    JobFailedPermanently,
    JobQueue,
    register_handler,
)
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.slices.delete.service import Deleter, Mode, Removal, WhyKept, _Tally

log = get_logger(__name__)

#: How many files of each part of a delete ("went", why one stayed, "left") each person's Hidden
#: held, by their id.
Held = Mapping[str, Mapping[str, int]]


async def held_of(deleter: Deleter, removal: Removal) -> Held:
    """How many files of a delete each person's Hidden held, asked once it is done; those that
    stayed and are kept by id (`Removal.stayed`) are asked about as the row is read."""
    parts: dict[str, list[str]] = {"went": list(removal.ended)}
    for asset_id, why in removal.kept.items():
        if asset_id not in removal.stayed:
            parts.setdefault(why, []).append(asset_id)
    return {part: held for part, ids in parts.items() if (held := await deleter.held_among(ids))}


#: The task, by the name the queue knows it by: the kernel's, as every wall leaves its files out
#: while it waits or runs.
DELETE_FILES: Final = FILES_LEAVING_TASK

#: The most files a delete carries out while the request waits. Past it, a task with progress.
MOST_WHILE_WAITING: Final = 20

#: The copies of the page being unlinked, in the task's own folder.
_JOURNAL: Final = "unlinking.json"


#: The row's title for a reader whose Hidden held every file of it.
_NAME: Final = "Deleting files"


async def start(
    queue: JobQueue,
    asset_ids: Sequence[str],
    *,
    mode: Mode,
    actor: Viewer,
    held: Mapping[str, int] | None = None,
) -> str:
    """Hand a selection to the task; the id of the task. `held` is how many of its files each
    person's Hidden holds."""
    wanted = list(dict.fromkeys(asset_ids))
    title = title_of(len(wanted), mode, held=held or {})
    return await queue.enqueue(
        DELETE_FILES,
        {
            "actor_id": actor.id,
            "mode": mode,
            "asset_ids": wanted,
            "total": len(wanted),
            "title": plain(title),
            **kept(title=title, counting=_NAME),
        },
        requested_by=actor.id,
    )


async def record(
    queue: JobQueue,
    removal: Removal,
    *,
    mode: Mode,
    actor: Viewer,
    total: int,
    started_at: int,
    held: Held,
) -> str:
    """Write down a delete carried out while the request waited, as its row on Activity: titled,
    noted and ended as the task's would be. Its files are kept by id, never by name."""
    title, note, error = _lines(removal, mode, total=total, held=held)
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


def _lines(
    removal: Removal, mode: Mode, *, total: int, held: Held, left: int = 0
) -> tuple[list[Run], list[Run], list[Run] | None]:
    """A delete's title and note, and why it failed where it did."""
    ids = (*removal.went, *removal.stayed) if total == 1 else removal.stayed
    title = title_of(total, mode, ids, held=_together(held, *held))
    failed = None if left else failed_of(removal, held)
    return title, note_of(removal, mode, left=left, held=held), failed


def _together(held: Held, *parts: str) -> dict[str, int]:
    """How many files of these parts of a delete each person's Hidden held."""
    return dict(sum((Counter(held.get(part, {})) for part in parts), Counter[str]()))


def _named(
    removal: Removal,
    *,
    title: Sequence[Run],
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
        counting=_NAME,
    )


def title_of(
    count: int, mode: Mode, ids: Sequence[str] = (), *, held: Mapping[str, int] | None = None
) -> list[Run]:
    """A delete's row, in the words its confirm asked them in."""
    one, many = (
        ("Delete {n} file from disk", "Delete {n} files from disk")
        if mode == "disk"
        else ("Remove {n} file from Sift", "Remove {n} files from Sift")
    )
    return [Counted(count, one, many, held or {}, ids)]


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


def note_of(removal: Removal, mode: Mode, *, left: int = 0, held: Held | None = None) -> list[Run]:
    """What a delete did, in a sentence or a few: what went, and why anything stayed."""
    held = held or {}
    said: list[Run]
    if removal.removed == 0:
        said = ["Nothing was deleted." if mode == "disk" else "Nothing was removed from Sift."]
    else:
        one, many = (
            ("Deleted {n} file from disk.", "Deleted {n} files from disk.")
            if mode == "disk"
            else (
                "Removed {n} file from Sift. It stays on disk.",
                "Removed {n} files from Sift. They stay on disk.",
            )
        )
        named = removal.went if removal.removed == 1 else ()
        said = [Counted(removal.removed, one, many, held.get("went", {}), named)]
    said += _why_kept(removal, held, counted=True)
    if left:
        said.append(
            Counted(
                left,
                " Stopped with {n} file still to do.",
                " Stopped with {n} files still to do.",
                held.get("left", {}),
            )
        )
    return said


def failed_of(removal: Removal, held: Held | None = None) -> list[Run] | None:
    """Why a delete ended Failed: how many files stayed and why, or None when every file went."""
    if removal.skipped == 0:
        return None
    held = held or {}
    stayed = Counted(
        removal.skipped,
        "{n} file failed.",
        "{n} files failed.",
        _together(held, "moved", "in_use", "other"),
        removal.stayed,
    )
    return [stayed, *_why_kept(removal, held, counted=False)]


def _why_kept(removal: Removal, held: Held, *, counted: bool) -> list[Run]:
    """Why files stayed: moved, held open, or refused; `counted` says the refused ones' count."""

    def of(count: int, why: WhyKept, one: str, many: str) -> Counted:
        ids = [key for key in removal.stayed if removal.kept.get(key, "other") == why]
        return Counted(count, one, many, held.get(why, {}), ids)

    said: list[Run] = []
    other = removal.skipped - removal.moved - removal.in_use
    if removal.moved:
        said.append(
            of(
                removal.moved,
                "moved",
                " {n} has moved or is gone. If a file was moved, the next scan finds it.",
                " {n} have moved or are gone. If a file was moved, the next scan finds them.",
            )
        )
    if removal.in_use:
        said.append(
            of(
                removal.in_use,
                "in_use",
                " {n} file is open in another program and stayed.",
                " {n} are open in another program and stayed.",
            )
        )
    if other > 0:
        mixed = bool(removal.moved or removal.in_use)
        another = " for another reason" if mixed else ""
        lead = (f" {{n}} file failed{another}.", f" {{n}} files failed{another}.")
        whys = ("", "") if mixed else (removal.reason, removal.reason_many or removal.reason)
        one, many = (
            (words if counted else "") + (f" {why}" if why else "")
            for words, why in zip(lead, whys, strict=True)
        )
        said.append(of(other, "other", one, many))
    return said


def _held_with(carried: object, held: Held) -> dict[str, dict[str, int]]:
    """What each person's Hidden held, with what the stretches before this one counted."""
    before = carried if isinstance(carried, dict) else {}
    return {
        part: dict(Counter(before.get(part, {})) + Counter(held.get(part, {})))
        for part in {*before, *held}
    }


async def delete_files(context: JobContext, *, deleter: Deleter, access: Repository) -> None:
    """Carry out a delete handed to a task. Stopped by a pause or a cancel, it keeps what it did
    and says so; Sift stopping hands it back with the files not yet reached."""
    actor_id = context.require_str("actor_id", "This task needs to know who asked.")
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
        kept=dict(carried.get("stayed_why") or {}),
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
    held = _held_with(carried.get("held"), await held_of(deleter, removal))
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
                "stayed_why": {one: removal.kept.get(one, "other") for one in removal.stayed},
                "held": held,
                "reason": removal.reason,
                "reason_many": removal.reason_many,
                "vault_locked": removal.vault_locked,
            }
        )
    held["left"] = await deleter.held_among(left)
    title, note, failed = _lines(removal, mode, total=total, held=held, left=len(left))
    await context.keep(_named(removal, title=title, note=note, error=failed))
    await context.set_note(plain(note))
    log.info("delete.task_ended", mode=mode, removed=removal.removed, left=len(left))
    if failed is not None:
        raise JobFailedPermanently(plain(failed))


def register(*, deleter: Deleter, access: Repository) -> None:
    """Claim the delete task. Called once, at boot, beside the task that clears gone entries."""

    async def handle(context: JobContext) -> None:
        await delete_files(context, deleter=deleter, access=access)

    # One at a time: a second press waits behind the first rather than racing it for the writer.
    register_handler(DELETE_FILES, handle, name=_NAME, family=Family.OTHER, alone=True)
