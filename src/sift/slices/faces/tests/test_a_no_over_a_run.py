# SPDX-License-Identifier: AGPL-3.0-or-later
"""A No over one person's whole run of faces goes a page at a time: one write a page with the
receipt in it, so a run cut half way leaves a line whose Undo puts back what it reached."""

from __future__ import annotations

from typing import cast

import pytest
from structlog.testing import capture_logs

# For its side effect: registering the table the receipts are written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Role, Viewer
from sift.kernel.content import Root
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobContext, JobQueue
from sift.slices.faces import jobs_refuse, router_answers, service_runs
from sift.slices.faces import settings as face_settings
from sift.slices.faces.jobs_refuse import FACE_REFUSE
from sift.slices.faces.queue import IdentifiedRecords
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import (
    FakePreferences,
    make_person,
    many_files,
    reject_named,
)
from sift.slices.workbench.store import Decision
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration

FACES = 25
PAGE = 10


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, Role.ADMIN)


@pytest.fixture
def written(service: FaceService, temp_db: Database) -> WorkbenchStore:
    record = WorkbenchStore(temp_db)
    service._recorder = record
    return record


@pytest.fixture
async def bryn(temp_db: Database, store: Store, library: Root) -> str:
    """Bryn Calloway named by Sift on one face in each of `FACES` files."""
    person = await make_person(temp_db, "Bryn Calloway")
    for asset_id in await many_files(temp_db, library, FACES):
        await temp_db.execute(
            "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
            " person_id, attribution, named_by, confidence, created_at)"
            " VALUES (?, ?, 0, 0, 1, 1.0, ?, 'matched', 'sift', 0.7, 0)",
            (new_id(), asset_id, person),
        )
    return person


async def _named(temp_db: Database, person: str) -> int:
    row = await temp_db.fetch_one(
        "SELECT COUNT(*) AS n FROM face_tracks WHERE person_id = ? AND attribution = 'matched'",
        (person,),
    )
    assert row is not None
    return int(row["n"])


async def _receipts(written: WorkbenchStore) -> list[Decision]:
    found, _total = await written.recent(limit=10, offset=0)
    return [one for one in found if one.title.startswith("You said")]


@pytest.fixture
def small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_runs, "PRESS_FIRST_PAGE", PAGE)
    monkeypatch.setattr(service_runs, "_REFUSED_PER_WRITE", PAGE)


@pytest.mark.usefixtures("small_pages")
async def test_a_whole_run_is_one_receipt_however_many_pages_it_took(
    temp_db: Database, service: FaceService, admin: Viewer, written: WorkbenchStore, bryn: str
) -> None:
    done = await reject_named(service, admin, bryn)

    assert done.changed == FACES and await _named(temp_db, bryn) == 0
    (receipt,) = await _receipts(written)
    assert receipt.id == done.decision_id
    assert receipt.title == f"You said {FACES} faces are not Bryn Calloway"

    assert await IdentifiedRecords(service).reverse(admin, receipt.id, receipt.payload)
    assert await _named(temp_db, bryn) == FACES


@pytest.mark.usefixtures("small_pages")
async def test_a_run_cut_half_way_leaves_a_receipt_that_undoes_what_it_did(
    temp_db: Database,
    service: FaceService,
    store: Store,
    admin: Viewer,
    written: WorkbenchStore,
    bryn: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    whole = store.refuse_page
    pages = 0

    async def cut_after_two(*given: object, **named: object) -> list[str]:
        nonlocal pages
        pages += 1
        if pages > 2:
            raise RuntimeError("the run stopped here")
        return await whole(*given, **named)  # type: ignore[arg-type]

    monkeypatch.setattr(store, "refuse_page", cut_after_two)

    with pytest.raises(RuntimeError):
        await reject_named(service, admin, bryn)

    assert await _named(temp_db, bryn) == FACES - 2 * PAGE
    (receipt,) = await _receipts(written)
    assert receipt.title == f"You said {2 * PAGE} faces are not Bryn Calloway"
    assert await IdentifiedRecords(service).reverse(admin, receipt.id, receipt.payload)
    assert await _named(temp_db, bryn) == FACES


class _Pressed:
    """A task as its handler sees it: who pressed, what the press named, and what it reports."""

    def __init__(self, user_id: str, payload: dict[str, object]) -> None:
        self.pressed_by = user_id
        self.payload = payload
        self.progress: list[float] = []
        self.note = ""

    async def set_progress(self, done: float) -> None:
        self.progress.append(done)

    async def set_note(self, said: str) -> None:
        self.note = said


class _Queue:
    def __init__(self) -> None:
        self.enqueued: list[tuple[str, dict[str, object], str | None]] = []

    async def enqueue(
        self, job_type: str, payload: dict[str, object], *, requested_by: str | None = None
    ) -> str:
        self.enqueued.append((job_type, payload, requested_by))
        return "job-1"


@pytest.mark.usefixtures("small_pages")
async def test_a_long_no_is_answered_with_its_count_and_runs_as_a_task(
    temp_db: Database,
    service: FaceService,
    admin: Viewer,
    written: WorkbenchStore,
    bryn: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(jobs_refuse, "IN_REQUEST_AT_MOST", FACES - 1)
    queue = _Queue()

    answer = await router_answers.reject_named(
        bryn, service=service, queue=cast(JobQueue, queue), viewer=admin
    )

    assert (answer.changed, answer.running, answer.decision_id) == (FACES, True, None)
    assert await _named(temp_db, bryn) == FACES and await _receipts(written) == []
    ((job_type, payload, pressed_by),) = queue.enqueued
    assert (job_type, pressed_by, payload["named"]) == (FACE_REFUSE, admin.id, True)

    task = _Pressed(admin.id, payload)
    await jobs_refuse.refuse(cast(JobContext, task), service=service)

    assert await _named(temp_db, bryn) == 0
    assert task.progress[-1] == 1.0 and len(task.progress) > 2
    assert task.note == f"Marked {FACES} faces as not this person."
    (receipt,) = await _receipts(written)
    assert await IdentifiedRecords(service).reverse(admin, receipt.id, receipt.payload)
    assert await _named(temp_db, bryn) == FACES


async def test_a_short_no_is_done_before_the_press_is_answered(
    temp_db: Database, service: FaceService, admin: Viewer, written: WorkbenchStore, bryn: str
) -> None:
    queue = _Queue()

    answer = await router_answers.reject_named(
        bryn, service=service, queue=cast(JobQueue, queue), viewer=admin
    )

    assert (answer.changed, answer.running) == (FACES, False) and answer.decision_id
    assert queue.enqueued == [] and await _named(temp_db, bryn) == 0


async def test_the_task_leaves_a_face_answered_since_the_press_as_it_was_answered(
    temp_db: Database, service: FaceService, admin: Viewer, written: WorkbenchStore, bryn: str
) -> None:
    reached = [face.track_id for face in await service.standing_to_refuse(admin, bryn, named=True)]
    elina = await make_person(temp_db, "Elina Sorrel")
    await temp_db.execute(
        "UPDATE face_tracks SET person_id = ?, attribution = 'confirmed' WHERE id = ?",
        (elina, reached[0]),
    )

    task = _Pressed(admin.id, {"person_id": bryn, "named": True, "track_ids": reached})
    await jobs_refuse.refuse(cast(JobContext, task), service=service)

    assert await _named(temp_db, bryn) == 0
    kept = await temp_db.fetch_one("SELECT person_id FROM face_tracks WHERE id = ?", (reached[0],))
    assert kept is not None and kept["person_id"] == elina
    (receipt,) = await _receipts(written)
    assert receipt.title == f"You said {FACES - 1} faces are not Bryn Calloway"


@pytest.mark.parametrize(
    ("missing", "reason"),
    [
        ("switch", "switched off"),
        ("user", "nobody to act for"),
        ("person", "nobody to act for"),
        ("faces", "nobody to act for"),
    ],
)
async def test_the_task_leaves_every_face_when_it_has_nobody_to_act_for_or_is_switched_off(
    temp_db: Database,
    service: FaceService,
    preferences: FakePreferences,
    admin: Viewer,
    written: WorkbenchStore,
    bryn: str,
    missing: str,
    reason: str,
) -> None:
    reached = [face.track_id for face in await service.standing_to_refuse(admin, bryn, named=True)]
    preferences.set(face_settings.ENABLED_KEY, missing != "switch")
    task = _Pressed(
        "gone" if missing == "user" else admin.id,
        {
            "person_id": "" if missing == "person" else bryn,
            "named": True,
            "track_ids": None if missing == "faces" else reached,
        },
    )

    with capture_logs() as logs:
        await jobs_refuse.refuse(cast(JobContext, task), service=service)

    skipped = [one for one in logs if one["event"] == "faces.job.skipped"]
    assert [(one["job"], one["reason"]) for one in skipped] == [(FACE_REFUSE, reason)]
    assert len(reached) == FACES == await _named(temp_db, bryn)
    assert (task.note, task.progress) == ("", []) and await _receipts(written) == []
