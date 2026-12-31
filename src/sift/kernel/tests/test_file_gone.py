# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tasks waiting on a file that left the library: which go with it, and what is left of the run
or the press they were part of."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from sift.kernel import changes
from sift.kernel.changes import About, ChangeBus
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ingress import ALLOWED_MEDIA
from sift.kernel.jobs import Job, JobContext, JobQueue, JobState, file_gone, register_handler
from sift.kernel.jobs.file_gone import (
    MOVED_MEANWHILE,
    ForgetWaitingTasks,
    being_moved,
    found_at,
    held_if_moved,
)
from sift.kernel.jobs.queue_rows import JobHeld
from sift.kernel.tests.jobs_helpers import _state, noop_handler
from sift.testing.fixtures import LibraryRoot

pytestmark = [pytest.mark.usefixtures("clean_handlers"), pytest.mark.integration]


@pytest.fixture
def bus() -> Iterator[ChangeBus]:
    """A bus this process announces to, removed afterwards: the handle is one per process."""
    made = ChangeBus()
    changes.listens(made)
    yield made
    changes.listens(None)


async def _left(database: Database) -> set[str]:
    return {str(row["id"]) for row in await database.fetch_all("SELECT id FROM jobs")}


async def test_a_file_whose_last_copy_goes_takes_its_waiting_tasks_with_it(
    job_queue: JobQueue,
    content_store: ContentStore,
    library_root: LibraryRoot,
    temp_db: Database,
) -> None:
    """Each would otherwise start, find no file and be listed as a failure."""
    noop_handler("probe")
    waiting, places = {}, {}
    for name in ("going", "staying"):
        asset, _new = await content_store.upsert_asset(
            digest=name, media=ALLOWED_MEDIA[0], size_bytes=1
        )
        places[name] = await content_store.add_location(
            asset_id=asset.id,
            root_id=library_root.id,
            rel_path=f"{name}.mp4",
            size_bytes=1,
            mtime=1,
        )
        waiting[name] = await job_queue.enqueue("probe", {"asset_id": asset.id})

    assert await content_store.forget_locations([places["going"].id]) == [places["going"].asset_id]

    assert await _left(temp_db) == {waiting["staying"]}


async def test_a_running_task_and_a_settled_one_are_kept_when_their_file_goes(
    job_queue: JobQueue, temp_db: Database
) -> None:
    """A running one ends by itself, and a settled one is the record of what was done."""
    noop_handler("probe")
    ids = {}
    for state in ("queued", "blocked", "paused", "running", "done", "failed", "canceled"):
        ids[state] = await job_queue.enqueue("probe", {"asset_id": "one", "n": state})
        await _state(job_queue, ids[state], state)

    assert await ForgetWaitingTasks(temp_db).forget(["one"]) == 3

    assert await _left(temp_db) == {ids[one] for one in ("running", "done", "failed", "canceled")}


async def test_a_task_that_outlives_its_file_and_one_with_steps_of_its_own_are_kept(
    job_queue: JobQueue, temp_db: Database
) -> None:
    async def handler(context: JobContext) -> None:
        return None

    noop_handler("probe")
    register_handler("portrait", handler, name="Test job", outlives_its_file=True)
    outliving = await job_queue.enqueue("portrait", {"asset_id": "one"})
    parent = await job_queue.enqueue("probe", {"asset_id": "one"})
    step = await job_queue.enqueue("probe", {"asset_id": "two"}, parent_id=parent)

    assert await ForgetWaitingTasks(temp_db).forget(["one"]) == 0

    assert await _left(temp_db) == {outliving, parent, step}


@pytest.mark.parametrize("together", [500, 1], ids=["one-write", "a-write-each"])
async def test_a_run_no_longer_waits_for_what_its_gone_files_weighed(
    job_queue: JobQueue, temp_db: Database, monkeypatch: pytest.MonkeyPatch, together: int
) -> None:
    """Its bar would otherwise stop short of the end for ever."""
    monkeypatch.setattr(file_gone, "LET_GO_TOGETHER", together)
    noop_handler("probe")
    top = await job_queue.enqueue("probe", {"each": {"faces": 3, "previews": 2}})
    steps = {
        name: await job_queue.enqueue(
            "probe", {"asset_id": name, "products": products}, parent_id=top
        )
        for name, products in (
            ("one", ["faces", "previews"]),
            ("two", ["faces"]),
            ("three", ["faces", "previews"]),
        )
    }

    assert await ForgetWaitingTasks(temp_db).forget(["one", "two"]) == 2

    run = await job_queue.get(top)
    assert run is not None and run.payload["each"] == {"faces": 1, "previews": 1}
    assert await _left(temp_db) == {top, steps["three"]}


async def test_a_press_goes_with_its_last_file_and_stays_while_one_is_left(
    job_queue: JobQueue, temp_db: Database
) -> None:
    noop_handler("probe")
    noop_handler("preview")
    await job_queue.enqueue_many(
        "probe", [{"asset_id": "one"}], requested_by="user-1", title="A press"
    )
    kept = await job_queue.enqueue_many(
        "preview",
        [{"asset_id": "one"}, {"asset_id": "two"}],
        requested_by="user-1",
        title="Another press",
    )
    still = await job_queue.get(kept[1])
    assert still is not None and still.parent_id is not None

    await ForgetWaitingTasks(temp_db).forget(["one"])

    assert await _left(temp_db) == {still.parent_id, still.id}


async def test_activity_is_told_when_tasks_go_and_not_when_none_do(
    job_queue: JobQueue, temp_db: Database, bus: ChangeBus
) -> None:
    noop_handler("probe")
    await job_queue.enqueue("probe", {"asset_id": "one"})
    watching = bus.subscribe("admin")

    assert await ForgetWaitingTasks(temp_db).forget(["another"]) == 0
    assert watching.take(as_admin=True).about == ()

    assert await ForgetWaitingTasks(temp_db).forget(["one"]) == 1
    assert watching.take(as_admin=True).about == (About.JOBS,)


async def test_a_delete_stops_only_the_tasks_running_on_its_files(job_queue: JobQueue) -> None:
    """A picture of a creator outlives its file, and a task not started holds nothing open."""

    async def handler(context: JobContext) -> None:
        return None

    noop_handler("probe")
    register_handler("portrait", handler, name="Test job", outlives_its_file=True)
    ids = {}
    for name, (job_type, asset_id) in {
        "reads": ("probe", "one"),
        "waits": ("probe", "one"),
        "outlives": ("portrait", "one"),
        "another's": ("probe", "two"),
    }.items():
        ids[name] = await job_queue.enqueue(job_type, {"asset_id": asset_id, "n": name})
        if name != "waits":
            await _state(job_queue, ids[name], "running")

    assert await job_queue.call_off_readers(["none"]) == {}
    assert await job_queue.call_off_readers(["one"]) == {"one": [ids["reads"]]}


def _a_job(asset_id: str) -> Job:
    return Job(
        id="j-1",
        parent_id=None,
        type="probe",
        state=JobState.RUNNING,
        priority=1,
        payload={"asset_id": asset_id},
        progress=0.0,
        attempts=0,
        max_attempts=1,
        claimed_by=None,
        heartbeat_at=None,
        error=None,
        note=None,
        run_after=None,
        created_at=0,
        updated_at=0,
    )


def _where(asset_id: str, root_id: str, rel_path: str):  # type: ignore[no-untyped-def]
    from sift.kernel.content.identity_models import Location, LocationStatus

    return Location(
        id="loc-1",
        asset_id=asset_id,
        root_id=root_id,
        folder_id=None,
        rel_path=rel_path,
        filename=rel_path.rsplit("/", 1)[-1],
        size_bytes=1,
        mtime=0,
        status=LocationStatus.PRESENT,
        first_seen_at=0,
        last_seen_at=0,
    )


def test_a_folder_named_twice_as_being_moved_waits_for_both_to_let_go() -> None:
    """Nested moves of the same folder, such as a rename inside a larger move: letting go of the
    inner one leaves the outer still holding it."""
    with being_moved("root-1", "a/b"):
        with being_moved("root-1", "a/b"):
            assert file_gone.on_its_way("root-1", "a/b/c.mp4")
        assert file_gone.on_its_way("root-1", "a/b/c.mp4"), "the outer move is still under way"
    assert not file_gone.on_its_way("root-1", "a/b/c.mp4")


async def test_a_task_told_its_own_file_is_on_its_way_is_held_not_read_there(
    content_store: ContentStore,
) -> None:
    """What `found_at` guards: a task about to read the very file a move is taking elsewhere is
    held, in the words every hold says."""
    here = _where("a-1", "root-1", "a/file.mp4")
    with being_moved("root-1", "a/file.mp4"):
        found_at(here)  # A request's read is no task's, so nothing holds it.
    async with held_if_moved(content_store, _a_job("a-1")):
        with being_moved("root-1", "a/file.mp4"), pytest.raises(JobHeld) as held:
            found_at(here)
    assert held.value.args[0] == MOVED_MEANWHILE


async def test_a_task_the_library_cannot_be_asked_about_fails_as_it_was(
    content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The failure stands where the library itself cannot answer whether the file moved: nothing is
    hidden behind a guess that it did."""

    async def raises(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("the library cannot be asked")

    monkeypatch.setattr(content_store, "location", raises)
    here = _where("a-2", "root-1", "a/file.mp4")

    with pytest.raises(RuntimeError, match="broke it"):
        async with held_if_moved(content_store, _a_job("a-2")):
            found_at(here)
            raise RuntimeError("broke it")
