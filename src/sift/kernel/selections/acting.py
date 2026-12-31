# SPDX-License-Identifier: AGPL-3.0-or-later
"""An action over a whole kept selection, carried out as a task a page of files at a time.

The feature that owns an action says what it does with a page of files (`Action`) by calling its
own service, the one a press on a few files calls. Everything else is here once: whose selection it
is and what they may act on now, the size of a write, the place a stop left it at, and the words on
its row. Each page's place is written down as it ends, so Sift stopping between two pages loses
none: the next run begins at the page after the last one finished.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.job_lines import Counted, Run, held_among, kept, plain
from sift.kernel.access.sentences_pieces import files as files_said
from sift.kernel.db import Database
from sift.kernel.db_writer import (
    PRESS_FIRST_PAGE,
    PRESS_HOLD_TARGET_MS,
    PagePacer,
    timed_writes,
)
from sift.kernel.jobs import (
    STOP_TO_HAND_BACK,
    STOP_TO_PAUSE,
    Ended,
    Ending,
    JobContext,
    JobFailedPermanently,
    JobPaused,
    JobQueue,
)
from sift.kernel.log import get_logger
from sift.kernel.selections.asked import SelectionAsked
from sift.kernel.selections.store import (
    PAGE_FILES,
    UNDO,
    SelectionRefused,
    Selections,
    WithTask,
)
from sift.kernel.selections.store import Kept as KeptSelection

log = get_logger(__name__)

#: The task, whatever the action is.
ACT_ON_SELECTION: Final = "act_on_selection"

#: Its row's title for a reader whose Hidden held every file of it.
NAME: Final = "Working on selected files"

NOT_THEIRS_NOW: Final = (
    "The person who started this doesn't have permission to do it anymore, so Sift stopped."
)


@dataclass(frozen=True, slots=True)
class Words:
    """What an action is called: words before the count, then words that count its files, for one
    and for more, with `{n}` where the number goes."""

    one: str
    many: str
    before: Sequence[Run] = ()

    def counting(self, files: int, held: Mapping[str, int]) -> list[Run]:
        return [*self.before, Counted(files, self.one, self.many, held)]


def words_of_one_thing(thing: Run, asked: Mapping[str, Any], *, done: bool) -> Words:
    """What putting files on one thing, or taking them off it, is called: `asked["add"]` says
    which. "Add to the Photo Set dunes: 12 files"."""
    put, took = ("Added to ", "Removed from ") if done else ("Add to ", "Remove from ")
    stop = "." if done else ""
    before = (put if asked["add"] else took, thing)
    return Words(f": {{n}} file{stop}", f": {{n}} files{stop}", before)


@dataclass(frozen=True, slots=True)
class Press:
    """Some files of a page, checked for this viewer a moment ago, and what to do with them."""

    viewer: Viewer
    files: Sequence[str]
    #: What was asked for, as the route put it (`Actions.start`).
    asked: Mapping[str, Any]
    #: What the action keeps from one page to the next, as ids and numbers: the one History line
    #: its pages add to.
    carried: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Action:
    """One thing that can be done to a whole selection."""

    name: str
    admins_only: bool
    #: The row's title, and what it says was done, for what was asked.
    title: Callable[[Mapping[str, Any]], Words]
    done: Callable[[Mapping[str, Any]], Words]
    #: Do it to these files, through the service a press on a few calls; the files it changed.
    carry_out: Callable[[Press], Awaitable[Sequence[str]]]
    #: What follows from it once for the files a run did, however many pages they were: the word
    #: index is written in a few large writes, as each small one makes a later one merge them.
    settle: Callable[[Sequence[str]], Awaitable[None]] | None = None
    #: The History line's own Undo of it, as an `UndoPoint`'s kind and id, from `Press.carried`;
    #: None for what History takes back nowhere.
    undo: Callable[[Mapping[str, Any]], tuple[str, str] | None] | None = None


@dataclass(slots=True)
class _SoFar:
    """What an action has come to, as the task's payload carries it from one page to the next."""

    #: The next page to do, and the first page `Action.settle` has not had.
    page: int = 0
    settled: int = 0
    changed: int = 0
    unchanged: int = 0
    left_out: int = 0
    #: How many of the changed files each person's Hidden holds, by their id.
    changed_held: dict[str, int] = field(default_factory=dict)
    carried: dict[str, Any] = field(default_factory=dict)

    @property
    def reached(self) -> int:
        return self.changed + self.unchanged + self.left_out

    @property
    def ending(self) -> Ending | None:
        """What a finished run's note says of it, in the row's one word; None is done."""
        if self.left_out:
            return Ending.PARTLY
        return None if self.changed else Ending.NOTHING_TO_DO


@dataclass(frozen=True, slots=True)
class _Ended:
    """How a run ended: its row's words, and whether files are left to do."""

    note: list[Run]
    names: Mapping[str, Any] = field(default_factory=dict)
    ending: Ending | None = None
    more: bool = False
    refused: bool = False


class Actions:
    """What can be done to a whole selection, and the task that does it."""

    def __init__(
        self, database: Database, access: Repository, queue: JobQueue, selections: Selections
    ) -> None:
        self._db = database
        self._access = access
        self._queue = queue
        self._selections = selections
        self._actions: dict[str, Action] = {}
        selections.titled_by(self._title_before)

    def register(self, action: Action) -> None:
        """Declare an action. Called at start, by the feature whose service it calls."""
        if action.name in self._actions:
            raise ValueError(f"an action named {action.name!r} is already registered")
        self._actions[action.name] = action

    async def start(
        self, viewer: Viewer, selection: SelectionAsked, name: str, asked: Mapping[str, Any]
    ) -> str:
        """Hand a selection to the task that does this to every file of it; the task's id."""

        async def queued(found: KeptSelection, with_task: WithTask) -> str:
            # No count yet: how many of the files are in somebody's Hidden is read by the task.
            return await self._queue.enqueue(
                ACT_ON_SELECTION,
                {
                    "action": name,
                    "asked": dict(asked),
                    "selection": selection.model_dump(),
                    "actor_id": viewer.id,
                    "show_hidden": viewer.show_hidden,
                    "title": NAME,
                },
                requested_by=viewer.id,
                with_row=with_task,
            )

        return await self._selections.hand_over(viewer, selection, queued)

    def _title_before(self, payload: Mapping[str, Any], files: int) -> dict[str, Any]:
        """What an action's row will be titled once it begins, for the one who asked for it."""
        action = self._actions.get(str(payload.get("action")))
        if action is None:
            return {}
        asked = SelectionAsked.model_validate(payload["selection"])
        total = max(0, files - len(set(asked.except_ids)))
        return kept(title=action.title(payload["asked"]).counting(total, {}), counting=NAME)

    async def run(self, context: JobContext) -> Ended:
        """Carry out the task: the page in hand is always finished, whoever asks it to stop."""
        called_off = asyncio.Event()
        stretch = asyncio.create_task(self._stretch(context, called_off))
        try:
            ended = await asyncio.shield(stretch)
        except asyncio.CancelledError:
            called_off.set()
            ended = await stretch
            await context.say_canceled(ended.names, plain(ended.note))
            raise
        await context.keep(ended.names)
        if ended.refused:
            raise JobFailedPermanently(plain(ended.note))
        if ended.more and context.stopping() == STOP_TO_HAND_BACK:
            await context.carry_forward({**context.payload, **ended.names})
        await context.set_note(plain(ended.note))
        if ended.more:
            raise JobPaused(plain(ended.note))
        return Ended(ended.ending)

    async def _stretch(self, context: JobContext, called_off: asyncio.Event) -> _Ended:
        """One run at the selection, as far as a stop or its end."""
        payload = context.payload
        action = self._actions[str(payload["action"])]
        selection = SelectionAsked.model_validate(payload["selection"])
        actor_id = context.require_str(
            "actor_id", "Sift couldn't tell who started this task. Start the task again."
        )
        viewer = await self._access.load_viewer(actor_id, show_hidden=bool(payload["show_hidden"]))
        if viewer is None or (action.admins_only and not viewer.is_admin):
            return _Ended([NOT_THEIRS_NOW], refused=True)
        try:
            found = await self._selections.take_up(
                selection, user_id=actor_id, job_id=context.job.id
            )
        except SelectionRefused as refused:
            return _Ended([str(refused.detail)], refused=True)
        total = max(0, found.files - len(set(selection.except_ids)))
        await context.set_units(total)
        run = _Run(
            self, context, action, viewer, selection, total, _SoFar(**payload.get("so_far", {}))
        )
        await run.titled()
        try:
            more = await self._pages(run, called_off)
        finally:
            await run.settle()
        log.info("selections.acted", action=action.name, files=run.so_far.reached, more=more)
        note = run.note(more=more)
        return _Ended(note, {**run.names(note), **run.undo()}, run.so_far.ending, more=more)

    async def _pages(self, run: _Run, called_off: asyncio.Event) -> bool:
        """The pages from where the run begins; whether a stop left some of them."""
        while (
            page := await self._selections.page(run.viewer, run.selection, run.so_far.page)
        ) is not None:
            if called_off.is_set() or run.context.stopping() in (STOP_TO_HAND_BACK, STOP_TO_PAUSE):
                return True
            await run.do(page.allowed, left_out=page.skipped)
        return False

    async def files_between(self, selection: SelectionAsked, start: int, stop: int) -> list[str]:
        """The files of some of a selection's pages."""
        files: list[str] = []
        for page in range(start, stop):
            files += await self._selections.ids_on(selection, page) or []
        return files

    async def held_in(self, selection: SelectionAsked) -> dict[str, int]:
        """How many of a selection's files each person's Hidden holds."""
        held: Counter[str] = Counter()
        page = 0
        while (files := await self._selections.ids_on(selection, page)) is not None:
            held.update(await held_among(self._db, files))
            page += 1
        return dict(held)

    async def held_of(self, files: Sequence[str]) -> dict[str, int]:
        return await held_among(self._db, files)


@dataclass
class _Run:
    """One run of the task: what it is doing, and what it has come to."""

    actions: Actions
    context: JobContext
    action: Action
    viewer: Viewer
    selection: SelectionAsked
    total: int
    so_far: _SoFar
    #: How many of the selection's files each person's Hidden holds.
    held: dict[str, int] = field(default_factory=dict)
    pacer: PagePacer = field(
        default_factory=lambda: PagePacer(
            PRESS_FIRST_PAGE, most=PAGE_FILES, target_ms=PRESS_HOLD_TARGET_MS
        )
    )

    @property
    def asked(self) -> Mapping[str, Any]:
        asked: Mapping[str, Any] = self.context.payload["asked"]
        return asked

    async def titled(self) -> None:
        """The row's title, with its count: said once it is known whose Hidden the files are in."""
        self.held = await self.actions.held_in(self.selection)
        await self.context.keep(self.names())

    async def do(self, files: Sequence[str], *, left_out: int) -> None:
        """One page: its files a few at a time, each write sized by what the last one held the
        writer for, then the place written down."""
        so_far = self.so_far
        changed: list[str] = []
        at = 0
        while at < len(files):
            some = files[at : at + self.pacer.size]
            with timed_writes() as held:
                changed += await self.action.carry_out(
                    Press(self.viewer, some, self.asked, so_far.carried)
                )
            at += len(some)
            self.pacer.held(held.ms, carried=len(some))
            await asyncio.sleep(self.pacer.pause)
        so_far.page += 1
        so_far.changed += len(changed)
        so_far.unchanged += len(files) - len(changed)
        so_far.left_out += left_out
        if self.held and changed:
            among = await self.actions.held_of(changed)
            so_far.changed_held = dict(Counter(so_far.changed_held) + Counter(among))
        await self.context.keep(self.names())
        # The same line for every reader, so no count where somebody's Hidden holds a file of it.
        said = None if self.held else f"{so_far.reached:,} of {files_said(self.total)}"
        await self.context.report_progress(min(0.99, so_far.reached / max(self.total, 1)), said)

    async def settle(self) -> None:
        """What follows from the pages done since it last followed, a stretch cut short between
        two of them included."""
        so_far = self.so_far
        if self.action.settle is None or so_far.settled == so_far.page:
            return
        await self.action.settle(
            await self.actions.files_between(self.selection, so_far.settled, so_far.page)
        )
        so_far.settled = so_far.page

    def note(self, *, more: bool) -> list[Run]:
        """What it did, in a sentence or a few."""
        so_far = self.so_far
        words = self.action.done(self.asked)
        said = words.counting(so_far.changed, so_far.changed_held)
        if not so_far.changed:
            said = ["No files changed."]
        if self.held:
            # The rest are counted over files a reader's Hidden may hold, so they go uncounted.
            if so_far.left_out:
                said.append(" Sift couldn't open some files, so it didn't change them.")
            return said
        left = self.total - so_far.reached if more else 0
        for count, one, many in (
            (
                so_far.unchanged,
                "{n} file was already up to date.",
                "{n} files were already up to date.",
            ),
            (
                so_far.left_out,
                "Sift couldn't open {n} file, so it didn't change it.",
                "Sift couldn't open {n} files, so it didn't change them.",
            ),
            (left, "Stopped with {n} file remaining.", "Stopped with {n} files remaining."),
        ):
            if count > 0:
                said.append(Counted(count, f" {one}", f" {many}"))
        return said

    def undo(self) -> dict[str, Any]:
        """How what it did is taken back, for the row to keep; nothing where it is not."""
        if self.action.undo is None or not self.so_far.changed:
            return {}
        point = self.action.undo(self.so_far.carried)
        return {} if point is None else {UNDO: {"kind": point[0], "id": point[1]}}

    def names(self, note: Sequence[Run] = ()) -> dict[str, Any]:
        """What the row keeps: its lines by id, and where the next run begins. No note until a run
        ends: until then the row says how far it is."""
        title = self.action.title(self.asked).counting(self.total, self.held)
        so_far = self.so_far
        return {
            "title": plain(title),
            "so_far": {
                "page": so_far.page,
                "settled": so_far.settled,
                "changed": so_far.changed,
                "unchanged": so_far.unchanged,
                "left_out": so_far.left_out,
                "changed_held": so_far.changed_held,
                "carried": so_far.carried,
            },
            **kept(title=title, note=note, counting=NAME),
        }
