# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large merge of songs answers at its press and is carried out by a task: the songs going are
marked and recorded in one short write, their files move a paced page per write, and a run cut
short between two pages is finished by the next from the mark."""

from __future__ import annotations

import math
from functools import partial
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import merging
from sift.kernel.access.viewer import Role
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.jobs import (
    STOP_TO_HAND_BACK,
    JobCanceled,
    JobContext,
    JobQueue,
    registered_handlers,
)
from sift.kernel.ledger import Actor
from sift.slices.songs import merge_task
from sift.slices.songs.merge_task import SONG
from sift.slices.songs.service import SongService
from sift.slices.songs.tests.conftest import Clips, named_by_acoustid, sign_in
from sift.testing.fixtures import create_user
from sift.testing.writes import Writes, count_of, some_files

FILES = 7
PAGE = 2
_ON = "SELECT COUNT(*) AS n FROM song_files WHERE song_id = ?"
_SONGS = "SELECT COUNT(*) AS n FROM songs WHERE id = ?"
_MARKS = "SELECT COUNT(*) AS n FROM merging"
_MERGED = "SELECT COUNT(*) AS n FROM workbench_decisions WHERE verb = 'merged'"
_FIELD = "SELECT COUNT(*) AS n FROM assets WHERE music = ?"


class _Reindexed:
    def __init__(self) -> None:
        self.queued: list[str] = []
        self.asks = 0

    async def queue_many(self, asset_ids: Any) -> None:
        self.asks += 1
        self.queued.extend(asset_ids)


@pytest.fixture
def small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pages of `PAGE`, whatever a write takes on a busy machine: no hold is over this target."""
    monkeypatch.setattr(merge_task, "PagePacer", partial(PagePacer, target_ms=math.inf))
    monkeypatch.setattr(merge_task, "PAGE_FIRST", PAGE)
    monkeypatch.setattr(merge_task, "PAGE_MOST", PAGE)


async def _two_songs(temp_db: Database) -> tuple[SongService, Actor, str, str]:
    """A song on seven files with a recording and a note, a bare one, and the admin."""
    admin = await create_user(temp_db, Role.ADMIN)
    service = SongService(temp_db)
    going = await service.create("Going Song", by_user=admin.id)
    kept = await service.create("Kept Song", by_user=admin.id)
    actor = Actor.user(admin.id)
    await service.add(going.id, await some_files(temp_db, FILES), actor=actor)
    await temp_db.execute(
        "UPDATE songs SET recording_id = 'rec-9', notes = 'Sung live' WHERE id = ?", (going.id,)
    )
    return service, actor, going.id, kept.id


async def _nothing(_rows: int) -> None:
    return None


@pytest.mark.integration
@pytest.mark.usefixtures("access")
async def test_a_large_merge_moves_a_page_a_write_and_a_run_cut_short_is_finished(
    temp_db: Database, small_pages: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, actor, going, kept = await _two_songs(temp_db)

    weighed = await merge_task.begin(temp_db, service, into=kept, going=[going], actor=actor)

    # The press: weighed, marked and recorded, with nothing moved yet.
    assert weighed is not None and len(weighed.files) == FILES
    assert await merging.touching(temp_db, SONG, [going])
    assert await merging.touching(temp_db, SONG, [kept])
    # A merge of songs is nobody else's to carry out.
    assert await merging.survivors(temp_db, SONG) == [kept]
    assert await merging.survivors(temp_db, "person") == []
    assert await count_of(temp_db, _MERGED) == 1
    assert await count_of(temp_db, _ON, (going,)) == FILES

    writes = Writes(temp_db, monkeypatch)
    writes.fail_at = 3
    with pytest.raises(RuntimeError):
        await merge_task.carry_out(temp_db, kept, moved=_nothing)
    # Two pages landed, each its own write, each file's Music field with it; the song going is
    # still there, and still marked.
    assert await count_of(temp_db, _ON, (going,)) == FILES - 2 * PAGE
    assert await count_of(temp_db, _FIELD, ("Kept Song",)) == 2 * PAGE
    assert await count_of(temp_db, _SONGS, (going,)) == 1
    assert await count_of(temp_db, _MARKS) == 1

    writes.fail_at = 0
    assert await merge_task.carry_out(temp_db, kept, moved=_nothing) == 1

    assert await count_of(temp_db, _SONGS, (going,)) == 0
    assert await count_of(temp_db, _ON, (kept,)) == FILES
    now = await service.get(kept)
    assert now is not None and (now.recording_id, now.notes) == ("rec-9", "Sung live")
    assert await count_of(temp_db, _MARKS) == 0
    # Recorded once, at the press, however many runs it took.
    assert await count_of(temp_db, _MERGED) == 1
    assert await merge_task.carry_out(temp_db, kept, moved=_nothing) == 0


@pytest.mark.integration
@pytest.mark.usefixtures("access")
async def test_the_task_reads_the_mark_says_how_far_it_is_and_is_found_again_after_a_stop(
    temp_db: Database, job_queue: JobQueue, clean_handlers: None, small_pages: None
) -> None:
    service, actor, going, kept = await _two_songs(temp_db)
    reindexed = _Reindexed()
    merge_task.register(database=temp_db, service=service, reindexer=reindexed)  # type: ignore[arg-type]
    await merge_task.begin(temp_db, service, into=kept, going=[going], actor=actor)

    # No task holds the merge: a start, or a press that finds it, hands it to one, once.
    assert await merge_task.resume(job_queue, temp_db) == 1
    assert await merge_task.resume(job_queue, temp_db) == 0
    job = await job_queue.claim("worker")
    assert job is not None and job.type == merge_task.MERGE_SONGS
    context = JobContext(job=job, worker_id="worker", queue=job_queue)

    await registered_handlers()[merge_task.MERGE_SONGS](context)

    assert await count_of(temp_db, _SONGS, (going,)) == 0
    assert await count_of(temp_db, _FIELD, ("Kept Song",)) == FILES
    assert context.noted == "Merged 1 song into Kept Song."
    assert len(reindexed.queued) == FILES
    running = await job_queue.get(job.id)
    assert running is not None and 0 < running.progress <= 0.99


@pytest.mark.integration
@pytest.mark.usefixtures("access")
async def test_sift_stopping_hands_the_merge_back_between_two_pages(
    temp_db: Database, job_queue: JobQueue, clean_handlers: None, small_pages: None
) -> None:
    service, actor, going, kept = await _two_songs(temp_db)
    reindexed = _Reindexed()
    merge_task.register(database=temp_db, service=service, reindexer=reindexed)  # type: ignore[arg-type]
    await merge_task.begin(temp_db, service, into=kept, going=[going], actor=actor)
    await merge_task.start(job_queue, kept, actor_id=None)
    job = await job_queue.claim("worker")
    assert job is not None
    context = JobContext(job=job, worker_id="worker", queue=job_queue)
    context.told_to_stop(STOP_TO_HAND_BACK)

    with pytest.raises(JobCanceled):
        await merge_task.run(context, database=temp_db, service=service, reindexer=reindexed)  # type: ignore[arg-type]

    # One page moved, the mark stands, and the task is back in the line to finish it.
    assert await count_of(temp_db, _ON, (going,)) == FILES - PAGE
    assert await count_of(temp_db, _MARKS) == 1
    assert await job_queue.is_live(merge_task.MERGE_SONGS, {"keeping": kept})


@pytest.mark.integration
@pytest.mark.usefixtures("access")
async def test_a_song_gone_part_way_takes_its_mark_and_a_survivor_gone_frees_the_rest(
    temp_db: Database,
) -> None:
    service, actor, going, kept = await _two_songs(temp_db)
    await merge_task.begin(temp_db, service, into=kept, going=[going], actor=actor)
    await temp_db.execute("DELETE FROM songs WHERE id = ?", (going,))

    assert await merge_task.carry_out(temp_db, kept, moved=_nothing) == 1
    assert await count_of(temp_db, _MARKS) == 0

    assert actor.id is not None
    other = await service.create("Other Song", by_user=actor.id)
    await merge_task.begin(temp_db, service, into=other.id, going=[kept], actor=actor)
    await temp_db.execute("DELETE FROM songs WHERE id = ?", (other.id,))

    # Nothing is merged into nothing: the mark comes off and the song going is as it was.
    assert await merge_task.carry_out(temp_db, other.id, moved=_nothing) == 0
    assert await count_of(temp_db, _MARKS) == 0
    assert await count_of(temp_db, _SONGS, (kept,)) == 1


@pytest.mark.integration
@pytest.mark.usefixtures("access")
async def test_a_task_whose_survivor_is_gone_says_nothing_was_merged_and_reindexes_nothing(
    temp_db: Database, job_queue: JobQueue, clean_handlers: None
) -> None:
    service, actor, going, kept = await _two_songs(temp_db)
    reindexed = _Reindexed()
    merge_task.register(database=temp_db, service=service, reindexer=reindexed)  # type: ignore[arg-type]
    await merge_task.begin(temp_db, service, into=kept, going=[going], actor=actor)
    await merge_task.start(job_queue, kept, actor_id=None)
    job = await job_queue.claim("worker")
    assert job is not None
    context = JobContext(job=job, worker_id="worker", queue=job_queue)
    await temp_db.execute("DELETE FROM songs WHERE id = ?", (kept,))

    await merge_task.run(context, database=temp_db, service=service, reindexer=reindexed)  # type: ignore[arg-type]

    assert context.noted == "Nothing to merge."
    assert reindexed.asks == 0
    assert await count_of(temp_db, _ON, (going,)) == FILES
    assert await count_of(temp_db, _MARKS) == 0


def test_a_large_merge_answers_with_its_task_and_the_song_going_is_offered_nowhere(
    client: TestClient, clips: Clips, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client)
    going = named_by_acoustid(client, clips.first, "Going Song", "rec-1")
    kept = named_by_acoustid(client, clips.second, "Kept Song", "rec-2")
    other = named_by_acoustid(client, clips.third, "Other Song", "rec-3")
    monkeypatch.setattr(merge_task, "MOST_WHILE_WAITING", 0)
    handed: list[str] = []

    async def held(_queue: object, keeping: str, *, actor_id: str | None) -> str:
        handed.append(keeping)
        return "the-task"

    # The task is held back, so the merge stays under way while the screens are asked.
    monkeypatch.setattr(merge_task, "start", held)

    answer = client.post("/api/songs/merge", json={"songs": [going], "into": kept})

    assert answer.status_code == 200, answer.text
    assert (answer.json()["job_id"], answer.json()["files"]) == ("the-task", 1)
    assert handed == [kept]
    listed = [one["id"] for one in client.get("/api/songs").json()["items"]]
    assert going not in listed and kept in listed
    assert client.get(f"/api/songs/{going}").status_code == 404
    again = client.post("/api/songs/merge", json={"songs": [going], "into": other})
    assert again.status_code == 404
    # The survivor is part of the merge too: nothing folds it away while its files still move.
    onward = client.post("/api/songs/merge", json={"songs": [kept], "into": other})
    assert onward.status_code == 409
    assert onward.json()["detail"] == merging.STILL_MERGING
    assert handed == [kept, kept]


def test_a_small_merge_is_done_at_the_press_with_no_task(client: TestClient, clips: Clips) -> None:
    sign_in(client)
    going = named_by_acoustid(client, clips.first, "Going Song", "rec-1")
    kept = named_by_acoustid(client, clips.second, "Kept Song", "rec-2")

    answer = client.post("/api/songs/merge", json={"songs": [going], "into": kept})

    assert answer.status_code == 200, answer.text
    assert answer.json()["job_id"] is None
    assert client.get(f"/api/songs/{going}").status_code == 404


def test_the_task_says_what_it_merged() -> None:
    assert merge_task.note_of(1, "Kept Song") == "Merged 1 song into Kept Song."
    assert merge_task.note_of(3, "Kept Song") == "Merged 3 songs into Kept Song."
    assert merge_task.note_of(0, "Kept Song") == "Nothing to merge."
    assert merge_task.note_of(1, None) == "Nothing to merge."
