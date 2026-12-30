# SPDX-License-Identifier: AGPL-3.0-or-later
"""What keeps a folder's files from moving once they are finished: a task under way does, and its row
says so; one that waits for a person does not."""

from __future__ import annotations

from typing import Any

import pytest

from sift.kernel.content import LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.slices.organize.moving import Mover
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
