# SPDX-License-Identifier: AGPL-3.0-or-later
"""What keeps a folder's files from moving once they are finished: a task under way does, and its row
says so; one that waits for a person does not."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from sift.kernel.content import LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.slices.organize import moving
from sift.slices.organize.moving import Mover
from sift.slices.organize.rules import Timing
from sift.slices.organize.tests.conftest import Library
from sift.slices.organize.tests.test_moving import (  # noqa: F401 (fixtures)
    _files,
    _Owed,
    _rule,
    _Task,
    mover,
    owed,
    queue,
    told,
)
from sift.testing.eventually import until

pytestmark = pytest.mark.anyio


ONE = "1 file isn't finished yet. It can move once Sift's tasks on it are done."
TWO = "2 files aren't finished yet. They can move once Sift's tasks on them are done."


async def _with_a_task(queue: JobQueue, database: Database, asset_id: str, state: str) -> None:  # noqa: F811
    job = await queue.enqueue("face_scan", {"asset_id": asset_id}, require_handler=False)
    await database.execute("UPDATE jobs SET state = ? WHERE id = ?", (state, job))


@pytest.mark.parametrize("state", ["queued", "running", "paused"])
async def test_a_rule_says_how_many_files_it_waits_for(
    mover: Mover,  # noqa: F811
    queue: JobQueue,  # noqa: F811
    owed: _Owed,  # noqa: F811
    temp_db: Database,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    state: str,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    under_way = (await add_file(managed, "one.mp4")).asset.id
    lacking = (await add_file(managed, "two.mkv", source="accepted.mkv")).asset.id
    await _with_a_task(queue, temp_db, under_way, state)
    owed.owed.add(lacking)

    async def said() -> str | None:
        found = await mover.rules.get(rule.id)
        assert found is not None
        return found.said

    assert await mover.look() == 0
    assert await said() == TWO
    ended = await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]
    assert ended is not None and ended.said == TWO

    owed.owed.clear()
    assert await mover.look() == 1
    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]
    assert _files(second_managed.path) == ["two.mkv"]
    assert await said() == ONE

    await temp_db.execute("DELETE FROM jobs WHERE type = 'face_scan'")
    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]
    assert _files(second_managed.path) == ["one.mp4", "two.mkv"]
    assert await said() is None


async def _seen(database: Database, at: int, asset_id: str | None = None) -> None:
    """When Sift first saw the files, by the mover's clock: this one, or every one."""
    await database.execute(
        "UPDATE asset_locations SET first_seen_at = ? WHERE ? IS NULL OR asset_id = ?",
        (at, asset_id, asset_id),
    )


async def _says(mover: Mover, rule_id: str) -> str | None:  # noqa: F811
    found = await mover.rules.get(rule_id)
    assert found is not None
    return found.said


async def test_a_rule_that_waits_looks_again_once_the_last_task_ends(
    mover: Mover,  # noqa: F811
    queue: JobQueue,  # noqa: F811
    temp_db: Database,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its next look came up to five minutes after the work had ended."""
    monkeypatch.setattr(moving, "HEARD_EVERY", 0.0)
    rule = await _rule(mover, library_store, managed, second_managed)
    waits = (await add_file(managed, "one.mp4")).asset.id
    await _with_a_task(queue, temp_db, waits, "queued")
    (job,) = await temp_db.fetch_all("SELECT id FROM jobs WHERE type = 'face_scan'", ())
    stop = asyncio.Event()
    looking = asyncio.create_task(mover.keep_going(stop, every=300.0))
    try:

        async def waiting() -> bool:
            return await _says(mover, rule.id) == ONE

        await until(waiting)
        await queue.cancel(str(job["id"]))

        async def queued() -> bool:
            return await queue.live_payloads(moving.MOVE_FILES) == [{"rule_id": rule.id}]

        await until(queued)
    finally:
        stop.set()
        await looking


async def test_a_press_that_leaves_files_waiting_is_heard_by_a_look_long_under_way(
    mover: Mover,  # noqa: F811
    queue: JobQueue,  # noqa: F811
    temp_db: Database,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing waited as the look ended, and it listened to nothing for five minutes."""
    monkeypatch.setattr(moving, "HEARD_EVERY", 0.0)
    rule = await _rule(mover, library_store, managed, second_managed, timing=Timing.PRESSED)
    waits = (await add_file(managed, "one.mp4")).asset.id
    await _seen(temp_db, mover.now() - 60)
    await _with_a_task(queue, temp_db, waits, "queued")
    (job,) = await temp_db.fetch_all("SELECT id FROM jobs WHERE type = 'face_scan'", ())
    looks: list[int] = []
    look = mover.look

    async def counted() -> int:
        looks.append(await look())
        return looks[-1]

    monkeypatch.setattr(mover, "look", counted)
    stop = asyncio.Event()
    looking = asyncio.create_task(mover.keep_going(stop, every=300.0))
    try:
        await until(lambda: looks)
        await asyncio.sleep(0.05)
        mover._pressed.add(rule.id)
        await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]
        assert await _says(mover, rule.id) == ONE
        await queue.cancel(str(job["id"]))

        async def queued() -> bool:
            return await queue.live_payloads(moving.MOVE_FILES) == [{"rule_id": rule.id}]

        await until(queued)
    finally:
        stop.set()
        await looking


@pytest.mark.parametrize("restarted", [False, True])
async def test_a_press_moves_the_files_it_waited_for_and_none_that_came_later(
    mover: Mover,  # noqa: F811
    queue: JobQueue,  # noqa: F811
    temp_db: Database,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    restarted: bool,
) -> None:
    """Move now, on a folder with tasks still running, moved nothing more until it was pressed
    again, and went on saying the files weren't finished."""
    rule = await _rule(mover, library_store, managed, second_managed, timing=Timing.PRESSED)
    for name, source in (("one.mp4", "accepted.mp4"), ("two.mkv", "accepted.mkv")):
        stored = await add_file(managed, name, source=source)
        await _with_a_task(queue, temp_db, stored.asset.id, "running")
    assert await mover.look() == 0
    mover._pressed.add(rule.id)
    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]
    assert await _says(mover, rule.id) == TWO
    late = (await add_file(managed, "late.webm", source="accepted.webm")).asset.id
    await _seen(temp_db, mover.now() - 60)
    await _seen(temp_db, mover.now() + 60, late)
    if restarted:
        mover._waiting.clear()

    async def ended(source: str) -> None:
        await temp_db.execute(
            "DELETE FROM jobs WHERE type = 'face_scan' AND json_extract(payload, '$.asset_id') ="
            " (SELECT asset_id FROM asset_locations WHERE filename = ?)",
            (source,),
        )

    await ended("one.mp4")
    assert await mover.look() == 1
    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]
    assert _files(second_managed.path) == ["one.mp4"]
    assert await _says(mover, rule.id) == ONE

    await ended("two.mkv")
    assert await mover.look() == 1
    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]
    assert _files(second_managed.path) == ["one.mp4", "two.mkv"]
    assert await _says(mover, rule.id) is None
    assert await mover.look() == 0
    assert _files(managed.path) == ["late.webm"], "it came after the press"


async def test_a_press_whose_file_was_removed_says_nothing_of_it(
    mover: Mover,  # noqa: F811
    queue: JobQueue,  # noqa: F811
    temp_db: Database,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed, timing=Timing.PRESSED)
    waits = (await add_file(managed, "one.mp4")).asset.id
    await _with_a_task(queue, temp_db, waits, "running")
    mover._pressed.add(rule.id)
    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]
    stayed = "The folder already holds a file by that name."
    await mover.rules.say(rule.id, f"{stayed} {ONE}", now=mover.now())
    await _seen(temp_db, mover.now() - 60)

    assert await mover.look() == 0
    assert await _says(mover, rule.id) == f"{stayed} {ONE}"
    await temp_db.execute("DELETE FROM asset_locations", ())
    assert await mover.look() == 0
    assert await _says(mover, rule.id) == stayed


async def test_a_file_whose_task_waits_for_a_person_is_moved(
    mover: Mover,  # noqa: F811
    queue: JobQueue,  # noqa: F811
    temp_db: Database,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    """The recognition models were never downloaded: the folder moved nothing and said nothing."""
    rule = await _rule(mover, library_store, managed, second_managed)
    waits = (await add_file(managed, "one.mp4")).asset.id
    await _with_a_task(queue, temp_db, waits, "blocked")

    assert await mover.look() == 1
    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    assert _files(second_managed.path) == ["one.mp4"]
