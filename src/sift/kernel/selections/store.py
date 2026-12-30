# SPDX-License-Identifier: AGPL-3.0-or-later
"""The selections Sift keeps: made from what a wall was asked, read back a page at a time.

A selection is the list of files as they stood when it was made, so an action that changes what
the wall matches never loses its place, and a file imported since is not in it. Each read of a page
asks which of its files its User may act on at that moment.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from fastapi import HTTPException, status

from sift.kernel.access import Actionable, Concealment, Repository, Viewer
from sift.kernel.access.job_lines import SAID, lines_for
from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.db import Database, Row
from sift.kernel.db_writer import PagePacer, timed_writes
from sift.kernel.http import IN_WORDS
from sift.kernel.ids import new_id
from sift.kernel.jobs import TERMINAL_STATES, Job, JobQueue
from sift.kernel.jobs.registry import job_name
from sift.kernel.log import get_logger
from sift.kernel.selections.asked import SelectionAsked
from sift.kernel.wiring import Part

log = get_logger(__name__)

#: The files of one kept page: what an action is handed at a time.
PAGE_FILES: Final = 500

#: The most files listed while the press waits; past it, a task lists them.
MOST_WHILE_WAITING: Final = 50_000

#: How long a selection is kept after it was made.
KEPT_SECONDS: Final = 24 * 60 * 60

#: The most selections one User keeps at once, whichever walls they were made on.
MOST_KEPT: Final = 8

#: How long after its task ended a selection stays, for the page that says how it went and offers
#: its Undo: a browser slows a tab nobody is looking at to one question a minute.
TOLD_SECONDS: Final = 10 * 60

#: The task that lists the files of a large selection.
LIST_FILES: Final = "list_selection"

#: The payload's key for how what a task did is taken back, as History's own Undo of it: the kind
#: and id of an `UndoPoint`. A `press` says how many acts it is `of`, which its line must hold.
UNDO: Final = "undo"

#: Kept pages per write, first and at most: later writes are sized by `PagePacer`.
_FIRST_PAGES = 20
_MOST_PAGES = 400

GONE: Final = "That selection isn't there anymore. Select the files again."
NOT_LISTED: Final = "Sift couldn't list the files in that selection. Select them again."
NOTHING_IN_IT: Final = "There are no files in that selection. Select some files first."

#: The files a wall shows a viewer, from what it was asked.
Lister = Callable[[Viewer, Mapping[str, Any]], Awaitable[Sequence[str]]]

#: What a task that has not begun is called, as its payload will keep it, from that payload and how
#: many files its selection has; empty for a task it does not know.
Titles = Callable[[Mapping[str, Any], int], Mapping[str, Any]]

#: A statement written with a task as it is queued: `JobQueue.enqueue`'s `with_row`.
WithTask = tuple[str, tuple[Any, ...]]

_INSERT = (
    "INSERT INTO selections"
    " (id, user_id, wall, created_at, files, question, show_hidden, concealment)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
)
#: What a new one takes the place of: one a wall, and the newest few of all of them.
_OLDER = """
SELECT id, job_id FROM selections
 WHERE user_id = :user AND dropped = 0 AND id <> :made
   AND (wall = :wall OR id NOT IN (SELECT id FROM selections WHERE user_id = :user
                                    AND dropped = 0 ORDER BY id DESC LIMIT :most))
"""
_OF_ID = "SELECT * FROM selections WHERE id = ?"
_DROP = "UPDATE selections SET dropped = 1 WHERE id = ? AND user_id = ?"
_OLD = "SELECT id, job_id FROM selections WHERE dropped = 0 AND created_at < ?"
_DROP_THESE = (
    "UPDATE selections SET dropped = 1 WHERE id IN (SELECT value FROM json_each(?)) AND dropped = 0"
)
_DROPPED = "SELECT id, job_id FROM selections WHERE dropped = 1 ORDER BY id"
_WRITE_PAGE = "INSERT INTO selection_pages (selection_id, page, files) VALUES (?, ?, ?)"
_LISTED = "UPDATE selections SET files = ?, question = NULL WHERE id = ?"
_CLEAR_PAGES = (
    "DELETE FROM selection_pages WHERE rowid IN"
    " (SELECT rowid FROM selection_pages WHERE selection_id = ? LIMIT ?)"
)
_FORGET = "DELETE FROM selections WHERE id = ?"
_PAGE = "SELECT files FROM selection_pages WHERE selection_id = ? AND page = ?"
#: Bound to the task first, as the queue writes it.
_HELD_BY = "UPDATE selections SET job_id = ? WHERE id = ?"


class SelectionRefused(HTTPException):
    """A selection that can't be used, in the words the screen says."""

    def __init__(self, code: int, words: str) -> None:
        super().__init__(code, words, headers=IN_WORDS)


def title_of(job: Job) -> str:
    """What a task's row is titled, where it keeps no line that names anything."""
    return str(job.payload.get("title") or job_name(job.type))


def busy_with(job: Job, title: str | None = None) -> SelectionRefused:
    """The refusal of a second action on one selection, naming the first: by `title` as the one
    who asked reads it, else with nothing named, for words every admin reads."""
    title = title or title_of(job)
    return SelectionRefused(
        status.HTTP_409_CONFLICT,
        f'Sift is still working on that selection: "{title}". Wait for it to finish, then try again.',
    )


@dataclass(frozen=True, slots=True)
class Kept:
    """One selection as it is kept."""

    id: str
    user_id: str
    wall: str
    created_at: int
    files: int
    #: What the wall was asked, while its files are still to be listed; None once they are.
    question: Mapping[str, Any] | None
    show_hidden: bool
    concealment: Concealment
    job_id: str | None
    dropped: bool

    @property
    def listed(self) -> bool:
        return self.question is None

    @property
    def pages(self) -> int:
        return -(-self.files // PAGE_FILES)


def _kept(row: Row) -> Kept:
    return Kept(
        id=str(row["id"]),
        user_id=str(row["user_id"]),
        wall=str(row["wall"]),
        created_at=int(row["created_at"]),
        files=int(row["files"]),
        question=None if row["question"] is None else json.loads(row["question"]),
        show_hidden=bool(row["show_hidden"]),
        concealment=Concealment(row["concealment"]),
        job_id=row["job_id"],
        dropped=bool(row["dropped"]),
    )


class Selections:
    """Every kept selection, and the one place its files are read from."""

    def __init__(
        self,
        database: Database,
        access: Repository,
        queue: JobQueue,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._access = access
        self._queue = queue
        self._clock = clock
        self._lister: Lister | None = None
        self._titles: Titles | None = None
        #: Only one list at a time is held in memory, and two readers of one selection list it once.
        self._listing = asyncio.Lock()
        #: Between a selection found free and the task that takes it, and while one is let go: its
        #: files are deleted where no task has it, so a press on its way is not passed over.
        self._taking = asyncio.Lock()

    def listed_by(self, lister: Lister) -> None:
        """Hand in what reads a wall's files. Called once, at start."""
        self._lister = lister

    def titled_by(self, titles: Titles) -> None:
        """Hand in what names a task that has not begun. Called once, at start."""
        self._titles = titles

    async def make(
        self, viewer: Viewer, question: Mapping[str, Any], *, wall: str, files: int
    ) -> Kept:
        """Keep what a wall shows this viewer: `question` as its lister reads it, `files` as the
        wall counted them. Listed before this answers where they are few, else by a task."""
        made = new_id()
        if files > MOST_WHILE_WAITING:
            async with self._taking:
                await self._insert(made, viewer, question, wall=wall, files=files)
            await self._queue.enqueue(
                LIST_FILES,
                {"selection_id": made},
                requested_by=viewer.id,
                with_row=(_HELD_BY, (made,)),
            )
        else:
            listed = await self._read(viewer, question)
            async with self._taking:
                await self._insert(made, viewer, question, wall=wall, files=len(listed))
            await self._write(made, listed)
        await self.clear()
        return await self._row(made)

    async def _insert(
        self, made: str, viewer: Viewer, question: Mapping[str, Any], *, wall: str, files: int
    ) -> None:
        row = (
            made,
            viewer.id,
            wall,
            int(self._clock()),
            files,
            json.dumps(dict(question)),
            int(viewer.show_hidden),
            viewer.concealment.value,
        )
        async with self._db.write() as connection:
            await connection.execute(_INSERT, row)
        older = {"user": viewer.id, "made": made, "wall": wall, "most": MOST_KEPT}
        await self._let_go(await self._db.fetch_all(_OLDER, older))

    async def _let_go(self, rows: Sequence[Row]) -> None:
        """Let these go, but for one a task is at or was a moment ago: the page that pressed reads
        how the task went through it, and lets it go itself. Called while `_taking` is held."""
        going = [str(row["id"]) for row in rows if not await self._still_told(row["job_id"])]
        if going:
            await self._db.execute(_DROP_THESE, (json.dumps(going),))

    async def _still_told(self, job_id: str | None) -> bool:
        job = None if job_id is None else await self._queue.get(job_id)
        if job is None or job.type == LIST_FILES:
            return False
        return job.state not in TERMINAL_STATES or self._clock() - job.updated_at < TOLD_SECONDS

    async def _read(self, viewer: Viewer, question: Mapping[str, Any]) -> list[str]:
        if self._lister is None:
            raise RuntimeError("nothing lists a wall's files; start-up hands it in")
        return list(await self._lister(viewer, question))

    async def _write(self, selection_id: str, listed: Sequence[str]) -> None:
        """The files in, a few pages a write, and the selection ready with the last of them."""
        pages = [listed[at : at + PAGE_FILES] for at in range(0, len(listed), PAGE_FILES)]
        pacer = PagePacer(_FIRST_PAGES, most=_MOST_PAGES)
        written = 0
        while True:
            some = pages[written : written + pacer.size]
            last = written + len(some) == len(pages)
            rows = [(selection_id, written + at, json.dumps(page)) for at, page in enumerate(some)]
            with timed_writes() as held:
                async with self._db.write() as connection:
                    await connection.executemany(_WRITE_PAGE, rows)
                    if last:
                        await connection.execute(_LISTED, (len(listed), selection_id))
            if last:
                return
            written += len(some)
            pacer.held(held.ms)
            await asyncio.sleep(pacer.pause)

    async def list_files(self, selection_id: str) -> Kept:
        """The selection with its files listed: by this call, or by the one already at it."""
        async with self._listing:
            kept = await self._row(selection_id)
            if kept.question is None:
                return kept
            viewer = await self._access.load_viewer(
                kept.user_id, show_hidden=kept.show_hidden, concealment=kept.concealment
            )
            if viewer is None:
                raise SelectionRefused(status.HTTP_404_NOT_FOUND, GONE)
            listed = await self._read(viewer, kept.question)
            # What a stretch cut short had written is of an earlier moment.
            await self._clear_pages(selection_id)
            await self._write(selection_id, listed)
            log.info("selections.listed", files=len(listed))
            return await self._row(selection_id)

    async def _row(self, selection_id: str) -> Kept:
        row = await self._db.fetch_one(_OF_ID, (selection_id,))
        if row is None:
            raise SelectionRefused(status.HTTP_404_NOT_FOUND, GONE)
        return _kept(row)

    async def of(self, viewer: Viewer, selection_id: str) -> Kept:
        """This viewer's own selection. Another User's, one let go and one never made are the
        same refusal."""
        kept = await self._row(selection_id)
        if kept.user_id != viewer.id or kept.dropped:
            raise SelectionRefused(status.HTTP_404_NOT_FOUND, GONE)
        return kept

    async def task_of(self, kept: Kept, job_id: str | None = None) -> Job | None:
        """The task listing a selection's files, or the last that acted on them; with `job_id`,
        that one, where it was given this selection."""
        if job_id is not None:
            job = await self._queue.get(job_id)
            given = None if job is None else job.payload.get("selection")
            return job if isinstance(given, dict) and given.get("id") == kept.id else None
        return None if kept.job_id is None else await self._queue.get(kept.job_id)

    async def _held(self, kept: Kept) -> Job | None:
        """The task still at a selection, or None."""
        job = await self.task_of(kept)
        return None if job is None or job.state in TERMINAL_STATES else job

    async def title_for(self, viewer: Viewer, kept: Kept, job: Job) -> str:
        """A task's title as the one whose selection it was given reads it, with what it names:
        from the moment it is queued, before its row has counted whose Hidden its files are in."""
        payload: Mapping[str, Any] = job.payload
        if SAID not in payload and self._titles is not None:
            payload = {**payload, **self._titles(payload, kept.files)}
        lines = await lines_for(self._db, self._access, viewer, {job.id: payload})
        said = text_of(lines[job.id].title) if job.id in lines else ""
        return said or title_of(job)

    async def couldnt_list(self, kept: Kept) -> bool:
        """Whether the files were never listed and nothing is going to list them."""
        return not kept.listed and await self._held(kept) is None

    async def hand_over(
        self,
        viewer: Viewer,
        asked: SelectionAsked,
        queued: Callable[[Kept, WithTask], Awaitable[str]],
    ) -> str:
        """Give a selection to a task: `queued` puts the task in the line, writing the statement
        it is given with it. The task's id. Refused while another task is at it. One whose files
        are still being listed is taken: its task waits for the list (`list_files`)."""
        async with self._taking:
            kept = await self.of(viewer, asked.id)
            if await self.couldnt_list(kept):
                raise SelectionRefused(status.HTTP_409_CONFLICT, NOT_LISTED)
            if kept.files <= len(set(asked.except_ids)):
                raise SelectionRefused(status.HTTP_409_CONFLICT, NOTHING_IN_IT)
            held = await self._held(kept)
            if held is not None and held.type != LIST_FILES:
                raise busy_with(held, await self.title_for(viewer, kept, held))
            return await queued(kept, (_HELD_BY, (kept.id,)))

    async def take_up(self, asked: SelectionAsked, *, user_id: str, job_id: str) -> Kept:
        """A task taking up the selection it was given, its files listed first where they are not.
        One run again after another task had the selection waits its turn as a press does."""
        kept = await self._row(asked.id)
        if kept.user_id != user_id:
            raise SelectionRefused(status.HTTP_404_NOT_FOUND, GONE)
        if kept.job_id != job_id:
            async with self._taking:
                held = await self._held(await self._row(asked.id))
                if held is not None:
                    raise busy_with(held)
                await self._db.execute(_HELD_BY, (job_id, kept.id))
        return await self.list_files(kept.id)

    async def files_for(self, asked: SelectionAsked, *, user_id: str, job_id: str) -> list[str]:
        """Every file of a selection a task took up, less those unticked. Unasked about, as
        `ids_on` is."""
        kept = await self.take_up(asked, user_id=user_id, job_id=job_id)
        files: list[str] = []
        for page in range(kept.pages):
            files += await self.ids_on(asked, page) or []
        return files

    async def ids_on(self, asked: SelectionAsked, page: int) -> list[str] | None:
        """The files of one kept page less those unticked, or None past the last page. Unasked
        about: for an action whose own service asks what may be done with each."""
        row = await self._db.fetch_one(_PAGE, (asked.id, page))
        if row is None:
            return None
        unticked = set(asked.except_ids)
        return [one for one in json.loads(row["files"]) if one not in unticked]

    async def page(self, viewer: Viewer, asked: SelectionAsked, page: int) -> Actionable | None:
        """What this viewer may act on now of one kept page, and what they may not, or None past
        the last page."""
        files = await self.ids_on(asked, page)
        return None if files is None else await self._access.actionable_of(viewer, files)

    async def on_every_file(
        self, viewer: Viewer, asked: SelectionAsked, kinds: Collection[str]
    ) -> dict[str, set[str]]:
        """The things of these kinds that every file this viewer may act on now is on: what can be
        taken off all of them. A page is asked only about the kinds something is still on all of,
        so the read ends at the first page that leaves none."""
        kept = await self.of(viewer, asked.id)
        found: dict[str, set[str]] | None = None
        for page in range(kept.pages if kept.listed else 0):
            files = await self.page(viewer, asked, page)
            if files is None or not files.allowed:
                continue
            left = kinds if found is None else [kind for kind, on in found.items() if on]
            counted = await self._access.memberships_of(files.allowed, kinds=left)
            on_all = {
                kind: {
                    one
                    for one, carried in getattr(counted, kind).items()
                    if carried == len(files.allowed)
                }
                for kind in left
            }
            found = {kind: on if found is None else on & found[kind] for kind, on in on_all.items()}
            if not any(found.values()):
                break
        return found or {}

    async def drop(self, viewer: Viewer, selection_id: str) -> None:
        """Let a selection go: gone for its User now, and its files once no task is at them."""
        async with self._taking:
            await self.of(viewer, selection_id)
            await self._db.execute(_DROP, (selection_id, viewer.id))
        await self.clear()

    async def sweep(self) -> int:
        """Let go every selection older than a day; how many went."""
        async with self._taking:
            old = await self._db.fetch_all(_OLD, (int(self._clock()) - KEPT_SECONDS,))
            await self._let_go(old)
        return await self.clear()

    async def clear(self) -> int:
        """Delete the selections let go that no task is at, in short writes; how many went."""
        went = 0
        for row in await self._db.fetch_all(_DROPPED):
            job = None if row["job_id"] is None else await self._queue.get(row["job_id"])
            if job is not None and job.state not in TERMINAL_STATES:
                continue
            await self._clear_pages(str(row["id"]))
            await self._db.execute(_FORGET, (row["id"],))
            went += 1
        return went

    async def _clear_pages(self, selection_id: str) -> None:
        pacer = PagePacer(_FIRST_PAGES, most=_MOST_PAGES)
        while True:
            with timed_writes() as held:
                async with self._db.write() as connection:
                    cursor = await connection.execute(_CLEAR_PAGES, (selection_id, pacer.size))
            if cursor.rowcount < pacer.size:
                return
            pacer.held(held.ms)
            await asyncio.sleep(pacer.pause)


SELECTIONS: Part[Selections] = Part("selections")
