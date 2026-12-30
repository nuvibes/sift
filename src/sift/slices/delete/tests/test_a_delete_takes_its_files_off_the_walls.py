# SPDX-License-Identifier: AGPL-3.0-or-later
"""A delete that waits or runs as a task takes its files off every wall at once, while each of
them still opens for the delete itself, and gives them back if it ends without them."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

import pytest

from sift.kernel.access import AssetFilter, Repository, Viewer, Where
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.kernel.selections import SelectionAsked, Selections, every_file, store
from sift.slices.delete import task, whole_selection
from sift.slices.delete.service import Deleter
from sift.testing.fixtures import Actors, World

#: True of every file and answered by no stored count: the wall counted the long way.
_COUNTED = AssetFilter(where=Where("added_from", (0,)))

#: One kind of file, a wall whose total is the stored count.
_STORED = AssetFilter(where=Where("media_type", ("video",)))


async def _wall(access: Repository, viewer: Viewer, asset_filter: AssetFilter) -> list[str]:
    page = await access.visible_assets(viewer, limit=50, asset_filter=asset_filter)
    ids = [item.asset.id for item in page.items]
    assert page.total == len(ids), "the pager counts files the wall does not list"
    return ids


async def _held(
    access: Repository, job_queue: JobQueue, deleter: Deleter, admin: Viewer
) -> tuple[list[str], str]:
    """The wall as it was, and a delete task holding its middle file."""
    task.register(deleter=deleter, access=access)
    before = await _wall(access, admin, _COUNTED)
    assert len(before) == 3
    return before, await task.start(job_queue, [before[1]], mode="disk", actor=admin)


@pytest.mark.parametrize("asset_filter", [_COUNTED, _STORED, AssetFilter()])
async def test_a_waiting_delete_leaves_its_files_off_the_wall_and_its_total(
    access: Repository,
    job_queue: JobQueue,
    deleter: Deleter,
    actors: Actors,
    world: World,
    clean_handlers: None,
    asset_filter: AssetFilter,
) -> None:
    before, _ = await _held(access, job_queue, deleter, actors.admin)
    left = [before[0], before[2]]

    assert await _wall(access, actors.admin, asset_filter) == left
    assert await access.count_visible(actors.admin, asset_filter) == 2
    # The whole query picked page by page, and the file after the held one one place up.
    picked = [
        item.asset.id
        for offset in (0, 1, 2)
        for item in (
            await access.visible_assets(
                actors.admin, limit=1, offset=offset, asset_filter=asset_filter
            )
        ).items
    ]
    assert picked == left
    assert await access.position_of(actors.admin, before[2], asset_filter=asset_filter) == 1


async def test_a_held_file_still_opens_for_the_delete_that_holds_it(
    access: Repository,
    job_queue: JobQueue,
    deleter: Deleter,
    actors: Actors,
    world: World,
    clean_handlers: None,
) -> None:
    before, _ = await _held(access, job_queue, deleter, actors.admin)

    assert await access.open_asset(actors.admin, before[1]) is not None
    assert (await access.actionable_of(actors.admin, [before[1]])).allowed == (before[1],)


async def _done(queue: JobQueue, job_id: str) -> None:
    assert await queue.claim("worker") is not None
    assert await queue.complete(job_id, "worker")


async def _failed(queue: JobQueue, job_id: str) -> None:
    assert await queue.claim("worker") is not None
    await queue.fail(job_id, "worker", "the disk went away", permanent=True)


async def _canceled(queue: JobQueue, job_id: str) -> None:
    await queue.cancel(job_id)


async def _paused(queue: JobQueue, job_id: str) -> None:
    assert await queue.pause(job_id)


@pytest.mark.parametrize("end", [_done, _failed, _canceled, _paused])
async def test_a_delete_that_stops_gives_its_files_back(
    access: Repository,
    job_queue: JobQueue,
    deleter: Deleter,
    actors: Actors,
    world: World,
    clean_handlers: None,
    end: Callable[[JobQueue, str], Awaitable[None]],
) -> None:
    before, job_id = await _held(access, job_queue, deleter, actors.admin)

    await end(job_queue, job_id)

    assert await _wall(access, actors.admin, _COUNTED) == before
    assert await _wall(access, actors.admin, AssetFilter()) == before


async def test_a_running_delete_or_one_paused_for_a_benchmark_still_holds_them(
    access: Repository,
    job_queue: JobQueue,
    deleter: Deleter,
    actors: Actors,
    world: World,
    clean_handlers: None,
) -> None:
    before, job_id = await _held(access, job_queue, deleter, actors.admin)
    assert await job_queue.pause(job_id, for_benchmark=True)
    assert await _wall(access, actors.admin, AssetFilter()) == [before[0], before[2]]


async def test_a_task_holding_no_proper_id_takes_no_other_file_off(
    access: Repository,
    job_queue: JobQueue,
    deleter: Deleter,
    actors: Actors,
    world: World,
    clean_handlers: None,
) -> None:
    task.register(deleter=deleter, access=access)
    before = await _wall(access, actors.admin, _COUNTED)
    await job_queue.enqueue(task.DELETE_FILES, {"asset_ids": [None, 7, before[1]]})

    assert await _wall(access, actors.admin, _COUNTED) == [before[0], before[2]]


async def test_a_shuffled_wall_places_each_file_among_those_left(
    access: Repository,
    job_queue: JobQueue,
    deleter: Deleter,
    actors: Actors,
    world: World,
    clean_handlers: None,
) -> None:
    before, _ = await _held(access, job_queue, deleter, actors.admin)
    page = await access.visible_assets(actors.admin, sort="random", seed=7)
    shuffled = [item.asset.id for item in page.items]

    assert sorted(shuffled) == sorted([before[0], before[2]])
    for at, asset_id in enumerate(shuffled):
        assert await access.position_of(actors.admin, asset_id, sort="random", seed=7) == at


@pytest.mark.parametrize("asset_filter", [_COUNTED, _STORED, AssetFilter()])
async def test_a_delete_of_a_whole_selection_leaves_its_files_off_too_but_not_one_unticked(
    access: Repository,
    job_queue: JobQueue,
    deleter: Deleter,
    actors: Actors,
    world: World,
    temp_db: Database,
    clean_handlers: None,
    monkeypatch: pytest.MonkeyPatch,
    asset_filter: AssetFilter,
) -> None:
    """The files are on the selection's own pages, one a page here, and not in the payload."""
    monkeypatch.setattr(store, "PAGE_FILES", 1)
    task.register(deleter=deleter, access=access)
    selections = Selections(temp_db, access, job_queue)

    async def lister(viewer: Viewer, _question: Mapping[str, Any]) -> Sequence[str]:
        return await every_file(access, viewer, AssetFilter())

    selections.listed_by(lister)
    before = await _wall(access, actors.admin, _COUNTED)
    # A selection no delete was handed takes nothing off.
    await selections.make(actors.admin, {}, wall="", files=3)
    assert await _wall(access, actors.admin, asset_filter) == before

    kept = await selections.make(actors.admin, {}, wall="", files=3)
    asked = SelectionAsked(id=kept.id, except_ids=[before[1]])
    held = await whole_selection.start(
        job_queue, selections, asked, mode="disk", actor=actors.admin
    )
    assert await _wall(access, actors.admin, asset_filter) == [before[1]]
    assert await access.count_visible(actors.admin, asset_filter) == 1

    # A second delete by ids takes the one the first spares.
    await task.start(job_queue, [before[1]], mode="disk", actor=actors.admin)
    assert await _wall(access, actors.admin, asset_filter) == []

    await job_queue.cancel(held)
    assert await _wall(access, actors.admin, asset_filter) == [before[0], before[2]]
