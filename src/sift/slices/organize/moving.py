# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
import re
import time
from collections.abc import Awaitable, Callable, Coroutine, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, Protocol

from sift.kernel import lanes
from sift.kernel.access import Repository, Viewer
from sift.kernel.access.job_lines import held_among
from sift.kernel.access.sentences_pieces import files as files_said
from sift.kernel.content import ContentStore, LibraryStore, Location, Root
from sift.kernel.content.tree import TreeReads
from sift.kernel.db import Database
from sift.kernel.jobs import (
    STOP_TO_PAUSE,
    Ended,
    Ending,
    JobContext,
    JobFailedPermanently,
    JobHeld,
    JobPaused,
    JobQueue,
    register_handler,
)
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.waking import first_of
from sift.kernel.library_write import Room
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path
from sift.kernel.paths import same_filesystem
from sift.kernel.selections import (
    UNDO,
    Kept,
    SelectionAsked,
    SelectionRefused,
    Selections,
    WithTask,
)
from sift.kernel.sizes import size_said
from sift.kernel.storage_waits import NOT_ANSWERING
from sift.kernel.vocabulary import MOVE_QUEUE
from sift.kernel.wiring import Part
from sift.kernel.workbench import (
    DOER,
    Named,
    Piece,
    Preview,
    Recorded,
    Reversal,
    Worded,
    payload_held,
)
from sift.slices.organize import emptied, transfer
from sift.slices.organize.asking import answered, ask
from sift.slices.organize.batch import moves_of
from sift.slices.organize.emptied import Emptied, Out
from sift.slices.organize.flight import Flight, Held, Pace, pace_for
from sift.slices.organize.held import TASK_WAIT_SECONDS, waiting_for_held
from sift.slices.organize.left import WHEN_AGAIN, LeftBehind, Trip
from sift.slices.organize.move_rows import put_back
from sift.slices.organize.rules import Placed, Rule, RuleStore, Timing, nearest
from sift.slices.organize.service import NotFound, Organizer, OrganizeRefused

log = get_logger(__name__)

MOVE_FILES = "organize_move_files"

FIRST_WAIT = 60
LONGEST_WAIT = 3600

LOOK_EVERY = 300.0

HEARD_EVERY = 5.0
HEARD_SHARE = 20

PAGE = 500

TURN = 600

AWAY = "Sift can't connect to the destination folder. It tries again automatically."
FULL = (
    "The disk with the destination folder is full. Sift tries again automatically"
    " when there's enough space."
)
NOTHING_READY = "Sift hasn't finished processing any files in that folder yet."
GAVE_WAY = "The remaining files move after other moves finish."
RULE_GONE = "That rule was deleted, so Sift didn't move anything."
FOLDER_GONE = "The origin folder or the destination folder isn't in your library anymore."
NOBODY = "The person who started this task doesn't exist anymore, so Sift didn't change anything."
WAITS_SAID = re.compile(
    r" ?(?:(?:1 file isn't|[\d,]+ files aren't) finished yet\. (?:It|They) can move"
    r"|Sift is still processing [\d,]+ files?\. (?:It|They) can move)"
)
MAKING_ROOM = (
    "The disk is almost full, so Sift is moving finished files to another folder"
    " first. This download continues afterwards."
)
LEFT_AFTER_UNDO = (
    "Undone. Sift doesn't move these files again until they change or you click Move now."
)
ONLY_WHEN_ASKED = (
    "The disk is almost full, and Sift only moves its finished files when you ask."
    " Click Move now in Settings > Folders, then try again."
)


class Finished(Protocol):
    async def unfinished_among(self, asset_ids: Sequence[str]) -> set[str]: ...


class NothingOwed:
    async def unfinished_among(self, asset_ids: Sequence[str]) -> set[str]:
        return set()


Touched = Callable[[Sequence[str]], Awaitable[None]]

FOLDER_CHANGE = "folder_change"


class Changing(Protocol):
    async def start(self, folder_id: str, typed: str, *, by: str | None) -> str: ...

    async def run(self, context: JobContext) -> Ended | None: ...

    async def settle(self) -> int: ...


@dataclass(frozen=True, slots=True)
class Ready:
    location: Location
    to_rel_path: str
    size: int
    archive: str | None = None

    @property
    def trip(self) -> Trip:
        where = self.location
        return Trip(where.id, where.asset_id, self.archive or where.rel_path, self.to_rel_path)


_Wait = Held


def waited(waits: int) -> int:
    return int(min(FIRST_WAIT * 2 ** max(waits - 1, 0), LONGEST_WAIT))


class Mover:
    def __init__(
        self,
        organizer: Organizer,
        rules: RuleStore,
        content: ContentStore,
        library: LibraryStore,
        queue: JobQueue,
        access: Repository,
        database: Database,
        *,
        finished: Finished | None = None,
        touched: Touched,
    ) -> None:
        self._organizer = organizer
        self._rules = rules
        self._content = content
        self._library = library
        self._queue = queue
        self._access = access
        self._db = database
        self._tree = TreeReads(database)
        self.finished: Finished = finished or NothingOwed()
        self._touched = touched
        self._emptied = Emptied(database, library, access)
        self._left = LeftBehind()
        self._waiting: dict[str, int] = {}
        self._heard = asyncio.Event()
        self._pressed: set[str] = set()
        self._waits: dict[str, int] = {}
        self.changer: Changing | None = None
        self.selections: Selections | None = None

    def now(self) -> int:
        return self._organizer.now()

    @property
    def rules(self) -> RuleStore:
        return self._rules

    async def ready(
        self,
        placed: Placed,
        *,
        most: int | None = None,
        pressed: bool = False,
        until: int | None = None,
    ) -> list[Ready]:
        every = await self._rules.every_placed()
        ids = await self._tree.assets_present_under(placed.rule.folder_id)
        self._left.keep_only(placed.rule.id, set(ids))
        busy = set(await self._queue.live_files())
        waiting: set[str] = set()
        found: list[Ready] = []
        archives: set[tuple[str, str]] = set()
        for start in range(0, len(ids), PAGE):
            every_id = ids[start : start + PAGE]
            page = [one for one in every_id if one not in busy]
            unfinished = await self.finished.unfinished_among(page) if page else set()
            back = await self._put_back(page, pressed=pressed)
            here: list[Ready] = []
            for asset_id, locations in (await self._content.locations_of(every_id)).items():
                for location in _ruled(placed, every, locations):
                    if until is not None and location.first_seen_at > until:
                        continue
                    if location.archive_rel_path is not None:
                        archives.add((location.root_id, location.archive_rel_path))
                    elif asset_id in busy or asset_id in unfinished:
                        waiting.add(asset_id)
                    elif not self._stays_back(location, back):
                        size = location.size_bytes or 0
                        here.append(Ready(location, placed.destination(location.rel_path), size))
            found += await self._worth_trying(placed, here)
            if most is not None and len(found) >= most:
                break
        whole = [
            await self._archive_ready(placed, root_id, archive, busy, waiting)
            for root_id, archive in sorted(archives)
        ]
        self._waiting[placed.rule.id] = len(waiting)
        found += await self._worth_trying(placed, [one for one in whole if one is not None])
        found.sort(key=lambda one: (one.location.first_seen_at, one.location.id))
        return found if most is None else found[:most]

    async def _put_back(self, page: list[str], *, pressed: bool) -> dict[str, int]:
        return {} if pressed or not page else await put_back(self._db, page)

    def _stays_back(self, location: Location, back: Mapping[str, int]) -> bool:
        undone = back.get(location.id)
        return undone is not None and not (undone < (location.mtime or 0) <= self._organizer.now())

    async def _worth_trying(self, placed: Placed, files: list[Ready]) -> list[Ready]:
        bases = await self._bases(placed)
        if not files or bases is None:
            return files
        trips = [one.trip for one in files]
        now = self._organizer.now()
        trying = await self._left.worth_trying(placed, bases, trips, now=now)
        return [one for one in files if one.location.id in trying]

    async def _bases(self, placed: Placed) -> tuple[Path, Path] | None:
        source = await self._library.get_root(placed.source.root_id)
        target = await self._library.get_root(placed.target.root_id)
        if source is None or target is None:
            return None
        return Path(source.abs_path), Path(target.abs_path)

    async def _archive_ready(
        self, placed: Placed, root_id: str, archive: str, busy: set[str], waiting: set[str]
    ) -> Ready | None:
        members = await self._content.archive_members(root_id, archive)
        ids = sorted({one.asset_id for one in members})
        if not ids:
            return None
        if busy.intersection(ids) or await self.finished.unfinished_among(ids):
            waiting.add(archive)
            return None
        source = await self._library.get_root(root_id)
        if source is None:
            return None
        try:
            path = await answered(
                Path(source.abs_path), partial(self._content.container_path_of, members[0])
            )
            size = await lanes.ask(path, partial(_size_or_none, path))
        except (LookupError, ValueError):
            return None
        except lanes.StoppedAnswering:
            return None
        if size is None:
            return None
        return Ready(members[0], placed.destination(archive), size, archive=archive)

    async def press(self, rule_id: str | None, *, by: str) -> list[str]:
        rules = await self._rules.all()
        chosen = [rule for rule in rules if rule_id is None or rule.id == rule_id]
        for rule in chosen:
            self._left.forget(rule.id)
            self._pressed.add(rule.id)
        return [await self._queue_rule(rule, by=by) for rule in chosen]

    async def _queue_rule(self, rule: Rule, *, by: str | None) -> str:
        return await self._queue.enqueue(
            MOVE_FILES, {"rule_id": rule.id}, dedupe=True, requested_by=by
        )

    async def look(self) -> int:
        now = self._organizer.now()
        queued = 0
        every = await self._rules.every_placed()
        kept = {placed.rule.id for placed in every}
        self._waiting = {one: files for one, files in self._waiting.items() if one in kept}
        for placed in every:
            rule = placed.rule
            if rule.wait_until > now:
                continue
            if rule.timing is not Timing.FINISHED:
                queued += await self._still_owed(placed)
                continue
            if await self.ready(placed, most=1):
                await self._queue_rule(rule, by=None)
                queued += 1
            elif rule.said != (said := self._said(rule.id)):
                if rule.said is not None:
                    await self._tidy(placed, [])
                await self._rules.say(rule.id, said, now=now)
        return queued

    async def _still_owed(self, placed: Placed) -> bool:
        rule = placed.rule
        before = WAITS_SAID.search(rule.said or "")
        if before is None:
            return False
        if await self.ready(placed, until=rule.said_at):
            await self._queue_rule(rule, by=None)
            return True
        said = " ".join(
            one for one in ((rule.said or "")[: before.start()], self._waits_for(rule.id)) if one
        )
        if said != rule.said:
            await self._rules.say(rule.id, said or None, now=rule.said_at)
        return False

    async def make_room(self, path: Path, wanted: int) -> Room | None:
        del wanted
        asked_only = False
        coming = False
        for placed in await self._rules.every_placed():
            if not await self._frees(placed, path) or not await self.ready(placed, most=1):
                continue
            if placed.rule.timing is Timing.PRESSED:
                asked_only = True
                continue
            await self._queue_rule(placed.rule, by=None)
            coming = True
        if coming:
            return Room(MAKING_ROOM, coming=True)
        return Room(ONLY_WHEN_ASKED, coming=False) if asked_only else None

    async def _frees(self, placed: Placed, path: Path) -> bool:
        source = await self._library.get_root(placed.source.root_id)
        target = await self._library.get_root(placed.target.root_id)
        if source is None or target is None:
            return False
        from_base, to_base = Path(source.abs_path), Path(target.abs_path)
        try:
            return await ask(
                from_base, partial(same_filesystem, path, from_base)
            ) and not await ask(to_base, partial(same_filesystem, path, to_base))
        except lanes.StoppedAnswering:
            return False

    async def keep_going(self, stop: asyncio.Event, *, every: float = LOOK_EVERY) -> None:
        unlisten = self._queue.listen_for_ends(self._heard.set)
        try:
            while not stop.is_set():
                began = time.monotonic()
                self._heard.clear()
                await self._settle_and_look()
                gap = min(every, max(HEARD_EVERY, HEARD_SHARE * (time.monotonic() - began)))
                await first_of([stop], gap)
                await self._until_heard(stop, began + every)
        finally:
            unlisten()

    async def _until_heard(self, stop: asyncio.Event, until: float) -> None:
        while not stop.is_set() and (left := until - time.monotonic()) > 0:
            await first_of([stop, self._heard], left)
            if any(self._waiting.values()):
                return
            self._heard.clear()

    async def _settle_and_look(self) -> None:
        try:
            await self._organizer.settle_moves()
            if self.changer is not None:
                await self.changer.settle()
            await self.look()
        except Exception:
            log.exception("organize.looking_failed")

    async def queue_move(
        self, asset_ids: Sequence[str], *, folder_id: str, by: str, location_id: str | None
    ) -> str:
        payload: dict[str, Any] = {"actor_id": by, "folder_id": folder_id, "asset_ids": asset_ids}
        if location_id is not None:
            payload["location_id"] = location_id
        return await self._queue.enqueue(MOVE_FILES, payload, requested_by=by)

    async def queue_whole(
        self, selections: Selections, selection: SelectionAsked, folder_id: str, *, by: Viewer
    ) -> str:
        if await self._library.get_folder(folder_id) is None:
            raise NotFound("Sift can't find that folder.")

        async def queued(_kept: Kept, with_task: WithTask) -> str:
            return await self._queue.enqueue(
                MOVE_FILES,
                {
                    "actor_id": by.id,
                    "folder_id": folder_id,
                    "selection": selection.model_dump(),
                },
                requested_by=by.id,
                with_row=with_task,
            )

        return await selections.hand_over(by, selection, queued)

    async def _files_of(self, context: JobContext, actor: Viewer) -> list[str]:
        asked = context.payload.get("selection")
        if asked is not None and self.selections is not None:
            try:
                return await self.selections.files_for(
                    SelectionAsked.model_validate(asked), user_id=actor.id, job_id=context.job.id
                )
            except SelectionRefused as refused:
                raise JobFailedPermanently(str(refused.detail)) from refused
        raw = context.payload.get("asset_ids")
        return [one for one in raw if isinstance(one, str)] if isinstance(raw, list) else []

    async def _cannot_take(self, root: Root | None, rel_path: str, size: int) -> str | None:
        return await cannot_take(root, rel_path, size)

    async def run(self, context: JobContext) -> Ended | None:
        with waiting_for_held(TASK_WAIT_SECONDS):
            return await self._run(context)

    async def _run(self, context: JobContext) -> Ended | None:
        await self._organizer.settle_moves()
        rule_id = context.payload.get("rule_id")
        if self.changer is not None and isinstance(context.payload.get(FOLDER_CHANGE), str):
            return await self.changer.run(context)
        if isinstance(rule_id, str):
            return await self._drain(context, rule_id)
        return await self._carry(context)

    async def _drain(self, context: JobContext, rule_id: str) -> Ended | None:
        rule = await self._rules.get(rule_id)
        placed = None if rule is None else await self._rules.placed(rule)
        if placed is None:
            return Ended(Ending.NO_LONGER_APPLIES, RULE_GONE if rule is None else FOLDER_GONE)
        root = await self._library.get_root(placed.target.root_id)
        pressed = self._use_press(rule_id, context.job.requested_by)
        owed = placed.rule.timing is Timing.PRESSED and not pressed
        until = placed.rule.said_at if owed else None
        ready = await self.ready(placed, pressed=pressed, until=until)
        left = self._left.stayed(rule_id)
        if not ready:
            await self._tidy(placed, [])
            await self._rules.say(rule_id, self._said(rule_id), now=until or self._organizer.now())
            return Ended(
                Ending.NOTHING_TO_DO, left.words() or self._waits_for(rule_id) or NOTHING_READY
            )
        tally = _Tally(context, total=sum(one.size for one in ready))
        tally.stayed.add_all(left)
        await context.set_units(len(ready))
        started = self._organizer.now()
        try:
            async with Flight(await pace_of(root)) as flight:
                for one in ready:
                    if await self._turn_over(placed.rule, started, pressed=pressed):
                        tally.gave_way = True
                        break
                    await _between(context)
                    await flight.start(
                        partial(
                            held_by_the_target,
                            root,
                            partial(self._one_ready, one, placed, root, tally),
                        ),
                        size=one.size,
                        key=one.to_rel_path.casefold(),
                        room=partial(self._cannot_take, root, one.to_rel_path),
                    )
        except _Wait as waiting:
            await self._touched(tally.assets)
            waits = placed.rule.waits + 1
            retry = waited(waits)
            now = self._organizer.now()
            await self._rules.say(
                rule_id, str(waiting), waits=waits, wait_until=now + retry, now=now
            )
            raise JobHeld(str(waiting), retry_in=retry) from waiting
        except lanes.StoppedAnswering:
            await self._touched(tally.assets)
            raise
        await self._touched(tally.assets)
        said = self._said(rule_id, tally.stayed)
        await self._rules.say(rule_id, said, now=until or self._organizer.now())
        await self._tidy(placed, tally.out)
        return tally.ended()

    async def _tidy(self, placed: Placed, out: Sequence[Out]) -> None:
        ruled = {one.folder_id for one in await self._rules.all()}
        await self._emptied.remove(placed, ruled, out)

    def _said(self, rule_id: str, stayed: transfer.Stayed | None = None) -> str | None:
        left = self._left.stayed(rule_id)
        words = (stayed or left).words()
        again = WHEN_AGAIN if words is not None and left.files else None
        return " ".join(one for one in (words, again, self._waits_for(rule_id)) if one) or None

    def _waits_for(self, rule_id: str) -> str | None:
        waiting = self._waiting.get(rule_id, 0)
        if waiting == 1:
            return "Sift is still processing 1 file. It can move when Sift is done."
        many = f"Sift is still processing {waiting:,} files. They can move when Sift is done."
        return many if waiting else None

    def _use_press(self, rule_id: str, by: str | None) -> bool:
        pressed = by is not None or rule_id in self._pressed
        self._pressed.discard(rule_id)
        return pressed

    async def _turn_over(self, rule: Rule, started: int, *, pressed: bool) -> bool:
        if self._organizer.now() - started < TURN:
            return False
        mine = {"rule_id": rule.id}
        if not any(one != mine for one in await self._queue.queued_payloads(MOVE_FILES)):
            return False
        await self._queue_rule(rule, by=None)
        if pressed:
            self._pressed.add(rule.id)
        return True

    async def _one_ready(
        self, one: Ready, placed: Placed, root: Root | None, tally: _Tally
    ) -> None:
        try:
            moved, move_id = await self._move_ready(one, placed)
        except OrganizeRefused as refused:
            if (why := await self._cannot_take(root, one.to_rel_path, 0)) is not None:
                raise _Wait(why) from refused
            tally.stayed.refused(refused)
            if (bases := await self._bases(placed)) is not None:
                now = self._organizer.now()
                await self._left.refused(placed, bases, one.trip, refused, now=now)
            return
        self._left.moved(placed.rule.id, one.location.id)
        tally.out.append(Out(one.archive or one.location.rel_path, move_id))
        await tally.moved(moved, one.size)

    async def _move_ready(self, one: Ready, placed: Placed) -> tuple[list[str], str | None]:
        root_id = placed.target.root_id
        with transfer.checking(whole=placed.rule.checked):
            if one.archive is not None:
                pictures = await self._organizer.move_archive_to(
                    one.location.root_id, one.archive, root_id=root_id, rel_path=one.to_rel_path
                )
                return pictures, None
            moved = await self._organizer.move_to(
                one.location.id, root_id=root_id, rel_path=one.to_rel_path
            )
        return [moved.asset_id], moved.move_id

    async def _carry(self, context: JobContext) -> Ended | None:
        actor = await self._access.load_viewer(
            context.require_str(
                "actor_id", "Sift couldn't tell who started this task. Start the task again."
            ),
            show_hidden=True,
        )
        folder_id = context.require_str("folder_id", "This task needs the folder to move to.")
        folder = await self._library.get_folder(folder_id)
        if actor is None or folder is None:
            return Ended(Ending.NO_LONGER_APPLIES, NOBODY if actor is None else FOLDER_GONE)
        asset_ids = await self._files_of(context, actor)
        location_id = context.payload.get("location_id")
        copy = location_id if isinstance(location_id, str) else None
        located = await self._content.locations_of(asset_ids)
        sizes = {
            one: sum(each.size_bytes or 0 for each in located.get(one, [])) for one in asset_ids
        }
        root = await self._library.get_root(folder.root_id)
        tally = _Tally(context, total=sum(sizes.values()))
        await context.set_units(len(asset_ids))
        whole = "selection" in context.payload
        if whole and not await self._any_hidden(asset_ids):
            tally.of = len(asset_ids)
        name = f"{folder.rel_path}/x" if folder.rel_path else "x"
        try:
            async with Flight(await pace_of(root)) as flight:
                for asset_id in asset_ids:
                    await _between(context)
                    here = located.get(asset_id, [])
                    if _already_in(here, folder.root_id, folder.rel_path, copy):
                        await tally.moved([asset_id], sizes[asset_id])
                        continue
                    pressed = partial(
                        held_by_the_target,
                        root,
                        partial(
                            self._one_pressed,
                            asset_id,
                            folder_id,
                            actor,
                            copy,
                            tally,
                            sizes[asset_id],
                        ),
                    )
                    await flight.start(
                        pressed,
                        size=sizes[asset_id],
                        key=_name_of(here, copy),
                        room=partial(self._cannot_take, root, name),
                    )
        except _Wait as waiting:
            await self._touched(tally.assets)
            waits = self._waits.get(folder.root_id, 0) + 1
            self._waits[folder.root_id] = waits
            raise JobHeld(str(waiting), retry_in=waited(waits)) from waiting
        except lanes.StoppedAnswering:
            await self._touched(tally.assets)
            raise
        self._waits.pop(folder.root_id, None)
        await self._touched(tally.assets)
        if whole and tally.acts:
            await context.keep({UNDO: {"kind": "press", "id": tally.act, "of": tally.acts}})
        return tally.ended()

    async def _any_hidden(self, asset_ids: Sequence[str]) -> bool:
        for start in range(0, len(asset_ids), PAGE):
            if await held_among(self._db, asset_ids[start : start + PAGE]):
                return True
        return False

    async def _one_pressed(
        self,
        asset_id: str,
        folder_id: str,
        actor: Viewer,
        copy: str | None,
        tally: _Tally,
        size: int,
    ) -> None:
        try:
            moved = await self._organizer.move(
                asset_id, folder_id=folder_id, actor=actor, location_id=copy
            )
        except OrganizeRefused as refused:
            tally.stayed.refused(refused)
            return
        if moved.act_id:
            tally.act, tally.acts = moved.act_id, tally.acts + 1
        await tally.moved([asset_id], size)


async def pace_of(root: Root | None) -> Pace:
    if root is None:
        return Pace()
    base = Path(root.abs_path)
    try:
        return await ask(base, partial(pace_for, base / "file"))
    except lanes.StoppedAnswering:
        return Pace()


async def held_by_the_target(
    root: Root | None, work: Callable[[], Coroutine[Any, Any, None]]
) -> None:
    try:
        await work()
    except lanes.StoppedAnswering as stopped:
        if (why := await cannot_take(root, "x", 0)) is not None:
            raise _Wait(why) from stopped
        raise


def _name_of(locations: list[Location], copy: str | None) -> str:
    for location in locations:
        if copy is None or location.id == copy:
            return location.filename.casefold()
    return ""


async def cannot_take(root: Root | None, rel_path: str, size: int) -> str | None:
    base = Path(root.abs_path) if root is not None else None
    if base is None:
        return AWAY
    try:
        if not await ask(base, partial(os.path.isdir, system_path(base))):
            return AWAY
        directory = await ask(base, partial(_nearest_existing, base, base / rel_path))
        return None if await ask(directory, partial(transfer.room_for, directory, size)) else FULL
    except lanes.StoppedAnswering:
        return AWAY


def _already_in(
    locations: list[Location], root_id: str, folder_rel_path: str, copy: str | None
) -> bool:
    for location in locations:
        if copy is not None and location.id != copy:
            continue
        parent = location.rel_path.rpartition("/")[0]
        if (location.root_id, parent) == (root_id, folder_rel_path):
            return True
    return False


class _Tally:
    def __init__(self, context: JobContext, *, total: int) -> None:
        self._context = context
        self._total = total
        self._done = 0
        self._files = 0
        self.assets: list[str] = []
        self.stayed = transfer.Stayed()
        self.out: list[Out] = []
        self.of: int | None = None
        self.acts = 0
        self.act = ""
        self.gave_way = False

    async def moved(self, asset_ids: Sequence[str], size: int) -> None:
        self.assets.extend(asset_ids)
        self._files += 1
        self._done += size
        done = self._done / self._total if self._total else 1.0
        if self.of is None:
            await self._context.report_progress(done)
            return
        reached = self._files + self.stayed.files
        await self._context.report_progress(done, f"{reached:,} of {files_said(self.of)}")

    def ended(self) -> Ended | None:
        return Ended(Ending.PARTLY if self.stayed.files else None, self.said())

    def said(self) -> str:
        moved = self._files
        head = f"Moved {files_said(moved)} ({size_said(self._done)})."
        stayed = self.stayed.words()
        said = head if stayed is None else f"{head} {stayed}"
        return f"{said} {GAVE_WAY}" if self.gave_way else said


def _ruled(placed: Placed, every: list[Placed], locations: list[Location]) -> Iterator[Location]:
    for location in locations:
        path = location.archive_rel_path or location.rel_path
        if not placed.source.holds(location.root_id, path):
            continue
        ruling = nearest(every, location.root_id, path)
        if ruling is not None and ruling.rule.id == placed.rule.id:
            yield location


def _size_or_none(path: Path) -> int | None:
    try:
        return os.stat(system_path(path)).st_size
    except OSError:
        return None


def _nearest_existing(base: Path, path: Path) -> Path:
    candidate = path.parent
    while base in candidate.parents and not os.path.isdir(system_path(candidate)):
        candidate = candidate.parent
    return candidate


async def _between(context: JobContext) -> None:
    await context.raise_if_canceled()
    if context.stopping() == STOP_TO_PAUSE:
        raise JobPaused("paused between two files")


SILENT_NOW = (
    "Sift can't connect to the library folder. Check that its drive is connected, then try again."
)


async def undo_moves(
    organizer: Organizer, moves: Sequence[str], viewer: Viewer, *, touched: Touched
) -> Reversal:
    returned: list[str] = []
    kept: tuple[str, str] | None = None
    by_a_rule = False
    with waiting_for_held():
        for move_id in reversed(moves):
            try:
                undone = await organizer.undo(move_id, actor=viewer)
                returned.append(undone.asset_id)
                by_a_rule = by_a_rule or undone.left_by_rules
            except OrganizeRefused as refused:
                kept = kept or (str(refused), refused.counted)
            except lanes.StoppedAnswering:
                kept = kept or (NOT_ANSWERING, SILENT_NOW)
    if returned:
        await touched(returned)
    said = LEFT_AFTER_UNDO if by_a_rule else None
    if kept is not None:
        said = kept[0] if len(moves) == 1 else _back_in_part(len(returned), len(moves), kept[1])
    return Reversal(put_back=len(returned), of=len(moves), said=said)


def _back_in_part(back: int, of: int, why: str) -> str:
    if back == 0:
        return f"Sift couldn't move any of the {of:,} files back. {why}"
    left = of - back
    stay = (
        "The other file wasn't moved back"
        if left == 1
        else f"The other {left:,} weren't moved back"
    )
    return f"Sift moved {back:,} of {of:,} files back. {stay}. {why}"


class MoveReceipts:
    name = MOVE_QUEUE
    reversible = True

    def __init__(self, organizer: Organizer, *, touched: Touched) -> None:
        self._organizer = organizer
        self._touched = touched

    def is_final(self, payload: str) -> bool:
        return emptied.FOLDERS in payload_held(payload) and not moves_of(payload)

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> Reversal:
        return await undo_moves(self._organizer, moves_of(payload), viewer, touched=self._touched)

    def worded(self, recorded: Recorded) -> Worded | None:
        file = next((one for one in recorded.subjects if one.kind == "asset"), None)
        if file is None:
            return emptied.worded(recorded)
        said: tuple[Piece, ...] = (
            DOER,
            " moved ",
            Named(kind="asset", id=file.id, recorded=file.name),
        )
        if recorded.object_id is None:
            return Worded(said=said)
        folder = Named(
            kind="folder", id=recorded.object_id, recorded=recorded.object_name, kind_said=True
        )
        return Worded(said=(*said, " to ", folder))


def register_mover(mover: Mover) -> None:
    register_handler(MOVE_FILES, mover.run, name="Moving files", family=Family.OTHER, alone=True)


MOVER: Part[Mover] = Part("organize_mover")
