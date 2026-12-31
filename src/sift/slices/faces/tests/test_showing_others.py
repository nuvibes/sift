# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file a pass filed for somebody while its faces say otherwise: the kept rows are the folder
pass's own veto, a Yes takes the name off, a No keeps it by a person's word, and each is undone
whole."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import cast

import pytest
from structlog.testing import capture_logs

# For its side effect: registering the table the receipts are written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Role, Viewer
from sift.kernel.content import Root
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobContext, JobQueue
from sift.kernel.vocabulary import DISAGREEMENTS_QUEUE
from sift.slices.faces import jobs_refuse, store_showing_others
from sift.slices.faces import settings as face_settings
from sift.slices.faces.evidence import FaceEvidence
from sift.slices.faces.jobs import FACE_FILED_ANSWER
from sift.slices.faces.queue import DisagreementsRecords
from sift.slices.faces.schema_kept import DISAGREEMENTS_NOW
from sift.slices.faces.service import FaceService
from sift.slices.faces.service_showing_others import KEPT_BY_WORD
from sift.slices.faces.store import FiledOff, Store
from sift.slices.faces.tests.conftest import (
    FakePreferences,
    RecordingReindexer,
    make_person,
    many_files,
)
from sift.slices.workbench.store import Decision
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user, hide
from sift.testing.writes import Writes

pytestmark = pytest.mark.integration


class Filed:
    """Bryn Calloway filed by a folder on six files, each with other faces on it."""

    def __init__(self) -> None:
        self.bryn = self.elina = ""
        self.files: dict[str, str] = {}


async def _face(
    database: Database, asset_id: str, person_id: str | None, attribution: str | None
) -> str:
    track = new_id()
    await database.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
        " person_id, attribution, named_by, created_at) VALUES (?, ?, 0, 0, 1, 1.0, ?, ?, ?, 0)",
        (track, asset_id, person_id, attribution, None if attribution is None else "sift"),
    )
    return track


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, Role.ADMIN)


@pytest.fixture
def written(service: FaceService, temp_db: Database) -> WorkbenchStore:
    record = WorkbenchStore(temp_db)
    service._recorder = record
    return record


@pytest.fixture
async def filed(temp_db: Database, store: Store, library: Root) -> Filed:
    made = Filed()
    made.bryn = await make_person(temp_db, "Bryn Calloway")
    made.elina = await make_person(temp_db, "Elina Sorrel")
    keys = ("other", "two_others", "refused", "waits", "hers_too", "asked_as_her", "no_face")
    made.files = dict(zip(keys, await many_files(temp_db, library, len(keys)), strict=True))
    for asset_id in made.files.values():
        await temp_db.execute(
            "INSERT INTO asset_people (asset_id, person_id, source, decided_at)"
            " VALUES (?, ?, 'folder', 7)",
            (asset_id, made.bryn),
        )
    await _face(temp_db, made.files["other"], made.elina, "matched")
    await _face(temp_db, made.files["two_others"], made.elina, "confirmed")
    await _face(temp_db, made.files["two_others"], made.elina, "matched")
    refused = await _face(temp_db, made.files["refused"], None, None)
    await temp_db.execute(
        "INSERT INTO face_rejections (track_id, person_id, created_at) VALUES (?, ?, 0)",
        (refused, made.bryn),
    )
    await _face(temp_db, made.files["waits"], made.elina, "matched")
    await _face(temp_db, made.files["waits"], None, None)
    await _face(temp_db, made.files["hers_too"], made.elina, "matched")
    await _face(temp_db, made.files["hers_too"], made.bryn, "matched")
    await _face(temp_db, made.files["asked_as_her"], made.elina, "matched")
    await _face(temp_db, made.files["asked_as_her"], made.bryn, "suggested")
    return made


async def _receipts(written: WorkbenchStore) -> list[Decision]:
    found, _total = await written.recent(limit=10, offset=0)
    return [one for one in found if one.queue == DISAGREEMENTS_QUEUE]


async def _kept(database: Database) -> set[tuple[str, int]]:
    rows = await database.fetch_all("SELECT asset_id, waits FROM face_disagreements")
    return {(str(row["asset_id"]), int(row["waits"])) for row in rows}


async def test_the_kept_rows_are_the_folder_passs_veto_and_say_which_wait(
    temp_db: Database, store: Store, service: FaceService, filed: Filed
) -> None:
    kept = await _kept(temp_db)

    assert kept == {
        (filed.files["other"], 0),
        (filed.files["two_others"], 0),
        (filed.files["refused"], 1),
        (filed.files["waits"], 1),
    }
    evidence = FaceEvidence(
        temp_db,
        preferences=object(),
        store=store,
        teacher=service,
        queue=None,  # type: ignore[arg-type]
    )
    vetoed = await evidence.contradicting(filed.bryn, list(filed.files.values()))
    assert {asset_id for asset_id, _waits in kept} == vetoed
    fresh = {
        (str(row[0]), int(row[3]))
        # nosemgrep: sift-no-string-built-sql
        for row in await temp_db.fetch_all(DISAGREEMENTS_NOW)
    }
    assert fresh == kept


async def test_a_name_given_to_the_last_face_ends_the_wait(
    temp_db: Database, store: Store, filed: Filed
) -> None:
    await temp_db.execute(
        "UPDATE face_tracks SET person_id = ?, attribution = 'confirmed', named_by = 'person'"
        " WHERE asset_id = ? AND person_id IS NULL",
        (filed.elina, filed.files["waits"]),
    )

    assert (filed.files["waits"], 0) in await _kept(temp_db)


async def test_a_yes_takes_the_name_off_the_asked_files_and_its_undo_puts_it_back(
    temp_db: Database,
    service: FaceService,
    filed: Filed,
    admin: Viewer,
    written: WorkbenchStore,
) -> None:
    listed = await service.showing_others(admin)
    assert {(one.asset_id, one.waits) for one in listed} == await _kept(temp_db) != set()

    done = await service.take_off_showing_others(admin, filed.bryn, list(filed.files.values()))

    assert done.changed == 2
    on = await temp_db.fetch_all(
        "SELECT asset_id FROM asset_people WHERE person_id = ?", (filed.bryn,)
    )
    gone = {filed.files["other"], filed.files["two_others"]}
    assert {str(row["asset_id"]) for row in on} == set(filed.files.values()) - gone
    assert {asset_id for asset_id, _waits in await _kept(temp_db)} == {
        filed.files["refused"],
        filed.files["waits"],
    }
    (receipt,) = await _receipts(written)
    assert receipt.id == done.decision_id
    assert receipt.title == "You removed Bryn Calloway from 2 files"

    assert await DisagreementsRecords(service).reverse(admin, receipt.id, receipt.payload)
    back = await temp_db.fetch_all(
        "SELECT source, decided_at FROM asset_people WHERE person_id = ? AND asset_id = ?",
        (filed.bryn, filed.files["other"]),
    )
    assert [(str(row["source"]), int(row["decided_at"])) for row in back] == [("folder", 7)]
    assert len(await _kept(temp_db)) == 4


async def test_a_no_keeps_the_name_by_a_persons_word_and_its_undo_gives_it_back(
    temp_db: Database,
    service: FaceService,
    filed: Filed,
    admin: Viewer,
    written: WorkbenchStore,
) -> None:
    done = await service.keep_showing_others(admin, filed.bryn, [filed.files["other"]])

    assert done.changed == 1
    row = await temp_db.fetch_one(
        "SELECT source FROM asset_people WHERE person_id = ? AND asset_id = ?",
        (filed.bryn, filed.files["other"]),
    )
    assert row is not None and row["source"] is None
    assert filed.files["other"] not in {asset_id for asset_id, _waits in await _kept(temp_db)}
    (receipt,) = await _receipts(written)
    assert receipt.title == "You kept Bryn Calloway on 1 file"
    assert json.loads(receipt.payload)["act"] == KEPT_BY_WORD

    assert await DisagreementsRecords(service).reverse(admin, receipt.id, receipt.payload)
    again = await temp_db.fetch_one(
        "SELECT source, decided_at FROM asset_people WHERE person_id = ? AND asset_id = ?",
        (filed.bryn, filed.files["other"]),
    )
    assert again is not None and (again["source"], again["decided_at"]) == ("folder", 7)
    assert (filed.files["other"], 0) in await _kept(temp_db)


async def test_a_press_reaches_no_file_that_waits_and_none_outside_the_rows(
    service: FaceService, filed: Filed, admin: Viewer, written: WorkbenchStore
) -> None:
    outside = [filed.files["waits"], filed.files["hers_too"], filed.files["no_face"], "nothing"]

    assert (await service.take_off_showing_others(admin, filed.bryn, outside)).changed == 0
    assert (await service.keep_showing_others(admin, filed.bryn, outside)).changed == 0
    assert (await service.take_off_showing_others(admin, "nobody", outside)).changed == 0


async def test_a_guest_is_told_of_no_file_they_may_not_see(
    temp_db: Database, service: FaceService, filed: Filed
) -> None:
    guest = await create_user(temp_db, Role.GUEST)

    assert await service.showing_others(guest) == []


async def test_a_hidden_file_is_neither_listed_nor_reached(
    temp_db: Database, service: FaceService, filed: Filed, admin: Viewer, written: WorkbenchStore
) -> None:
    await hide(temp_db, "asset", filed.files["other"], admin.id)

    listed = {one.asset_id for one in await service.showing_others(admin)}
    assert filed.files["other"] not in listed and filed.files["two_others"] in listed
    done = await service.take_off_showing_others(admin, filed.bryn, list(filed.files.values()))
    assert done.changed == 1
    assert await temp_db.fetch_one(
        "SELECT 1 FROM asset_people WHERE person_id = ? AND asset_id = ?",
        (filed.bryn, filed.files["other"]),
    )


class _Pressed:
    """A task as its handler sees it."""

    def __init__(self, user_id: str, payload: dict[str, object]) -> None:
        self.pressed_by = user_id
        self.payload = payload
        self.note = ""

    async def set_progress(self, _done: float) -> None:
        return None

    async def set_note(self, said: str) -> None:
        self.note = said


async def test_a_long_answer_run_as_a_task_is_the_same_yes_with_its_receipt(
    temp_db: Database, service: FaceService, filed: Filed, admin: Viewer, written: WorkbenchStore
) -> None:
    task = _Pressed(
        admin.id,
        {"person_id": filed.bryn, "keep": False, "asset_ids": list(filed.files.values())},
    )

    await jobs_refuse.answer_filed(cast(JobContext, task), service=service)

    assert task.note == "Removed the Person from 2 files."
    (receipt,) = await _receipts(written)
    assert receipt.title == "You removed Bryn Calloway from 2 files"
    assert await DisagreementsRecords(service).reverse(admin, receipt.id, receipt.payload)
    assert len(await _kept(temp_db)) == 4


class _Queue:
    def __init__(self) -> None:
        self.enqueued: list[tuple[str, dict[str, object], str | None]] = []

    async def enqueue(
        self, job_type: str, payload: dict[str, object], *, requested_by: str | None = None
    ) -> str:
        self.enqueued.append((job_type, payload, requested_by))
        return "job-1"


def _evidence(
    database: Database, store: Store, service: FaceService, queue: _Queue
) -> FaceEvidence:
    return FaceEvidence(
        database,
        preferences=object(),
        store=store,
        teacher=service,
        queue=cast(JobQueue, queue),
    )


async def _source(database: Database, person_id: str, asset_id: str) -> tuple[object, object]:
    row = await database.fetch_one(
        "SELECT source, decided_at FROM asset_people WHERE person_id = ? AND asset_id = ?",
        (person_id, asset_id),
    )
    assert row is not None
    return row["source"], row["decided_at"]


async def _filed_by_hand(database: Database, person_id: str, asset_id: str) -> None:
    await database.execute(
        "UPDATE asset_people SET source = NULL, decided_at = 9 WHERE person_id = ? AND asset_id = ?",
        (person_id, asset_id),
    )


async def test_an_answer_from_folders_is_the_same_answer_with_its_receipt(
    temp_db: Database,
    store: Store,
    service: FaceService,
    filed: Filed,
    admin: Viewer,
    written: WorkbenchStore,
) -> None:
    evidence = _evidence(temp_db, store, service, _Queue())

    off = await evidence.take_off_showing_others(admin, filed.bryn, [filed.files["other"]])
    kept = await evidence.keep_showing_others(admin, filed.bryn, [filed.files["two_others"]])

    assert (off.changed, kept.changed, off.running, kept.running) == (1, 1, False, False)
    assert {one.id: one.title for one in await _receipts(written)} == {
        off.decision_id: "You removed Bryn Calloway from 1 file",
        kept.decision_id: "You kept Bryn Calloway on 1 file",
    }


async def test_a_long_no_from_folders_is_queued_and_its_task_keeps_the_files(
    temp_db: Database,
    store: Store,
    service: FaceService,
    filed: Filed,
    admin: Viewer,
    written: WorkbenchStore,
) -> None:
    queue = _Queue()
    asked = [filed.files["other"], filed.files["two_others"]]

    await _evidence(temp_db, store, service, queue).start_showing_others(
        admin, filed.bryn, asked, keep=True
    )

    ((job_type, payload, pressed_by),) = queue.enqueued
    assert (job_type, pressed_by) == (FACE_FILED_ANSWER, admin.id)
    assert await _receipts(written) == [] and len(await _kept(temp_db)) == 4

    task = _Pressed(admin.id, payload)
    await jobs_refuse.answer_filed(cast(JobContext, task), service=service)

    assert task.note == "Kept the Person on 2 files."
    assert [(await _source(temp_db, filed.bryn, one))[0] for one in asked] == [None, None]
    (receipt,) = await _receipts(written)
    assert receipt.title == "You kept Bryn Calloway on 2 files"


async def test_with_recognition_off_nothing_is_listed_and_a_waiting_task_does_nothing(
    temp_db: Database,
    service: FaceService,
    preferences: FakePreferences,
    filed: Filed,
    admin: Viewer,
    written: WorkbenchStore,
) -> None:
    preferences.set(face_settings.ENABLED_KEY, False)
    task = _Pressed(admin.id, {"person_id": filed.bryn, "asset_ids": list(filed.files.values())})

    assert await service.showing_others(admin) == []
    with capture_logs() as logs:
        await jobs_refuse.answer_filed(cast(JobContext, task), service=service)

    assert [one["reason"] for one in logs if one["event"] == "faces.job.skipped"] == [
        "switched off"
    ]
    assert task.note == "" and len(await _kept(temp_db)) == 4 and await _receipts(written) == []


@pytest.mark.parametrize("missing", ["user", "person", "files"])
async def test_a_task_naming_nobody_or_nothing_leaves_every_file(
    temp_db: Database,
    service: FaceService,
    filed: Filed,
    admin: Viewer,
    written: WorkbenchStore,
    missing: str,
) -> None:
    payload: dict[str, object] = {
        "person_id": "" if missing == "person" else filed.bryn,
        "asset_ids": None if missing == "files" else list(filed.files.values()),
    }
    task = _Pressed("gone" if missing == "user" else admin.id, payload)

    with capture_logs() as logs:
        await jobs_refuse.answer_filed(cast(JobContext, task), service=service)

    assert [one["reason"] for one in logs if one["event"] == "faces.job.skipped"] == [
        "nobody to act for"
    ]
    assert task.note == "" and len(await _kept(temp_db)) == 4 and await _receipts(written) == []


async def test_without_a_record_the_answer_still_lands_and_names_no_receipt(
    temp_db: Database, service: FaceService, filed: Filed, admin: Viewer
) -> None:
    service._recorder = None

    done = await service.keep_showing_others(admin, filed.bryn, [filed.files["other"]])

    assert (done.changed, done.decision_id) == (1, "")
    assert (await _source(temp_db, filed.bryn, filed.files["other"]))[0] is None


@pytest.mark.parametrize("keep", [False, True])
async def test_a_file_filed_by_hand_as_the_press_lands_is_left_and_no_receipt_is_written(
    temp_db: Database,
    store: Store,
    service: FaceService,
    reindexer: RecordingReindexer,
    filed: Filed,
    admin: Viewer,
    written: WorkbenchStore,
    monkeypatch: pytest.MonkeyPatch,
    keep: bool,
) -> None:
    asset_id = filed.files["other"]
    name_of = store.person_name

    async def filed_meanwhile(person_id: str) -> str | None:
        await _filed_by_hand(temp_db, filed.bryn, asset_id)
        return await name_of(person_id)

    # Read between the question's rows and the write.
    monkeypatch.setattr(store, "person_name", filed_meanwhile)
    answer = service.keep_showing_others if keep else service.take_off_showing_others

    done = await answer(admin, filed.bryn, [asset_id])

    assert (done.changed, done.decision_id) == (0, "")
    assert await _source(temp_db, filed.bryn, asset_id) == (None, 9)
    assert await _receipts(written) == [] and reindexer.bulk_calls == []


async def test_a_no_over_several_pages_is_one_receipt_and_its_undo_pages_too(
    temp_db: Database,
    service: FaceService,
    filed: Filed,
    admin: Viewer,
    written: WorkbenchStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(store_showing_others, "FILED_FIRST", 1)
    asked = [filed.files["other"], filed.files["two_others"]]
    writes = Writes(temp_db, monkeypatch)

    done = await service.keep_showing_others(admin, filed.bryn, asked)

    assert (done.changed, writes.opened) == (2, 2)
    (receipt,) = await _receipts(written)
    assert (receipt.id, receipt.title) == (done.decision_id, "You kept Bryn Calloway on 2 files")

    writes.opened = 0
    assert await DisagreementsRecords(service).reverse(admin, receipt.id, receipt.payload)
    assert writes.opened == 2
    assert [await _source(temp_db, filed.bryn, one) for one in asked] == [("folder", 7)] * 2


async def test_a_kept_name_is_answered_as_it_was_and_a_hand_filed_one_is_left(
    temp_db: Database, store: Store, filed: Filed
) -> None:
    by_hand, by_pass = filed.files["other"], filed.files["two_others"]
    await _filed_by_hand(temp_db, filed.bryn, by_hand)

    noted: list[list[str]] = []

    async def receipt(
        _connection: Connection, _so_far: Sequence[FiledOff], page: Sequence[FiledOff]
    ) -> None:
        noted.append([row.asset_id for row in page])

    kept = await store.keep_filed_by_word(filed.bryn, [by_hand, by_pass], receipt=receipt, now=11)

    assert kept == [FiledOff(asset_id=by_pass, source="folder", decided_at=7, box_id=None)]
    assert noted == [[by_pass]]
    assert await _source(temp_db, filed.bryn, by_hand) == (None, 9)
    assert await _source(temp_db, filed.bryn, by_pass) == (None, 11)


async def test_an_undo_of_a_no_leaves_a_file_answered_again_since(
    temp_db: Database,
    service: FaceService,
    filed: Filed,
    admin: Viewer,
    written: WorkbenchStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked = [filed.files["other"], filed.files["two_others"]]
    await service.keep_showing_others(admin, filed.bryn, asked)
    (receipt,) = await _receipts(written)
    again = "UPDATE asset_people SET source = 'filename', decided_at = 9 WHERE asset_id = ?"
    await temp_db.execute(again, (asked[0],))
    told: list[object] = []
    monkeypatch.setattr(
        store_showing_others, "announce", lambda _audience, about: told.append(about)
    )
    undo = DisagreementsRecords(service)

    assert await undo.reverse(admin, receipt.id, receipt.payload)
    now = [await _source(temp_db, filed.bryn, one) for one in asked]
    assert now == [("filename", 9), ("folder", 7)] and len(told) == 1

    assert not await undo.reverse(admin, receipt.id, receipt.payload)
    assert [await _source(temp_db, filed.bryn, one) for one in asked] == now and len(told) == 1


async def test_a_read_about_one_person_holds_no_file_of_another(
    temp_db: Database,
    store: Store,
    service: FaceService,
    filed: Filed,
    admin: Viewer,
    written: WorkbenchStore,
) -> None:
    hers = filed.files["no_face"]
    for asset_id in (hers, filed.files["other"]):
        await temp_db.execute(
            "INSERT INTO asset_people (asset_id, person_id, source, decided_at)"
            " VALUES (?, ?, 'folder', 7)",
            (asset_id, filed.elina),
        )
    await _face(temp_db, hers, filed.bryn, "matched")

    of_bryn = await store.showing_others(admin.id, person_id=filed.bryn)
    of_elina = await store.showing_others(admin.id, person_id=filed.elina)

    assert {(one.person_id, one.asset_id) for one in of_elina} == {(filed.elina, hers)}
    assert {one.person_id for one in of_bryn} == {filed.bryn}
    assert {one.asset_id for one in of_bryn} == {
        filed.files[key] for key in ("other", "two_others", "refused", "waits")
    }
    # Bryn's file, where Elina is filed with her own face on it: a Yes about her leaves it.
    done = await service.take_off_showing_others(admin, filed.elina, list(filed.files.values()))
    assert done.changed == 1
    assert (await _source(temp_db, filed.elina, filed.files["other"]))[0] == "folder"
    assert (await _source(temp_db, filed.bryn, hers))[0] == "folder"
