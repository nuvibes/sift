# SPDX-License-Identifier: AGPL-3.0-or-later
"""What keeps a task on Activity from running, and the words its row says of it."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import NamedTuple

from sift.kernel.jobs import LaterFor, PutOff, later_for
from sift.kernel.jobs.failure_words import in_plain_words, kind_of
from sift.kernel.jobs.room import ROOM_FLOOR_BYTES
from sift.kernel.jobs.task_state import HeldBy, HeldWork, Later, NamedFolder
from sift.kernel.sizes import size_said
from sift.slices.media_jobs.router_controls import PAUSED
from sift.slices.media_jobs.share_pace import _joined

#: What a pass that is not running says, in one sentence each: only the server can tell them apart.
NOTHING_WAITING = "Up to date"

WAITING_FOR_WINDOW = "Waiting for quiet hours."

#: With the hour the window opens, where the family declared it (`Switchboard.declare_window`).
WAITING_FOR_WINDOW_AT = "Waiting for quiet hours, which begin at {opens}."

#: A family whose every unfinished job waits for quiet hours; their hour is drawn at the top of Tasks.
WAITING_FOR_QUIET_HOURS = "Waiting for quiet hours."

PAUSED_FOR_THE_BENCHMARK = "Paused while Sift runs the benchmark."

PAUSED_FOR_THE_CHECK = "Paused while Sift checks its database."

#: A pass with work waiting and none of it running while every worker is on the passes named.
WAITING_FOR_PASSES = "Waiting for {tasks}."

#: A pass whose every waiting task is put off until its library folder answers again.
WAITING_FOR_FOLDER = "Waiting for the library folder."

WAITING_FOR_FOLDERS = "Waiting for {folders:,} library folders."

#: The same with the folders named: those Sift still has, as `_joined` writes them.
WAITING_FOR_NAMED = "Waiting to connect to {folders}."

#: Work whose moment is still ahead, with no words of its own (`schedules.LaterFor`).
LATER_WORDS = {
    LaterFor.SCHEDULE: "Waiting for its scheduled time.",
    LaterFor.QUIET_HOURS: "Waiting for quiet hours.",
    LaterFor.SETTLING: "Waiting for changes to the library to finish.",
}

#: Work nobody pressed that waits for space on the disk Sift works on (`kernel/jobs/room.py`).
NO_ROOM = f"Blocked. The disk Sift uses has less than {size_said(ROOM_FLOOR_BYTES)} of free space."

#: Each thing that holds a pass, in the words its row says.
HELD_WORDS = {
    HeldBy.PAUSED: PAUSED,
    HeldBy.QUIET_HOURS: WAITING_FOR_QUIET_HOURS,
    HeldBy.BENCHMARK: PAUSED_FOR_THE_BENCHMARK,
    HeldBy.DATABASE_CHECK: PAUSED_FOR_THE_CHECK,
    HeldBy.NO_ROOM: NO_ROOM,
}


#: What holds work nobody pressed while the disk has less than this free.
NO_ROOM_HELD = HeldWork(by=HeldBy.NO_ROOM, room=size_said(ROOM_FLOOR_BYTES))


def held_words(held: HeldWork) -> str:
    """What a row says of what holds it."""
    if held.by is HeldBy.WINDOW:
        opens = held.opens
        return WAITING_FOR_WINDOW if opens is None else WAITING_FOR_WINDOW_AT.format(opens=opens)
    if held.by is HeldBy.OTHER_TASKS:
        return WAITING_FOR_PASSES.format(tasks=_joined(held.tasks))
    return HELD_WORDS[held.by]


class Away(NamedTuple):
    """A row put off to later: the words it was put off with, and its library folder, where it is
    over one Sift still has."""

    words: str
    folder: NamedFolder | None = None
    at: int = 0
    why: LaterFor = LaterFor.PUT_OFF


def over_folders(
    put_off: Mapping[str, Sequence[PutOff]], folders: Mapping[str, NamedFolder]
) -> dict[str, list[Away]]:
    """The rows put off to later by type, each with its library folder, of `folders` by root."""
    return {
        job_type: [
            Away(
                one.words,
                folders.get(one.root_id or ""),
                one.at,
                later_for(job_type, words=one.words, scheduled=one.scheduled),
            )
            for one in rows
        ]
        for job_type, rows in put_off.items()
    }


def later_of(away: Sequence[Away]) -> Later:
    """When work that is all put off starts and what it waits for: the words of what was put off
    with some, before what waits for changes to finish, before a schedule's next run."""
    whys = {one.why for one in away}
    why = next(
        one for one in (LaterFor.PUT_OFF, LaterFor.SETTLING, LaterFor.SCHEDULE) if one in whys
    )
    rows = [one for one in away if one.why is why]
    said, folders = _put_off_words(rows) if why is LaterFor.PUT_OFF else (LATER_WORDS[why], [])
    return Later(at=min(one.at for one in rows), why=why, said=said, folders=folders)


def _put_off_words(away: Sequence[Away]) -> tuple[str, list[NamedFolder]]:
    """What a pass whose every waiting task is put off says: its folders that do not answer, by
    name (counted where Sift has none of them any more), or the plain words of the first."""
    if any(getattr(kind_of(one.words), "name", None) != "library-unreachable" for one in away):
        return in_plain_words(away[0].words), []
    named = {(one.folder.id, one.folder.name): one.folder for one in away if one.folder is not None}
    if named:
        folders = sorted(named.values(), key=lambda one: one.name)
        return WAITING_FOR_NAMED.format(folders=_joined([one.name for one in folders])), folders
    if len(away) == 1:
        return WAITING_FOR_FOLDER, []
    return WAITING_FOR_FOLDERS.format(folders=len(away)), []


def _held_by(
    *,
    paused: bool,
    allowed: bool,
    window: HeldWork | None,
    quiet: bool = False,
    by_check: bool = False,
    by_benchmark: bool = False,
    no_room: bool = False,
) -> HeldWork | None:
    """What keeps a pass from running, or None: work nobody has started is held by nothing, and a
    pass switched off or not able to run here says that instead."""
    if paused:
        return HeldWork(by=HeldBy.PAUSED)
    if not allowed:
        return None
    if by_check:
        return HeldWork(by=HeldBy.DATABASE_CHECK)
    if by_benchmark:
        return HeldWork(by=HeldBy.BENCHMARK)
    if no_room:
        return NO_ROOM_HELD
    return window or (HeldWork(by=HeldBy.QUIET_HOURS) if quiet else None)
