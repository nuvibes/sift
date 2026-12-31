# SPDX-License-Identifier: AGPL-3.0-or-later
"""A selection of everything a wall matches: listed once, read a page at a time, and acted on by a
task that takes up where a stop left it."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Mapping, Sequence
from types import SimpleNamespace
from typing import Any, cast

import pytest
from pydantic import ValidationError

from sift.kernel.access import AssetFilter, Repository, Role, Viewer, Where
from sift.kernel.access.job_lines import Kept as ThingKept
from sift.kernel.access.job_lines import Run, lines_for, plain
from sift.kernel.access.job_lines import kept as kept_lines
from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import (
    STOP_TO_CANCEL,
    STOP_TO_HAND_BACK,
    STOP_TO_PAUSE,
    Ended,
    Ending,
    JobCanceled,
    JobContext,
    JobFailedPermanently,
    JobPaused,
    JobQueue,
    registered_handlers,
)
from sift.kernel.selections import (
    ACTIONS,
    Action,
    Actions,
    FilesAsked,
    Press,
    SelectionAsked,
    SelectionRefused,
    Selections,
    Words,
    actions_of,
    every_file,
    register_handlers,
    schema,
    store,
)
from sift.kernel.selections.acting import (
    ACT_ON_SELECTION,
    NOT_THEIRS_NOW,
    words_of_one_thing,
)
from sift.kernel.selections.store import GONE, LIST_FILES, NOT_LISTED, NOTHING_IN_IT
from sift.kernel.selections.tasks import SELECTIONS_PRUNE
from sift.testing.fixtures import Actors, World, create_user, plain_files
from sift.testing.library import hidden_row

pytestmark = [pytest.mark.integration]

_SHARE = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, 'folder', ?, ?, 'share', 0)"
)
_UNSHARE = "DELETE FROM acl_grants WHERE subject_user_id = ?"


class Clock:
    now = 1_700_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def selections(
    temp_db: Database, access: Repository, job_queue: JobQueue, clock: Clock
) -> Selections:
    made = Selections(temp_db, access, job_queue, clock=clock)

    async def lister(viewer: Viewer, question: Mapping[str, Any]) -> Sequence[str]:
        return await every_file(access, viewer, AssetFilter(), hidden_only=question["hidden"])

    made.listed_by(lister)
    return made


class Marks:
    """An action that only remembers which files it was handed, and each page's own number."""

    def __init__(self) -> None:
        self.files: list[str] = []
        self.pages: list[int] = []
        self.before: Callable[[], None] | None = None
        self.unchanged = 0
        self.settled: list[list[str]] = []
        self.fails_at: int | None = None

    async def settle(self, files: Sequence[str]) -> None:
        self.settled.append(list(files))

    async def carry_out(self, press: Press) -> Sequence[str]:
        if self.before is not None:
            self.before()
        if self.fails_at == len(self.pages):
            raise OSError("the power went")
        press.carried["pages"] = press.carried.get("pages", 0) + 1
        self.pages.append(press.carried["pages"])
        self.files += press.files
        return press.files[self.unchanged :]


@pytest.fixture
def marks() -> Marks:
    return Marks()


@pytest.fixture
def actions(
    temp_db: Database,
    access: Repository,
    job_queue: JobQueue,
    selections: Selections,
    marks: Marks,
) -> Actions:
    made = Actions(temp_db, access, job_queue, selections)
    for name, admins_only in (("mark", False), ("admins", True)):
        made.register(
            Action(
                name=name,
                admins_only=admins_only,
                title=lambda _asked: Words("Mark {n} file", "Mark {n} files"),
                done=lambda _asked: Words("Marked {n} file.", "Marked {n} files."),
                carry_out=marks.carry_out,
                settle=marks.settle,
            )
        )
    register_handlers(selections=selections, actions=made)
    return made


@pytest.fixture
def small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two files a kept page, so a handful of files is several."""
    monkeypatch.setattr(store, "PAGE_FILES", 2)


EVERYTHING = {"hidden": False}


async def _library(database: Database, world: World, count: int) -> None:
    await plain_files(database, world.top, count)


async def _claimed(queue: JobQueue) -> JobContext:
    job = await queue.claim("worker")
    assert job is not None
    return JobContext(job=job, worker_id="worker", queue=queue)


async def _pages_of(selections: Selections, asked: SelectionAsked) -> list[list[str]]:
    found: list[list[str]] = []
    while (page := await selections.ids_on(asked, len(found))) is not None:
        found.append(page)
    return found


async def test_a_selection_is_the_wall_as_it_stood_when_it_was_made(
    temp_db: Database,
    access: Repository,
    world: World,
    actors: Actors,
    selections: Selections,
    small_pages: None,
) -> None:
    await _library(temp_db, world, 5)
    wall = await access.visible_assets(actors.admin, limit=200)

    kept = await selections.make(actors.admin, EVERYTHING, wall="browse", files=wall.total)
    await _library(temp_db, world, 3)

    assert kept.listed and kept.files == wall.total
    pages = await _pages_of(selections, SelectionAsked(id=kept.id))
    listed = [one for page in pages for one in page]
    assert sorted(listed) == sorted(view.asset.id for view in wall.items)
    assert listed == sorted(listed, reverse=True)
    assert len(pages) == kept.pages > 2


async def test_what_every_file_is_on_is_read_as_far_as_something_still_is(
    temp_db: Database,
    access: Repository,
    world: World,
    actors: Actors,
    selections: Selections,
    small_pages: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _library(temp_db, world, 5)
    total = (await access.visible_assets(actors.admin, limit=1)).total
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=total)
    pages = await _pages_of(selections, SelectionAsked(id=kept.id))
    listed = [one for page in pages for one in page]
    tag, near = world.tag, new_id()
    await temp_db.execute("INSERT INTO tags (id, name, created_at) VALUES (?, 'near', 0)", (near,))
    put = "INSERT OR IGNORE INTO asset_tags (asset_id, tag_id) VALUES (?, ?)"
    for file in listed:
        await temp_db.execute(put, (file, tag))
    for file in listed[:-1]:
        await temp_db.execute(put, (file, near))
    asked: list[list[str]] = []
    counted = access.memberships_of

    async def counting(files: Sequence[str], *, kinds: Sequence[str]) -> Any:
        asked.append(sorted(kinds))
        return await counted(files, kinds=kinds)

    monkeypatch.setattr(access, "memberships_of", counting)
    kinds = ("collections", "tags")

    whole = await selections.on_every_file(actors.admin, SelectionAsked(id=kept.id), kinds)
    assert (whole["tags"], whole.get("collections", set())) == ({tag}, set())
    # A kind nothing is on all of is asked about no further.
    assert asked[0] == ["collections", "tags"]
    assert asked[-1] == ["tags"]
    assert len(asked) == kept.pages

    # A file unticked is not in it, so what the rest are on is on all of it.
    less = SelectionAsked(id=kept.id, except_ids=[listed[-1]])
    assert (await selections.on_every_file(actors.admin, less, kinds))["tags"] == {tag, near}

    await temp_db.execute("DELETE FROM asset_tags WHERE asset_id = ?", (listed[0],))
    asked.clear()
    none = await selections.on_every_file(actors.admin, SelectionAsked(id=kept.id), kinds)
    assert not any(none.values())
    assert len(asked) == 1
    with pytest.raises(SelectionRefused, match=GONE):
        await selections.on_every_file(actors.guest, SelectionAsked(id=kept.id), kinds)


async def test_a_guests_selection_holds_only_what_the_guest_may_see(
    temp_db: Database, access: Repository, world: World, actors: Actors, selections: Selections
) -> None:
    await plain_files(temp_db, world.other, 3)
    await plain_files(temp_db, world.leaf, 4)
    await temp_db.execute(_SHARE, (new_id(), world.leaf, actors.guest.id))
    shown = await access.visible_assets(actors.guest, limit=200)
    everything = await access.visible_assets(actors.admin, limit=200)

    kept = await selections.make(actors.guest, EVERYTHING, wall="browse", files=shown.total)

    (listed,) = await _pages_of(selections, SelectionAsked(id=kept.id))
    assert set(listed) == {view.asset.id for view in shown.items}
    assert 4 <= len(listed) < everything.total


async def test_a_wall_a_guest_is_shown_nothing_on_selects_nothing(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    narrowed = AssetFilter(where=Where("tags", (world.tag,)))
    assert await every_file(access, actors.guest, narrowed) == []
    assert await every_file(access, actors.guest, AssetFilter()) == []
    nobodys = AssetFilter(where=Where("tags", (new_id(),)))
    assert await every_file(access, actors.admin, nobodys) == []


async def test_a_file_out_of_reach_since_the_press_is_left_out_of_the_page(
    temp_db: Database, world: World, actors: Actors, selections: Selections
) -> None:
    await plain_files(temp_db, world.leaf, 3)
    await temp_db.execute(_SHARE, (new_id(), world.leaf, actors.guest.id))
    kept = await selections.make(actors.guest, EVERYTHING, wall="", files=3)
    asked = SelectionAsked(id=kept.id)
    first = await selections.page(actors.guest, asked, 0)
    await temp_db.execute(_UNSHARE, (actors.guest.id,))

    after = await selections.page(actors.guest, asked, 0)

    assert first is not None and len(first.allowed) == kept.files
    assert after is not None and after.allowed == () and after.skipped == kept.files
    assert await selections.page(actors.guest, asked, 1) is None


async def test_what_was_unticked_is_in_no_page(
    temp_db: Database, world: World, actors: Actors, selections: Selections
) -> None:
    await _library(temp_db, world, 4)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=4)
    (listed,) = await _pages_of(selections, SelectionAsked(id=kept.id))

    page = await selections.page(actors.admin, SelectionAsked(id=kept.id, except_ids=listed[:2]), 0)

    assert page is not None and list(page.allowed) == listed[2:]


async def test_a_large_selection_is_listed_by_a_task(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _library(temp_db, world, 6)
    monkeypatch.setattr(store, "MOST_WHILE_WAITING", 5)
    monkeypatch.setattr(store, "PAGE_FILES", 1)
    monkeypatch.setattr(store, "_FIRST_PAGES", 2)

    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=6)
    assert not kept.listed and kept.files == 6
    assert not await selections.couldnt_list(kept)
    context = await _claimed(job_queue)
    await registered_handlers()[LIST_FILES](context)

    after = await selections.of(actors.admin, kept.id)
    assert after.listed and after.question is None
    assert sum(map(len, await _pages_of(selections, SelectionAsked(id=kept.id)))) == after.files
    # Listed once: the list is not read again for whoever asks second.
    assert await selections.list_files(kept.id) == after


async def test_a_selection_whose_list_failed_says_so(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _library(temp_db, world, 2)
    monkeypatch.setattr(store, "MOST_WHILE_WAITING", 1)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=2)
    await temp_db.execute("UPDATE users SET disabled = 1 WHERE id = ?", (actors.admin.id,))
    context = await _claimed(job_queue)
    with pytest.raises(
        JobFailedPermanently, match=r"Your selection expired. Select the files again."
    ):
        await registered_handlers()[LIST_FILES](context)
    await job_queue.fail(context.job.id, "worker", GONE, permanent=True)

    assert await selections.couldnt_list(await selections.of(actors.admin, kept.id))
    with pytest.raises(SelectionRefused) as refused:
        await actions.start(actors.admin, SelectionAsked(id=kept.id), "mark", {})
    assert refused.value.detail == NOT_LISTED


async def test_nothing_lists_a_selection_until_start_up_says_what_does(
    temp_db: Database, access: Repository, job_queue: JobQueue, actors: Actors
) -> None:
    with pytest.raises(RuntimeError, match="nothing lists"):
        await Selections(temp_db, access, job_queue).make(
            actors.admin, EVERYTHING, wall="", files=1
        )


async def test_an_action_reaches_every_file_and_says_how_many(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    marks: Marks,
    job_queue: JobQueue,
    small_pages: None,
) -> None:
    await _library(temp_db, world, 5)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=5)
    listed = [
        one for page in await _pages_of(selections, SelectionAsked(id=kept.id)) for one in page
    ]
    job_id = await actions.start(
        actors.admin, SelectionAsked(id=kept.id, except_ids=listed[:1]), "mark", {}
    )
    marks.unchanged = 1

    context = await _claimed(job_queue)
    await actions.run(context)

    job = await job_queue.get(job_id)
    assert marks.files == listed[1:]
    pages = len(marks.pages)
    assert job is not None and job.units == len(listed) - 1
    assert job.payload["title"] == f"Mark {len(listed) - 1:,} files"
    assert job.note == (
        f"Marked {len(listed) - 1 - pages} files. {pages} files were already up to date."
    )


async def test_an_action_waits_for_a_selection_still_being_listed(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    marks: Marks,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pressed before the list is written, it runs on every file and never on a part."""
    await _library(temp_db, world, 4)
    monkeypatch.setattr(store, "MOST_WHILE_WAITING", 1)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=4)
    job_id = await actions.start(actors.admin, SelectionAsked(id=kept.id), "mark", {})
    listing = await _claimed(job_queue)
    context = await _claimed(job_queue)
    assert context.job.id == job_id

    await actions.run(context)
    await registered_handlers()[LIST_FILES](listing)

    after = await selections.of(actors.admin, kept.id)
    assert len(marks.files) == len(set(marks.files)) == after.files


async def test_a_second_action_is_refused_with_the_name_of_the_first(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    job_queue: JobQueue,
) -> None:
    await _library(temp_db, world, 2)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=2)
    asked = SelectionAsked(id=kept.id)
    first = await actions.start(actors.admin, asked, "mark", {})

    with pytest.raises(SelectionRefused) as refused:
        await actions.start(actors.admin, asked, "mark", {})
    assert refused.value.status_code == 409
    # Named before its task has begun, when its row still keeps no line.
    assert f'"Mark {kept.files} files"' in refused.value.detail

    # Once its row names something, the refusal does too, as the message over it says it.
    context = await _claimed(job_queue)
    await temp_db.execute("UPDATE tags SET name = 'dunes' WHERE id = ?", (world.tag,))
    said: list[Run] = ["Add ", ThingKept("tag", world.tag, "a Tag"), " to 2 files"]
    await context.keep({"title": plain(said), **kept_lines(title=said)})
    with pytest.raises(SelectionRefused) as named:
        await actions.start(actors.admin, asked, "mark", {})
    assert '"Add the Tag dunes to 2 files"' in named.value.detail

    await actions.run(context)
    await job_queue.complete(first, "worker")
    assert await actions.start(actors.admin, asked, "mark", {}) != first


async def test_one_let_go_while_a_press_is_on_its_way_keeps_its_files_for_the_task(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    marks: Marks,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _library(temp_db, world, 2)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=2)
    letting_go: list[asyncio.Task[None]] = []
    enqueue = job_queue.enqueue

    async def slowly(*asked: Any, **more: Any) -> str:
        letting_go.append(asyncio.create_task(selections.drop(actors.admin, kept.id)))
        await asyncio.sleep(0.05)
        return await enqueue(*asked, **more)

    monkeypatch.setattr(job_queue, "enqueue", slowly)
    await actions.start(actors.admin, SelectionAsked(id=kept.id), "mark", {})
    await asyncio.gather(*letting_go)

    await actions.run(await _claimed(job_queue))
    assert len(marks.files) == kept.files > 0


async def test_a_task_run_again_waits_its_turn_too(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    marks: Marks,
    job_queue: JobQueue,
) -> None:
    await _library(temp_db, world, 2)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=2)
    asked = SelectionAsked(id=kept.id)
    await actions.start(actors.admin, asked, "mark", {})
    first = await _claimed(job_queue)
    await job_queue.complete(first.job.id, "worker")
    second = await actions.start(actors.admin, asked, "mark", {})

    with pytest.raises(JobFailedPermanently, match="still working on that selection"):
        await actions.run(first)
    await job_queue.cancel(second)
    marks.files.clear()
    await actions.run(first)

    assert marks.files


async def test_nobody_acts_on_somebody_elses_selection(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
) -> None:
    await _library(temp_db, world, 2)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=2)
    asked = SelectionAsked(id=kept.id)

    said = set()
    for attempt in (
        selections.of(actors.guest, kept.id),
        selections.of(actors.guest, "01HX0000000000000000000099"),
        selections.drop(actors.guest, kept.id),
        actions.start(actors.guest, asked, "mark", {}),
        selections.take_up(asked, user_id=actors.guest.id, job_id="x"),
    ):
        with pytest.raises(SelectionRefused) as refused:
            await attempt
        said.add((refused.value.status_code, refused.value.detail))
    assert said == {(404, GONE)}


async def test_a_selection_with_every_file_unticked_is_not_acted_on(
    temp_db: Database, world: World, actors: Actors, selections: Selections, actions: Actions
) -> None:
    await _library(temp_db, world, 2)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=2)
    (listed,) = await _pages_of(selections, SelectionAsked(id=kept.id))
    with pytest.raises(SelectionRefused) as refused:
        await actions.start(actors.admin, SelectionAsked(id=kept.id, except_ids=listed), "mark", {})
    assert refused.value.detail == NOTHING_IN_IT


@pytest.mark.parametrize("stop", [STOP_TO_HAND_BACK, STOP_TO_PAUSE])
async def test_a_stop_between_two_pages_goes_on_at_the_next_one(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    marks: Marks,
    job_queue: JobQueue,
    small_pages: None,
    stop: str,
) -> None:
    await _library(temp_db, world, 5)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=5)
    await actions.start(actors.admin, SelectionAsked(id=kept.id), "mark", {})
    context = await _claimed(job_queue)
    marks.before = lambda: context.told_to_stop(stop)

    with pytest.raises(JobCanceled if stop == STOP_TO_HAND_BACK else JobPaused):
        await actions.run(context)
    first = list(marks.files)
    assert len(first) == 2

    marks.before = None
    job = await job_queue.get(context.job.id)
    assert job is not None and job.payload["so_far"]["page"] == 1
    again = JobContext(job=job, worker_id="worker", queue=job_queue)
    await actions.run(again)

    assert marks.files[:2] == first and len(marks.files) == len(set(marks.files)) == kept.files
    # What a page kept for the next one came through the stop.
    assert marks.pages == list(range(1, len(marks.pages) + 1))
    done = await job_queue.get(context.job.id)
    assert done is not None and done.note == f"Marked {kept.files} files."


async def test_what_follows_from_the_files_follows_once_for_all_of_them(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    marks: Marks,
    job_queue: JobQueue,
    small_pages: None,
) -> None:
    """Not once a page, and never lost to a failure between two of them."""
    await _library(temp_db, world, 5)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=5)
    await actions.start(actors.admin, SelectionAsked(id=kept.id), "mark", {})
    context = await _claimed(job_queue)
    marks.fails_at = 2
    with pytest.raises(OSError, match="the power went"):
        await actions.run(context)
    assert marks.settled == [marks.files]

    marks.fails_at = None
    job = await job_queue.get(context.job.id)
    assert job is not None and job.payload["so_far"]["page"] == 2
    await actions.run(JobContext(job=job, worker_id="worker", queue=job_queue))

    # The last page written down had not said its files were settled, so they are again.
    assert len(marks.settled) == 2 and marks.settled[1] == marks.files
    assert len(marks.files) == kept.files


async def test_a_cancel_finishes_the_page_in_hand_and_says_how_far_it_got(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    marks: Marks,
    job_queue: JobQueue,
    small_pages: None,
) -> None:
    await _library(temp_db, world, 5)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=5)
    await actions.start(actors.admin, SelectionAsked(id=kept.id), "mark", {})
    context = await _claimed(job_queue)
    running = asyncio.create_task(actions.run(context))

    def called_off() -> None:
        context.told_to_stop(STOP_TO_CANCEL)
        running.cancel()

    marks.before = called_off
    await job_queue.cancel(context.job.id)

    with pytest.raises(asyncio.CancelledError):
        await running

    job = await job_queue.get(context.job.id)
    assert len(marks.files) == 2
    assert job is not None
    assert job.note == f"Marked 2 files. Stopped with {kept.files - 2} files remaining."
    assert job.payload["so_far"]["page"] == 1


async def test_files_out_of_reach_are_counted_and_an_action_on_none_says_so(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    job_queue: JobQueue,
) -> None:
    await plain_files(temp_db, world.leaf, 3)
    await temp_db.execute(_SHARE, (new_id(), world.leaf, actors.guest.id))
    kept = await selections.make(actors.guest, EVERYTHING, wall="", files=3)
    job_id = await actions.start(actors.guest, SelectionAsked(id=kept.id), "mark", {})
    await temp_db.execute(_UNSHARE, (actors.guest.id,))

    await actions.run(await _claimed(job_queue))

    job = await job_queue.get(job_id)
    assert job is not None and job.note == (
        f"No files changed. Sift couldn't open {kept.files} files, so it didn't change them."
    )


async def test_an_action_that_left_a_file_behind_ends_as_done_in_part(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    job_queue: JobQueue,
) -> None:
    await _library(temp_db, world, 3)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=3)
    [listed] = await _pages_of(selections, SelectionAsked(id=kept.id))
    await actions.start(actors.admin, SelectionAsked(id=kept.id), "mark", {})
    await temp_db.execute("DELETE FROM assets WHERE id = ?", (listed[0],))

    assert await actions.run(await _claimed(job_queue)) == Ended(Ending.PARTLY)


@pytest.mark.parametrize(("unchanged", "ending"), [(200, Ending.NOTHING_TO_DO), (1, None)])
async def test_an_action_that_changed_no_file_ends_as_nothing_to_do(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    marks: Marks,
    job_queue: JobQueue,
    unchanged: int,
    ending: Ending | None,
) -> None:
    """One file changed among many that needed none is a whole one: it is done."""
    await _library(temp_db, world, 3)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=3)
    await actions.start(actors.admin, SelectionAsked(id=kept.id), "mark", {})
    marks.unchanged = unchanged

    assert await actions.run(await _claimed(job_queue)) == Ended(ending)


async def test_an_action_for_admins_stops_for_one_who_is_an_admin_no_longer(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    marks: Marks,
    job_queue: JobQueue,
) -> None:
    await _library(temp_db, world, 2)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=2)
    await actions.start(actors.admin, SelectionAsked(id=kept.id), "admins", {})
    await temp_db.execute("UPDATE users SET role = 'guest' WHERE id = ?", (actors.admin.id,))

    with pytest.raises(JobFailedPermanently, match=NOT_THEIRS_NOW):
        await actions.run(await _claimed(job_queue))
    assert marks.files == []


@pytest.mark.parametrize("one_is_gone", [True, False])
async def test_a_row_counts_no_file_a_readers_hidden_holds(
    temp_db: Database,
    access: Repository,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    marks: Marks,
    job_queue: JobQueue,
    small_pages: None,
    one_is_gone: bool,
) -> None:
    """A file in another admin's Hidden is one this admin acts on: their row says all of them, and
    a reader whose Hidden holds one is told of the rest."""
    other = await create_user(temp_db, Role.ADMIN)
    await plain_files(temp_db, world.leaf, 3)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=3)
    listed = [
        one for page in await _pages_of(selections, SelectionAsked(id=kept.id)) for one in page
    ]
    async with temp_db.write() as connection:
        await connection.execute(*hidden_row("asset", listed[0], other.id))
    await temp_db.execute(_SHARE, (new_id(), world.leaf, actors.guest.id))
    job_id = await actions.start(actors.admin, SelectionAsked(id=kept.id), "mark", {})
    marks.unchanged = 1
    if one_is_gone:
        await temp_db.execute("DELETE FROM assets WHERE id = ?", (listed[-1],))
    context = await _claimed(job_queue)

    await actions.run(context)

    job = await job_queue.get(job_id)
    assert job is not None
    told = {}
    for reader in (actors.admin, other):
        lines = (await lines_for(temp_db, access, reader, {job_id: job.payload}))[job_id]
        told[reader.id] = text_of(lines.title)
    assert told == {
        actors.admin.id: f"Mark {kept.files} files",
        other.id: f"Mark {kept.files - 1} files",
    }
    assert job.note is not None and "already up to date" not in job.note
    assert ("Sift couldn't open some files, so it didn't change them." in job.note) is one_is_gone


def test_files_are_named_by_id_or_by_a_selection_and_not_both() -> None:
    assert FilesAsked(asset_ids=["one"]).selection is None
    assert FilesAsked(selection=SelectionAsked(id="one")).asset_ids == []
    for neither_nor_both in ({}, {"asset_ids": ["one"], "selection": {"id": "one"}}):
        with pytest.raises(ValidationError, match="and not both"):
            FilesAsked.model_validate(neither_nor_both)


async def test_a_library_that_has_the_tables_keeps_them(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await schema._initialize(connection, schema.VERSION)


async def test_an_action_is_declared_once(actions: Actions, marks: Marks) -> None:
    again = Action("mark", False, lambda _: Words("", ""), lambda _: Words("", ""), marks.carry_out)
    with pytest.raises(ValueError, match="already registered"):
        actions.register(again)


async def test_a_new_selection_on_a_wall_takes_the_old_ones_place(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _library(temp_db, world, 2)
    monkeypatch.setattr(store, "MOST_KEPT", 2)
    made = []
    for wall in ("one", "two", "one", "three"):
        clock.now += 1
        made.append(await selections.make(actors.admin, EVERYTHING, wall=wall, files=2))

    rows = await temp_db.fetch_all("SELECT id FROM selections ORDER BY created_at")
    assert [str(row["id"]) for row in rows] == [made[2].id, made[3].id]
    pages = await temp_db.fetch_all("SELECT DISTINCT selection_id FROM selection_pages")
    assert len(pages) == 2


@pytest.mark.parametrize("walls", [("one", "one"), ("one", "two", "three")])
async def test_a_newer_selection_leaves_the_one_a_task_is_at_until_its_ending_is_told(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    job_queue: JobQueue,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
    walls: tuple[str, ...],
) -> None:
    """Whether the newer one is of the same wall or one too many."""
    await _library(temp_db, world, 2)
    monkeypatch.setattr(store, "MOST_KEPT", 2)
    clock.now = time.time()
    first = await selections.make(actors.admin, EVERYTHING, wall=walls[0], files=2)
    job_id = await actions.start(actors.admin, SelectionAsked(id=first.id), "mark", {})
    for wall in walls[1:]:
        await selections.make(actors.admin, EVERYTHING, wall=wall, files=2)
    # Not by a day's clearing either, where the task runs that long.
    clock.now += store.KEPT_SECONDS + 1
    await selections.sweep()
    assert (await selections.of(actors.admin, first.id)).job_id == job_id

    clock.now = time.time()
    await actions.run(await _claimed(job_queue))
    await job_queue.complete(job_id, "worker")
    await selections.make(actors.admin, EVERYTHING, wall="one", files=2)
    told = await selections.task_of(await selections.of(actors.admin, first.id))
    assert told is not None and told.note is not None and told.note.startswith("Marked")

    clock.now += store.TOLD_SECONDS + 1
    await selections.make(actors.admin, EVERYTHING, wall="one", files=2)
    with pytest.raises(SelectionRefused, match=GONE):
        await selections.of(actors.admin, first.id)


async def test_a_task_is_asked_after_by_its_id_once_another_has_the_selection(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    job_queue: JobQueue,
) -> None:
    await _library(temp_db, world, 2)
    kept = await selections.make(actors.admin, EVERYTHING, wall="one", files=2)
    other = await selections.make(actors.admin, EVERYTHING, wall="two", files=2)
    asked = SelectionAsked(id=kept.id)
    first = await actions.start(actors.admin, asked, "mark", {})
    await actions.run(await _claimed(job_queue))
    await job_queue.complete(first, "worker")
    second = await actions.start(actors.admin, asked, "mark", {})

    kept = await selections.of(actors.admin, kept.id)
    found = [await selections.task_of(kept, one) for one in (None, first)]
    assert [one and one.id for one in found] == [second, first]
    # And never a task that was given another selection.
    assert await selections.task_of(other, first) is None


async def test_a_selection_cleared_while_a_task_is_at_it_is_kept_for_the_task(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    marks: Marks,
    job_queue: JobQueue,
) -> None:
    await _library(temp_db, world, 3)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=3)
    job_id = await actions.start(actors.admin, SelectionAsked(id=kept.id), "mark", {})
    await selections.drop(actors.admin, kept.id)
    with pytest.raises(SelectionRefused):
        await selections.of(actors.admin, kept.id)

    await actions.run(await _claimed(job_queue))
    await job_queue.complete(job_id, "worker")

    assert len(marks.files) == kept.files
    assert await selections.clear() == 1
    assert await temp_db.fetch_all("SELECT id FROM selections") == []


async def test_a_day_later_a_selection_is_let_go(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    job_queue: JobQueue,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _library(temp_db, world, 5)
    monkeypatch.setattr(store, "PAGE_FILES", 1)
    monkeypatch.setattr(store, "_FIRST_PAGES", 2)
    old = await selections.make(actors.admin, EVERYTHING, wall="one", files=5)
    clock.now += store.KEPT_SECONDS + 1
    new = await selections.make(actors.admin, EVERYTHING, wall="two", files=5)
    job_id = await job_queue.enqueue(SELECTIONS_PRUNE, {})
    context = await _claimed(job_queue)

    await registered_handlers()[SELECTIONS_PRUNE](context)

    job = await job_queue.get(job_id)
    assert job is not None and job.note == "Deleted 1 selection"
    rows = await temp_db.fetch_all("SELECT id FROM selections")
    assert [str(row["id"]) for row in rows] == [new.id] and old.id != new.id


async def test_an_action_with_an_undo_and_nothing_to_settle_keeps_its_way_back(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    marks: Marks,
    job_queue: JobQueue,
) -> None:
    actions.register(
        Action(
            name="file",
            admins_only=False,
            title=lambda asked: words_of_one_thing("dunes", asked, done=False),
            done=lambda asked: words_of_one_thing("dunes", asked, done=True),
            carry_out=marks.carry_out,
            undo=lambda carried: ("receipt", str(carried["pages"])),
        )
    )
    await _library(temp_db, world, 5)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=5)
    job_id = await actions.start(actors.admin, SelectionAsked(id=kept.id), "file", {"add": True})
    await actions.run(await _claimed(job_queue))

    job = await job_queue.get(job_id)
    assert job is not None and marks.settled == []
    assert job.payload["title"] == f"Add to dunes: {kept.files} files"
    assert job.note == f"Added to dunes: {kept.files} files."
    assert job.payload[store.UNDO] == {"kind": "receipt", "id": "1"}


@pytest.mark.parametrize(
    ("add", "done", "said"),
    [
        (True, False, "Add to dunes: 1 file"),
        (True, True, "Added to dunes: 1 file."),
        (False, False, "Remove from dunes: 1 file"),
        (False, True, "Removed from dunes: 1 file."),
    ],
)
def test_filing_on_one_thing_is_said_with_its_name(add: bool, done: bool, said: str) -> None:
    words = words_of_one_thing("dunes", {"add": add}, done=done)
    assert plain(words.counting(1, {})) == said


async def test_a_task_of_an_action_this_version_does_not_have_has_no_title_yet(
    actions: Actions,
) -> None:
    assert actions._title_before({"action": "from a later version"}, 3) == {}


async def test_an_action_of_a_service_that_checks_for_itself_is_handed_every_file(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    actions: Actions,
    job_queue: JobQueue,
    small_pages: None,
) -> None:
    await _library(temp_db, world, 5)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=5)
    listed = [
        one for page in await _pages_of(selections, SelectionAsked(id=kept.id)) for one in page
    ]
    asked = SelectionAsked(id=kept.id, except_ids=listed[:1])
    job = await job_queue.enqueue(ACT_ON_SELECTION, {})
    assert await selections.files_for(asked, user_id=actors.admin.id, job_id=job) == listed[1:]


async def test_a_page_with_no_file_left_in_reach_decides_nothing_about_the_rest(
    temp_db: Database,
    world: World,
    actors: Actors,
    selections: Selections,
    small_pages: None,
) -> None:
    await _library(temp_db, world, 5)
    kept = await selections.make(actors.admin, EVERYTHING, wall="", files=5)
    [first, *rest] = await _pages_of(selections, SelectionAsked(id=kept.id))
    put = "INSERT OR IGNORE INTO asset_tags (asset_id, tag_id) VALUES (?, ?)"
    for file in (one for page in rest for one in page):
        await temp_db.execute(put, (file, world.tag))
    asked = SelectionAsked(id=kept.id, except_ids=first)
    on = await selections.on_every_file(actors.admin, asked, ("tags",))
    assert on["tags"] == {world.tag}


def test_a_route_is_handed_the_actions_of_its_application() -> None:
    made: Any = object()
    app = SimpleNamespace(state=SimpleNamespace(**{ACTIONS.name: made}))
    assert actions_of(cast(Any, SimpleNamespace(app=app))) is made
