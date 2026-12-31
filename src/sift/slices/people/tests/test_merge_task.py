# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large merge answers at its press and is carried out by a task: the one going is marked and
recorded in one short write, its files move a paced page per write, and a run cut short between
two pages is finished by the next from the mark."""

from __future__ import annotations

import math
from functools import partial
from typing import Any

import pytest
from fastapi.testclient import TestClient

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel.access import Repository, merging
from sift.kernel.access.viewer import Role
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.kernel.jobs import (
    STOP_TO_HAND_BACK,
    JobCanceled,
    JobContext,
    JobQueue,
    registered_handlers,
)
from sift.kernel.ledger import Actor
from sift.slices.people import merge_paged, merge_task, router_merges, site_merge
from sift.slices.people.merge_paged import PERSON, SITE
from sift.slices.people.service import PeopleService
from sift.slices.people.tests.conftest import Library, assign, make_person, sign_in
from sift.slices.people.tests.test_site_merge import _attribute, _make_site, _username
from sift.testing.fixtures import create_user
from sift.testing.writes import Writes, count_of, every_file_hidden, some_files

FILES = 7
SHARED = 2
PAGE = 2
_ON = "SELECT COUNT(*) AS n FROM asset_people WHERE person_id = ?"
_PEOPLE = "SELECT COUNT(*) AS n FROM people WHERE id = ?"
_MARKS = "SELECT COUNT(*) AS n FROM merging"
_MERGED = "SELECT COUNT(*) AS n FROM workbench_decisions WHERE verb = 'merged'"
_ALIAS = "SELECT COUNT(*) AS n FROM people_aliases WHERE person_id = ? AND alias = ?"


class _Reindexed:
    def __init__(self) -> None:
        self.queued: list[str] = []
        self.into: list[str] = []

    async def queue_many(self, asset_ids: Any) -> None:
        self.queued.extend(asset_ids)

    async def recognized(self, person_id: str) -> None:
        self.into.append(person_id)


@pytest.fixture
def small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pages of `PAGE`, whatever a write takes on a busy machine: no hold is over this target."""
    monkeypatch.setattr(merge_paged, "PagePacer", partial(PagePacer, target_ms=math.inf))
    monkeypatch.setattr(merge_paged, "PAGE_FIRST", PAGE)
    monkeypatch.setattr(merge_paged, "PAGE_MOST", PAGE)
    monkeypatch.setattr(merge_paged, "ACTS_LEAST", 1)


async def _two_people(temp_db: Database, access: Repository) -> tuple[PeopleService, Any, str, str]:
    """Somebody on seven files and somebody on two of the same, and the admin who merges them."""
    admin = await create_user(temp_db, Role.ADMIN)
    service = PeopleService(temp_db, access)
    going = await service.create_person(admin, "Bryn C", notes=None)
    kept = await service.create_person(admin, "Bryn Calloway", notes=None)
    files = await some_files(temp_db, FILES)
    actor = Actor.user(admin.id)
    await service.assign(files, [going.id], actor=actor)
    await service.assign(files[:SHARED], [kept.id], actor=actor)
    return service, admin, going.id, kept.id


@pytest.mark.integration
async def test_a_large_merge_moves_a_page_a_write_and_a_run_cut_short_is_finished(
    temp_db: Database, access: Repository, small_pages: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, admin, going, kept = await _two_people(temp_db, access)

    async def moved(_rows: int) -> None:
        return None

    weighed = await merge_paged.begin_people(
        temp_db, losing=[going], keeping=kept, actor=Actor.user(admin.id)
    )

    assert await service.merging_into(admin, PERSON, kept)
    guest = await create_user(temp_db, Role.GUEST)
    assert not await service.merging_into(guest, PERSON, kept), "a guest is told of no merge"
    # The press: weighed, marked and recorded, with nothing moved yet.
    assert weighed is not None and weighed.files == FILES
    assert await merging.touching(temp_db, PERSON, [going])
    assert await merging.touching(temp_db, PERSON, [kept])
    assert await count_of(temp_db, _MERGED) == 1
    assert await count_of(temp_db, _ON, (going,)) == FILES

    writes = Writes(temp_db, monkeypatch)
    # The first write says whose Hidden held the one going; each after it is a page.
    writes.fail_at = 4
    with pytest.raises(RuntimeError):
        await merge_paged.carry_out(temp_db, access, PERSON, kept, moved=moved)
    # Two pages landed, each its own write; the one going is still there, and still marked.
    assert await count_of(temp_db, _ON, (going,)) == FILES - 2 * PAGE
    assert await count_of(temp_db, _PEOPLE, (going,)) == 1
    assert await count_of(temp_db, _MARKS) == 1

    writes.fail_at = 0
    assert await merge_paged.carry_out(temp_db, access, PERSON, kept, moved=moved) == 1

    assert await count_of(temp_db, _PEOPLE, (going,)) == 0
    assert await count_of(temp_db, _ON, (kept,)) == FILES
    assert await count_of(temp_db, _ALIAS, (kept, "Bryn C")) == 1
    assert await count_of(temp_db, _MARKS) == 0
    # Recorded once, at the press, however many runs it took.
    assert await count_of(temp_db, _MERGED) == 1
    # Nothing is left under way, so a run after the end does nothing.
    assert await merge_paged.carry_out(temp_db, access, PERSON, kept, moved=moved) == 0


@pytest.mark.integration
@pytest.mark.parametrize("ends", ["carried out", "let go"])
async def test_whose_hidden_held_the_one_going_is_kept_before_a_page_of_it_moves(
    temp_db: Database, access: Repository, small_pages: None, ends: str
) -> None:
    """Every file of it is in the admin's Hidden, which nothing says once they have moved. One the
    merge lets go of stays, so nothing is kept of it."""
    _service, admin, going, kept = await _two_people(temp_db, access)
    await every_file_hidden(temp_db, admin.id)

    async def moved(_rows: int) -> None:
        return None

    async def held() -> list[int]:
        rows = await temp_db.fetch_all(
            "SELECT held FROM gone_from_hidden WHERE user_id = ? AND thing_id = ?",
            (admin.id, going),
        )
        return [int(row["held"]) for row in rows]

    await merge_paged.begin_people(
        temp_db, losing=[going], keeping=kept, actor=Actor.user(admin.id)
    )
    assert await held() == [0], "the one going is still there"
    if ends == "carried out":
        await merge_paged.carry_out(temp_db, access, PERSON, kept, moved=moved)
        assert await held() == [1]
    else:
        async with temp_db.write() as connection:
            await merging.let_go(connection, PERSON, kept)
        assert await held() == []


@pytest.mark.integration
async def test_the_task_reads_the_mark_says_how_far_it_is_and_is_found_again_after_a_stop(
    temp_db: Database,
    access: Repository,
    job_queue: JobQueue,
    clean_handlers: None,
    small_pages: None,
) -> None:
    service, admin, going, kept = await _two_people(temp_db, access)
    reindexed = _Reindexed()
    merge_task.register(
        database=temp_db,
        access=access,
        service=service,
        reindexer=reindexed,  # type: ignore[arg-type]
        recognized=reindexed.recognized,
    )
    await merge_paged.begin_people(
        temp_db, losing=[going], keeping=kept, actor=Actor.user(admin.id)
    )

    # No task holds the merge: a start, or a press that finds it, hands it to one, once.
    assert await merge_task.resume(job_queue, temp_db) == 1
    assert await merge_task.resume(job_queue, temp_db) == 0
    job = await job_queue.claim("worker")
    assert job is not None and job.type == merge_task.MERGE_PEOPLE
    context = JobContext(job=job, worker_id="worker", queue=job_queue)

    await registered_handlers()[merge_task.MERGE_PEOPLE](context)

    assert await count_of(temp_db, _PEOPLE, (going,)) == 0
    assert await count_of(temp_db, _ON, (kept,)) == FILES
    assert context.noted == "Merged 1 person into Bryn Calloway."
    # Told once, when the last page has moved: what faces are asked about is worked out again.
    assert reindexed.into == [kept]
    assert len(reindexed.queued) == FILES
    running = await job_queue.get(job.id)
    assert running is not None and 0 < running.progress <= 0.99


@pytest.mark.integration
async def test_sift_stopping_hands_the_merge_back_between_two_pages(
    temp_db: Database,
    access: Repository,
    job_queue: JobQueue,
    clean_handlers: None,
    small_pages: None,
) -> None:
    service, admin, going, kept = await _two_people(temp_db, access)
    reindexed = _Reindexed()
    merge_task.register(
        database=temp_db,
        access=access,
        service=service,
        reindexer=reindexed,  # type: ignore[arg-type]
        recognized=reindexed.recognized,
    )
    await merge_paged.begin_people(
        temp_db, losing=[going], keeping=kept, actor=Actor.user(admin.id)
    )
    await merge_task.start(job_queue, PERSON, kept, actor_id=admin.id)
    job = await job_queue.claim("worker")
    assert job is not None
    context = JobContext(job=job, worker_id="worker", queue=job_queue)
    context.told_to_stop(STOP_TO_HAND_BACK)

    with pytest.raises(JobCanceled):
        await merge_task.carry_out(
            context,
            PERSON,
            database=temp_db,
            access=access,
            service=service,
            reindexer=reindexed,  # type: ignore[arg-type]
            recognized=reindexed.recognized,
        )

    # One page moved, the mark stands, and the task is back in the line to finish it.
    assert await count_of(temp_db, _ON, (going,)) == FILES - PAGE
    assert await count_of(temp_db, _MARKS) == 1
    assert await job_queue.is_live(merge_task.MERGE_PEOPLE, {"keeping": kept})


_SITE = "INSERT INTO sites (id, name) VALUES (?, ?)"
_USERNAME = "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)"
_FILED = "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)"
_FILED_UNDER = "SELECT COUNT(*) AS n FROM asset_usernames WHERE username_id = ?"
_USERNAMES_ON = "SELECT COUNT(*) AS n FROM usernames WHERE site_id = ?"
_SITES = "SELECT COUNT(*) AS n FROM sites WHERE id = ?"
_SITE_ALIAS = "SELECT COUNT(*) AS n FROM site_aliases WHERE site_id = ? AND alias = ?"


@pytest.mark.integration
async def test_a_large_merge_of_sites_folds_a_twin_and_moves_the_rest_a_page_a_write(
    temp_db: Database, access: Repository, small_pages: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    going, kept = new_id(), new_id()
    twin, its_twin, alone, other = new_id(), new_id(), new_id(), new_id()
    files = await some_files(temp_db, FILES)
    async with temp_db.write() as connection:
        await connection.execute(_SITE, (going, "alphasite"))
        await connection.execute(_SITE, (kept, "betasite"))
        # The same name on both Sites, a username only the one going has, and another like it.
        for username, site, name in (
            (twin, going, "bryn"),
            (its_twin, kept, "bryn"),
            (alone, going, "calloway"),
            (other, going, "dax"),
        ):
            await connection.execute(_USERNAME, (username, site, name))
        for at, asset_id in enumerate(files):
            await connection.execute(_FILED, (asset_id, twin if at < 5 else alone))
        await connection.execute(_FILED, (files[0], its_twin))

    async def moved(_rows: int) -> None:
        return None

    weighed = await merge_paged.begin_sites(
        temp_db, losing=[going], keeping=kept, actor=Actor.user(admin.id)
    )
    assert weighed is not None and weighed.files == FILES
    assert await merging.touching(temp_db, SITE, [going])

    writes = Writes(temp_db, monkeypatch)
    writes.fail_at = 3
    with pytest.raises(RuntimeError):
        await merge_paged.carry_out(temp_db, access, SITE, kept, moved=moved)
    # One page of the twin's files moved onto the username that survives.
    assert await count_of(temp_db, _FILED_UNDER, (twin,)) == 5 - PAGE
    assert await count_of(temp_db, _SITES, (going,)) == 1

    # The next run: the twin's last files in two writes and a look that finds none, the twin
    # itself, then the usernames with no twin, the first in a write of its own.
    writes.opened, writes.fail_at = 0, 7
    with pytest.raises(RuntimeError):
        await merge_paged.carry_out(temp_db, access, SITE, kept, moved=moved)
    assert await count_of(temp_db, _USERNAMES_ON, (kept,)) == 2
    assert await count_of(temp_db, _SITES, (going,)) == 1

    writes.fail_at = 0
    assert await merge_paged.carry_out(temp_db, access, SITE, kept, moved=moved) == 1

    assert await count_of(temp_db, _SITES, (going,)) == 0
    assert await count_of(temp_db, _USERNAMES_ON, (kept,)) == 3
    assert await count_of(temp_db, _FILED_UNDER, (its_twin,)) == 5
    assert await count_of(temp_db, _FILED_UNDER, (alone,)) == FILES - 5
    assert await count_of(temp_db, _SITE_ALIAS, (kept, "alphasite")) == 1
    assert await count_of(temp_db, _MARKS) == 0
    assert await count_of(temp_db, _MERGED) == 1


@pytest.mark.integration
@pytest.mark.parametrize("twinned", [True, False])
async def test_the_bar_of_a_merge_of_sites_counts_the_files_its_usernames_carry(
    temp_db: Database, access: Repository, small_pages: None, twinned: bool
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    going, kept, first, second = (new_id() for _ in range(4))
    files = await some_files(temp_db, FILES)
    async with temp_db.write() as connection:
        await connection.execute(_SITE, (going, "alphasite"))
        await connection.execute(_SITE, (kept, "betasite"))
        await connection.execute(_USERNAME, (first, going, "bryn"))
        other = (second, kept, "bryn") if twinned else (second, going, "calloway")
        await connection.execute(_USERNAME, other)
        await connection.executemany(_FILED, [(one, first) for one in files])
    told: list[int] = []

    async def moved(rows: int) -> None:
        told.append(rows)

    await merge_paged.begin_sites(temp_db, losing=[going], keeping=kept, actor=Actor.user(admin.id))
    (marked,) = await merging.into(temp_db, SITE, kept)
    await merge_paged.carry_out(temp_db, access, SITE, kept, moved=moved)

    # Every row of the bar is told of, and a twin's files a page at a time as they move.
    assert sum(told) == marked.rows
    assert marked.rows >= FILES + (1 if twinned else 2)
    assert told[:5] == [2, 2, 2, 1, 1] if twinned else FILES in told


@pytest.mark.integration
async def test_a_merge_marked_with_fewer_rows_than_are_left_starts_its_bar_at_nothing(
    temp_db: Database,
    access: Repository,
    job_queue: JobQueue,
    clean_handlers: None,
    small_pages: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, admin, going, kept = await _two_people(temp_db, access)
    reindexed = _Reindexed()
    merge_task.register(
        database=temp_db,
        access=access,
        service=service,
        reindexer=reindexed,  # type: ignore[arg-type]
        recognized=reindexed.recognized,
    )
    await merge_paged.begin_people(
        temp_db, losing=[going], keeping=kept, actor=Actor.user(admin.id)
    )
    await temp_db.execute("UPDATE merging SET rows = 1")
    await merge_task.start(job_queue, PERSON, kept, actor_id=admin.id)
    job = await job_queue.claim("worker")
    assert job is not None
    context = JobContext(job=job, worker_id="worker", queue=job_queue)
    said: list[float] = []

    async def report(_context: JobContext, part: float) -> None:
        said.append(part)

    monkeypatch.setattr(JobContext, "report_progress", report)
    await registered_handlers()[merge_task.MERGE_PEOPLE](context)

    assert said == sorted(said)
    assert said[0] < 0.5


@pytest.mark.integration
async def test_a_site_takes_the_parent_and_the_details_it_lacks_and_keeps_its_own(
    temp_db: Database, access: Repository
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    network, other, going, bare, placed = (new_id() for _ in range(5))
    filled = "INSERT INTO sites (id, name, parent_id, notes) VALUES (?, ?, ?, ?)"
    async with temp_db.write() as connection:
        await connection.execute(_SITE, (network, "network"))
        await connection.execute(_SITE, (other, "othernetwork"))
        await connection.execute(filled, (going, "alphasite", network, "its details"))
        await connection.execute(_SITE, (bare, "betasite"))
        await connection.execute(filled, (placed, "gammasite", other, "its own"))
    actor = Actor.user(admin.id)

    await site_merge.merge_many(temp_db, access, losing=[going], keeping=bare, actor=actor)

    row = await temp_db.fetch_one("SELECT parent_id, notes FROM sites WHERE id = ?", (bare,))
    assert row is not None and (row["parent_id"], row["notes"]) == (network, "its details")

    again = new_id()
    async with temp_db.write() as connection:
        await connection.execute(filled, (again, "deltasite", network, "its details"))
    await site_merge.merge_many(temp_db, access, losing=[again], keeping=placed, actor=actor)

    row = await temp_db.fetch_one("SELECT parent_id, notes FROM sites WHERE id = ?", (placed,))
    assert row is not None and (row["parent_id"], row["notes"]) == (other, "its own")


@pytest.mark.integration
async def test_the_sites_task_merges_and_names_the_files_whose_text_changed(
    temp_db: Database, access: Repository, job_queue: JobQueue, clean_handlers: None
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    service = PeopleService(temp_db, access)
    reindexed = _Reindexed()
    merge_task.register(
        database=temp_db,
        access=access,
        service=service,
        reindexer=reindexed,  # type: ignore[arg-type]
        recognized=reindexed.recognized,
    )
    going, kept, username = new_id(), new_id(), new_id()
    files = await some_files(temp_db, 3)
    async with temp_db.write() as connection:
        await connection.execute(_SITE, (going, "alphasite"))
        await connection.execute(_SITE, (kept, "betasite"))
        await connection.execute(_USERNAME, (username, going, "bryn"))
        await connection.executemany(_FILED, [(one, username) for one in files])
    await merge_paged.begin_sites(temp_db, losing=[going], keeping=kept, actor=Actor.user(admin.id))
    await merge_task.start(job_queue, SITE, kept, actor_id=admin.id)
    job = await job_queue.claim("worker")
    assert job is not None and job.type == merge_task.MERGE_SITES
    context = JobContext(job=job, worker_id="worker", queue=job_queue)

    await registered_handlers()[merge_task.MERGE_SITES](context)

    assert await count_of(temp_db, _SITES, (going,)) == 0
    assert context.noted == "Merged 1 Site into betasite."
    assert reindexed.into == []
    assert sorted(reindexed.queued) == sorted(files)


@pytest.mark.integration
async def test_a_survivor_removed_part_way_frees_the_ones_going(
    temp_db: Database, access: Repository
) -> None:
    _service, admin, going, kept = await _two_people(temp_db, access)
    await merge_paged.begin_people(
        temp_db, losing=[going], keeping=kept, actor=Actor.user(admin.id)
    )
    await temp_db.execute("DELETE FROM people WHERE id = ?", (kept,))

    async def moved(_rows: int) -> None:
        return None

    assert await merge_paged.carry_out(temp_db, access, PERSON, kept, moved=moved) == 0

    # Nothing is merged into nobody: the mark comes off and the one going is as she was.
    assert await count_of(temp_db, _MARKS) == 0
    assert await count_of(temp_db, _ON, (going,)) == FILES
    assert not await merging.touching(temp_db, PERSON, [going])


@pytest.mark.integration
@pytest.mark.parametrize("before", ["survivor removed", "an earlier run finished"])
async def test_a_task_with_nothing_left_to_merge_says_so_and_reads_no_file_again(
    temp_db: Database, access: Repository, job_queue: JobQueue, clean_handlers: None, before: str
) -> None:
    service, admin, going, kept = await _two_people(temp_db, access)
    reindexed = _Reindexed()
    merge_task.register(
        database=temp_db,
        access=access,
        service=service,
        reindexer=reindexed,  # type: ignore[arg-type]
        recognized=reindexed.recognized,
    )
    await merge_paged.begin_people(
        temp_db, losing=[going], keeping=kept, actor=Actor.user(admin.id)
    )
    await merge_task.start(job_queue, PERSON, kept, actor_id=admin.id)

    async def moved(_rows: int) -> None:
        return None

    removed = before == "survivor removed"
    if removed:
        await temp_db.execute("DELETE FROM people WHERE id = ?", (kept,))
    else:
        assert await merge_paged.carry_out(temp_db, access, PERSON, kept, moved=moved) == 1
    job = await job_queue.claim("worker")
    assert job is not None
    context = JobContext(job=job, worker_id="worker", queue=job_queue)

    await registered_handlers()[merge_task.MERGE_PEOPLE](context)

    assert context.noted == "Nothing to merge."
    assert (reindexed.queued, reindexed.into) == ([], [])
    # The files are on whoever is left, all of them.
    assert await count_of(temp_db, _ON, (going if removed else kept,)) == FILES


def test_a_large_merge_of_sites_answers_with_its_task(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client)
    keep = _make_site(client, "betasite")
    gone = _make_site(client, "alphasite")
    _attribute(client, library.shared, _username(client, gone, "bryn"))
    _attribute(client, library.private, _username(client, keep, "calloway"))
    monkeypatch.setattr(router_merges, "MOST_SITE_FILES_WHILE_WAITING", 0)

    async def held(_queue: object, _kind: str, _keeping: str, *, actor_id: str | None) -> str:
        return "the-task"

    monkeypatch.setattr(merge_task, "start", held)

    answer = client.post("/api/sites/merge", json={"sites": [gone], "into": keep})

    assert answer.status_code == 200, answer.text
    assert answer.json()["job_id"] == "the-task"
    listed = [one["id"] for one in client.get("/api/sites").json()["items"]]
    assert gone not in listed and keep in listed
    # The page of the one kept says its count is still climbing, and no other does.
    assert client.get(f"/api/sites/{keep}").json()["merging"] is True
    again = client.post("/api/sites/merge", json={"sites": [gone], "into": keep})
    assert again.status_code == 404


def test_a_page_of_the_record_is_never_cut_to_an_act_or_two() -> None:
    """Every page sums its acts' presses again, so pages cut small cost a long press the most."""
    pacer = merge_paged._acts_pacer()
    sizes = []
    for _ in range(6):
        # Four milliseconds an act: a page of any size is over the target, and none is cut lower.
        pacer.held(4.0 * pacer.size)
        sizes.append(pacer.size)
    assert min(sizes) == merge_paged.ACTS_LEAST == 100
    pacer.held(1.0)
    assert pacer.size > merge_paged.ACTS_LEAST


def test_the_task_says_what_it_merged() -> None:
    assert merge_task.note_of(PERSON, 2, "Bryn Calloway") == "Merged 2 people into Bryn Calloway."
    assert merge_task.note_of(SITE, 1, "alphasite") == "Merged 1 Site into alphasite."
    assert merge_task.note_of(SITE, 3, "alphasite") == "Merged 3 Sites into alphasite."
    assert merge_task.note_of(PERSON, 0, "Bryn Calloway") == "Nothing to merge."
    assert merge_task.note_of(PERSON, 1, None) == "Nothing to merge."


def test_a_large_merge_answers_with_its_task_and_the_one_going_is_offered_nowhere(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    joan = make_person(client, "Joan")
    assign(client, [library.shared], [jane])
    monkeypatch.setattr(merge_paged, "MOST_WHILE_WAITING", 0)
    handed: list[tuple[str, str]] = []

    async def held(_queue: object, kind: str, keeping: str, *, actor_id: str | None) -> str:
        handed.append((kind, keeping))
        return "the-task"

    # The task is held back, so the merge stays under way while the screens are asked.
    monkeypatch.setattr(merge_task, "start", held)

    answer = client.post("/api/people/merge", json={"people": [jane], "into": doe})

    assert answer.status_code == 200, answer.text
    assert answer.json()["job_id"] == "the-task"
    assert answer.json()["files"] == 1
    assert handed == [(PERSON, doe)]
    # Not on the wall, not behind her id, and not to be edited or merged a second time.
    listed = [one["id"] for one in client.get("/api/people").json()["items"]]
    assert jane not in listed and doe in listed
    # The page of the one kept says her count is still climbing, and no other does.
    assert client.get(f"/api/people/{doe}").json()["merging"] is True
    assert client.get(f"/api/people/{joan}").json()["merging"] is False
    assert client.get(f"/api/people/{jane}").status_code == 404
    assert client.put(f"/api/people/{jane}", json={"name": "Janet"}).status_code == 404
    again = client.post("/api/people/merge", json={"people": [jane], "into": joan})
    assert again.status_code == 404
    # The survivor is part of the merge too: nothing folds her away while her files still move.
    onward = client.post("/api/people/merge", json={"people": [doe], "into": joan})
    assert onward.status_code == 409
    assert onward.json()["detail"] == merging.STILL_MERGING
    assert handed == [(PERSON, doe), (PERSON, doe)]


def test_a_small_merge_is_done_at_the_press_with_no_task(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    assign(client, [library.shared], [jane])

    answer = client.post("/api/people/merge", json={"people": [jane], "into": doe})

    assert answer.status_code == 200, answer.text
    assert answer.json()["job_id"] is None
    assert client.get(f"/api/people/{doe}").json()["merging"] is False
    assert client.get(f"/api/people/{jane}").status_code == 404
    assert [one["id"] for one in client.get(f"/api/assets/{library.shared}/people").json()] == [doe]
