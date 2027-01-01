# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import os
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Final

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.constraints import FILES_LEAVING_TASK
from sift.kernel.access.job_lines import MOST_KEPT, SAID, Counted, Run, kept, plain
from sift.kernel.access.sentences_pieces import files
from sift.kernel.jobs import (
    STOP_TO_CANCEL,
    Ended,
    Ending,
    JobContext,
    JobFailedPermanently,
    JobQueue,
    register_handler,
)
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.kernel.selections import SelectionAsked, SelectionRefused
from sift.slices.delete.service import Deleter, Mode, Removal, WhyKept, _Tally
from sift.slices.delete.unlinking import PAGE_FILES, HeldWait
from sift.slices.delete.whole_selection import NAME as _NAME
from sift.slices.delete.whole_selection import Whole, held_in

log = get_logger(__name__)

Held = Mapping[str, Mapping[str, int]]

EXTRA: Final = "extra"


async def held_of(deleter: Deleter, removal: Removal) -> Held:
    parts: dict[str, list[str]] = {"went": list(removal.ended)}
    for asset_id, why in removal.kept.items():
        if asset_id not in removal.stayed:
            parts.setdefault(why, []).append(asset_id)
    held = {part: among for part, ids in parts.items() if (among := await deleter.held_among(ids))}
    extra = {one: removal.extra_of[one] for one in removal.ended if one in removal.extra_of}
    if beside := await held_copies(extra, deleter):
        held[EXTRA] = dict(beside)
    return held


async def held_copies(files: Mapping[str, int], deleter: Deleter) -> Counter[str]:
    held: Counter[str] = Counter()
    for copies in sorted(set(files.values())):
        among = await deleter.held_among([one for one, many in files.items() if many == copies])
        held.update({person: count * copies for person, count in among.items()})
    return held


def said_of(
    files: int,
    copies: int,
    one: str,
    many: str,
    *,
    held: Mapping[str, int],
    held_copies: Mapping[str, int],
    named: Sequence[str] = (),
) -> list[Run]:
    if copies <= files:
        return [Counted(files, one, many, held, named)]
    lead = one.partition("{n}")[0]
    if files == 1 and named:
        every = "both copies" if copies == 2 else f"all {copies:,} copies"
        whole = f"{lead}{every} of {one.removeprefix(lead)}"
        return [Counted(1, whole, many, held, named)]
    return [
        Counted(copies, f"{lead}{{n}} copy", f"{lead}{{n}} copies", held_copies),
        Counted(files, f" of {one.removeprefix(lead)}", f" of {many.removeprefix(lead)}", held),
    ]


DELETE_FILES: Final = FILES_LEAVING_TASK

MOST_WHILE_WAITING: Final = 20

_JOURNAL: Final = "unlinking.json"

_SO_FAR: Final = "so_far.json"


async def start(
    queue: JobQueue,
    asset_ids: Sequence[str],
    *,
    mode: Mode,
    actor: Viewer,
    held: Mapping[str, int] | None = None,
) -> str:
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
    title, note, error = _lines(removal, mode, total=total, held=held)
    partly = Ending.PARTLY if error is None and removal.skipped else None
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
        ending=partly,
    )


def _lines(
    removal: Removal, mode: Mode, *, total: int, held: Held, left: int = 0
) -> tuple[list[Run], list[Run], list[Run] | None]:
    ids = (*removal.went, *removal.stayed) if total == 1 else removal.stayed
    title = title_of(total, mode, ids, held=_together(held, *(set(held) - {EXTRA})))
    note = note_of(removal, mode, left=left, held=held)
    return title, note, note if removal.skipped and not removal.removed and not left else None


def _together(held: Held, *parts: str) -> dict[str, int]:
    return dict(sum((Counter(held.get(part, {})) for part in parts), Counter[str]()))


def _named(
    removal: Removal,
    *,
    title: Sequence[Run],
    note: Sequence[Run],
    error: Sequence[Run] | None,
) -> dict[str, Any]:
    stayed = removal.stayed if removal.skipped > 1 else ()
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
    try:
        return frozenset(_ids(json.loads(path.read_text(encoding="utf-8"))))
    except (OSError, ValueError):
        return frozenset()


def _write_journal(path: Path, location_ids: list[str]) -> None:
    with path.open("w", encoding="utf-8") as out:
        json.dump(location_ids, out)
        out.flush()
        os.fsync(out.fileno())


def note_of(
    removal: Removal,
    mode: Mode,
    *,
    left: int = 0,
    held: Held | None = None,
    went: Sequence[Run] = (),
) -> list[Run]:
    held = held or {}
    said: list[Run]
    if went:
        said = [*went]
    elif removal.removed == 0:
        said = ["Nothing was deleted." if mode == "disk" else "Sift didn't remove anything."]
    else:
        one, many = (
            ("Deleted {n} file from disk.", "Deleted {n} files from disk.")
            if mode == "disk"
            else (
                "Removed {n} file from Sift. It's still on your disk.",
                "Removed {n} files from Sift. They're still on your disk.",
            )
        )
        named = removal.went if removal.removed == 1 else ()
        gone = held.get("went", {})
        said = said_of(
            removal.removed,
            removal.removed + removal.extra,
            one,
            many,
            held=gone,
            held_copies=Counter(gone) + Counter(held.get(EXTRA, {})),
            named=named,
        )
    said += _why_kept(removal, held)
    if left:
        said.append(
            Counted(
                left,
                " Stopped with {n} file remaining.",
                " Stopped with {n} files remaining.",
                held.get("left", {}),
            )
        )
    return said


@dataclass
class SoFar:
    context: JobContext
    total: int
    mode: Mode
    hidden: bool

    def _bar(self, gone: int) -> float:
        return min(1.0, gone / max(self.total, 1))

    async def say(self, gone: int) -> None:
        did, where = ("Deleted", "from disk") if self.mode == "disk" else ("Removed", "from Sift")
        said = None if self.hidden else f"{did} {gone:,} of {files(self.total)} {where}."
        await self.context.report_progress(self._bar(gone), said)

    async def waiting(self, gone: int, count: int, by_sift: bool) -> None:
        which = f"{files(count)} that {'is' if count == 1 else 'are'} open in another app"
        if self.hidden:
            which = "files that are open in another app"
        if by_sift:
            which = f"{'files' if self.hidden else files(count)} Sift is still reading"
        await self.context.set_progress(self._bar(gone), f"Waiting for {which}.")


def _why_kept(removal: Removal, held: Held) -> list[Run]:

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
                " Sift couldn't find {n} file. If you moved it, scan its new location.",
                " Sift couldn't find {n} files. If you moved them, scan their new location.",
            )
        )
    if removal.in_use:
        by = "a task or a player is" if removal.in_use_by_sift else "another app is"
        said.append(
            of(
                removal.in_use,
                "in_use",
                f" Sift didn't delete {{n}} file because {by} using it.",
                f" Sift didn't delete {{n}} files because {by} using them.",
            )
        )
    if other > 0:
        mixed = bool(removal.moved or removal.in_use)
        another = " for another reason" if mixed else ""
        lead = (f" {{n}} file failed{another}.", f" {{n}} files failed{another}.")
        whys = ("", "") if mixed else (removal.reason, removal.reason_many or removal.reason)
        one, many = (
            words + (f" {why}" if why else "") for words, why in zip(lead, whys, strict=True)
        )
        said.append(of(other, "other", one, many))
    return said


def _held_with(carried: object, held: Held) -> dict[str, dict[str, int]]:
    before = carried if isinstance(carried, dict) else {}
    return {
        part: dict(Counter(before.get(part, {})) + Counter(held.get(part, {})))
        for part in {*before, *held}
    }


def _carried(
    removal: Removal, held: Mapping[str, Mapping[str, int]], *, by_sift: bool | None
) -> dict[str, Any]:
    return {
        "removed": removal.removed,
        "extra": removal.extra,
        "partly": dict(removal.partly),
        "skipped": removal.skipped,
        "in_use": removal.in_use,
        "by_sift": by_sift,
        "moved": removal.moved,
        "went": list(removal.went),
        "stayed": list(removal.stayed),
        "stayed_why": dict(removal.kept),
        "held": held,
        "reason": removal.reason,
        "reason_many": removal.reason_many,
        "vault_locked": removal.vault_locked,
    }


def _tally_of(carried: Mapping[str, Any]) -> _Tally:
    return _Tally(
        removed=_count(carried.get("removed")),
        skipped=_count(carried.get("skipped")),
        reason=carried.get("reason") if isinstance(carried.get("reason"), str) else None,
        many=carried.get("reason_many") if isinstance(carried.get("reason_many"), str) else None,
        locked=carried.get("vault_locked") is True,
        in_use=_count(carried.get("in_use")),
        by_sift=carried.get("by_sift") if isinstance(carried.get("by_sift"), bool) else None,
        moved=_count(carried.get("moved")),
        went=_ids(carried.get("went")),
        stayed=_ids(carried.get("stayed")),
        kept=dict(carried.get("stayed_why") or {}),
        extra=_count(carried.get("extra")),
        partly=dict(carried.get("partly") or {}),
    )


def _read_so_far(path: Path) -> dict[str, Any] | None:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def _write_so_far(path: Path, so_far: Mapping[str, Any]) -> None:
    beside = path.with_suffix(".new")
    beside.write_text(json.dumps(so_far), encoding="utf-8", newline="\n")
    beside.replace(path)


@dataclass(frozen=True, slots=True)
class _Ended:
    note: Sequence[Run]
    failed: Sequence[Run] | None = None
    partly: bool = False
    names: Mapping[str, Any] = field(default_factory=dict)
    handed_back: Mapping[str, Any] | None = None
    run_again: Mapping[str, Any] = field(default_factory=dict)


def _title_alone(names: Mapping[str, Any]) -> dict[str, Any]:
    said = names.get(SAID) or {}
    return {key: names[key] for key in ("title",) if key in names} | {
        SAID: {key: said[key] for key in ("title", "counting") if key in said}
    }


async def delete_files(
    context: JobContext, *, deleter: Deleter, access: Repository, whole: Whole | None = None
) -> Ended | None:
    called_off = asyncio.Event()
    stretch = asyncio.create_task(
        _stretch(context, called_off, deleter=deleter, access=access, whole=whole)
    )
    try:
        ended = await asyncio.shield(stretch)
    except asyncio.CancelledError:
        called_off.set()
        ended = await stretch
        await context.say_canceled({**ended.run_again, **ended.names}, plain(ended.note))
        raise
    if ended.handed_back is not None:
        await context.carry_forward(
            {**context.payload, **_title_alone(ended.names), **ended.handed_back}, plain(ended.note)
        )
    await context.keep(ended.names)
    await context.set_note(plain(ended.note))
    if ended.failed is not None:
        raise JobFailedPermanently(plain(ended.failed))
    return Ended(Ending.PARTLY) if ended.partly else None


async def _stretch(
    context: JobContext,
    called_off: asyncio.Event,
    *,
    deleter: Deleter,
    access: Repository,
    whole: Whole | None,
) -> _Ended:
    actor_id = context.require_str(
        "actor_id", "Sift couldn't tell who started this task. Start the task again."
    )
    mode: Mode = "disk" if context.payload.get("mode") == "disk" else "sift"
    actor = await access.load_viewer(actor_id, show_hidden=True)
    if actor is None or not actor.is_admin:
        return _Ended(
            ["The person who started this isn't an admin anymore, so Sift stopped deleting."]
        )
    asked = context.payload.get("selection")
    asset_ids = _ids(context.payload.get("asset_ids"))
    if asked is not None and whole is not None:
        try:
            asset_ids = await whole().files_for(
                SelectionAsked.model_validate(asked), user_id=actor_id, job_id=context.job.id
            )
        except SelectionRefused as refused:
            return _Ended([str(refused.detail)], [str(refused.detail)])
    total = max(_count(context.payload.get("total")), len(asset_ids))
    await context.set_units(total)
    run = await _resumed(context, called_off, deleter=deleter, actor=actor, mode=mode, total=total)
    if run.cut_short is not None or asked is not None:
        asset_ids = [one for one in asset_ids if one not in run.counted_kept]
    standing = await deleter.standing_of(asset_ids, actor=actor, tally=run.tally)
    in_hidden = await held_in(deleter, asset_ids)
    if asked is not None:
        parts = {**run.held, "left": in_hidden}
        title = title_of(total, mode, held=_together(parts, *(set(parts) - {EXTRA})))
        await context.keep({"title": plain(title), **kept(title=title, counting=_NAME)})
    hidden = any(run.held.values()) or bool(in_hidden)
    run.counting = SoFar(context, total, mode, hidden)
    left = await run.carry_out(standing)
    return await _ended(context, deleter, run.tally, run.held, mode=mode, total=total, left=left)


async def _resumed(
    context: JobContext,
    called_off: asyncio.Event,
    *,
    deleter: Deleter,
    actor: Viewer,
    mode: Mode,
    total: int,
) -> _Run:
    ours = await asyncio.to_thread(_read_journal, context.workspace / _JOURNAL)
    cut_short = await asyncio.to_thread(_read_so_far, context.workspace / _SO_FAR)
    carried: Mapping[str, Any] = context.payload if cut_short is None else cut_short
    tally = _tally_of(carried)
    run = _Run(
        context,
        called_off,
        deleter,
        actor,
        mode,
        tally=tally,
        held=_held_with(carried.get("held"), {}),
        ours=ours,
        cut_short=cut_short,
        counted_kept=set(tally.kept),
        counting=SoFar(context, total, mode, hidden=True),
    )
    tally.waits = mode == "disk"
    if cut_short is not None:
        beside = cut_short.get("page_extra") or {}
        for one in await deleter.gone_of(_ids(cut_short.get("page"))):
            tally.took(one, extra=beside.get(one, 0), named=False)
    return run


@dataclass
class _Run:
    context: JobContext
    called_off: asyncio.Event
    deleter: Deleter
    actor: Viewer
    mode: Mode
    tally: _Tally
    held: Held
    ours: frozenset[str]
    cut_short: Mapping[str, Any] | None
    counted_kept: set[str]
    counting: SoFar
    counted_ended: int = 0

    def going_on(self) -> bool:
        return self.context.stopping() is None and not self.called_off.is_set()

    async def carry_out(self, standing: list[str]) -> list[str]:
        await self._write_down(standing[:PAGE_FILES])

        async def progress(reached: int) -> bool:
            going = self.going_on()
            await self._write_down(standing[reached : reached + PAGE_FILES] if going else [])
            await self.counting.say(self.tally.removed)
            return going and self.going_on()

        reached = 0
        if not self.called_off.is_set():
            reached = await self.deleter.carry_out(
                standing,
                mode=self.mode,
                actor=self.actor,
                tally=self.tally,
                progress=progress,
                journal=self._journal,
                ours=self.ours,
            )
        left = standing[reached:]
        if self.tally.waiting and not left and self.going_on():
            await self.deleter.wait_for_held(
                actor=self.actor,
                tally=self.tally,
                wait=HeldWait(self.going_on, self._waiting),
                journal=self._journal,
                ours=self.ours,
            )
        if not self.going_on():
            left = [*self.tally.waiting, *left]
            self.tally.waiting.clear()
        self.tally.waited()
        await self._write_down([])
        if not left:
            await asyncio.to_thread(_write_journal, self.context.workspace / _JOURNAL, [])
        return left

    async def _waiting(self, open_now: Sequence[str], by_sift: bool) -> None:
        await self._write_down(open_now)
        await self.counting.waiting(self.tally.removed, len(open_now), by_sift)

    async def _journal(self, location_ids: list[str]) -> None:
        await asyncio.to_thread(
            _write_journal,
            self.context.workspace / _JOURNAL,
            [*location_ids, *sorted(self.ours)],
        )

    async def _write_down(self, page: Sequence[str]) -> None:
        removal = self.tally.removal()
        new = replace(
            removal,
            ended=removal.ended[self.counted_ended :],
            kept={one: why for one, why in removal.kept.items() if one not in self.counted_kept},
        )
        self.held = _held_with(self.held, await held_of(self.deleter, new))
        self.counted_ended = len(removal.ended)
        self.counted_kept.update(new.kept)
        extra = await self.deleter.extra_copies_of(page) if self.mode == "disk" else {}
        so_far = {
            **_carried(removal, self.held, by_sift=self.tally.by_sift),
            "page": list(page),
            "page_extra": extra,
        }
        await asyncio.to_thread(_write_so_far, self.context.workspace / _SO_FAR, so_far)


async def _ended(
    context: JobContext,
    deleter: Deleter,
    tally: _Tally,
    held: Held,
    *,
    mode: Mode,
    total: int,
    left: list[str],
) -> _Ended:
    removal = tally.removal()
    log.info("delete.task_ended", mode=mode, removed=removal.removed, left=len(left))
    said_held = {**held, "left": await deleter.held_among(left)}
    title, note, failed = _lines(removal, mode, total=total, held=said_held, left=len(left))
    names = _named(removal, title=title, note=note, error=failed)
    whole = context.payload.get("selection") is not None
    if whole:
        names["title"] = plain(title)
    handed_back = None
    if left and context.stopping() != STOP_TO_CANCEL:
        handed_back = {
            **({} if whole else {"asset_ids": left}),
            "total": total,
            **_carried(removal, held, by_sift=tally.by_sift),
        }
    went_only = Removal(
        removal.removed,
        0,
        None,
        None,
        False,
        went=removal.went,
        extra=removal.extra,
        partly=removal.partly,
    )
    went_held = {part: held[part] for part in ("went", EXTRA) if part in held}
    run_again = {
        **({} if whole else {"asset_ids": [*left, *removal.kept]}),
        "total": total,
        **_carried(went_only, went_held, by_sift=None),
    }
    partly = failed is None and removal.skipped > 0 and not left
    return _Ended(note, failed, partly, names, handed_back, run_again)


def register(*, deleter: Deleter, access: Repository, whole: Whole | None = None) -> None:

    async def handle(context: JobContext) -> Ended | None:
        return await delete_files(context, deleter=deleter, access=access, whole=whole)

    register_handler(DELETE_FILES, handle, name=_NAME, family=Family.OTHER, alone=True)
