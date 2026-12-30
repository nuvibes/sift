# SPDX-License-Identifier: AGPL-3.0-or-later
"""A No over a run keeps each page's faces in a row beside its receipt, so the receipt stays small
however many faces the run reaches, and a receipt written before still reads and undoes whole."""

from __future__ import annotations

import json

import pytest

import sift.slices.workbench.schema  # noqa: F401 (its tables hold the receipts)
from sift.kernel.access import Repository, Viewer
from sift.kernel.access.history import history_of_asset
from sift.kernel.access.history_person import history_of_person
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.workbench import Recorded
from sift.slices.faces.queue import PREVIEW, IdentifiedRecords
from sift.slices.faces.refusing import SHOWN_AT_MOST, RefusalReceipt, refusal_payload
from sift.slices.faces.service import FaceService
from sift.slices.faces.tests.conftest import reject_named
from sift.slices.faces.tests.test_a_no_over_a_run import (  # noqa: F401 (fixtures, by name)
    FACES,
    admin,
    bryn,
    small_pages,
    written,
)
from sift.slices.workbench.store import Decision
from sift.slices.workbench.store import Store as WorkbenchStore

pytestmark = pytest.mark.integration

SAID = "You said {} faces are not Bryn Calloway"


async def _faces(temp_db: Database) -> list[tuple[object, ...]]:
    """Every face as it stands: whose, how, how sure, when and by whom."""
    rows = await temp_db.fetch_all(
        "SELECT id, asset_id, person_id, attribution, confidence, attributed_at, named_by"
        " FROM face_tracks ORDER BY id",
        (),
    )
    return [tuple(row) for row in rows]


async def _of_every_kind(temp_db: Database, person: str) -> None:
    """The run's faces told apart, so one put back as another shows; two are in one file."""
    ids = [str(one[0]) for one in await _faces(temp_db)]
    for at, one in enumerate(ids):
        await temp_db.execute(
            "UPDATE face_tracks SET confidence = ?, attributed_at = ? WHERE id = ?",
            (None if at == 3 else 0.5 + at / 100, None if at == 4 else 1_000 + at, one),
        )
    await temp_db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
        " person_id, attribution, named_by, confidence, created_at, attributed_at)"
        " SELECT ?, asset_id, 5, 9, 1, 1.0, ?, 'confirmed', 'person', 1.0, 0, 77"
        " FROM face_tracks WHERE id = ?",
        (new_id(), person, ids[0]),
    )


async def _receipt(written: WorkbenchStore, receipt_id: str) -> Decision:  # noqa: F811
    receipt = await written.decision(receipt_id)
    assert receipt is not None
    return receipt


def _line(service: FaceService, receipt: Decision) -> str:
    worded = IdentifiedRecords(service).worded(
        Recorded(
            id=receipt.id,
            queue=receipt.queue,
            payload=receipt.payload,
            title=receipt.title,
            detail=receipt.detail,
            decided_at=0,
        )
    )
    assert worded is not None and worded.more == (receipt.detail,)
    return str(worded.said[1])


@pytest.mark.usefixtures("small_pages")
async def test_the_receipt_holds_no_list_that_grows_and_undo_puts_every_face_back_as_it_stood(
    temp_db: Database,
    service: FaceService,
    admin: Viewer,  # noqa: F811
    written: WorkbenchStore,  # noqa: F811
    bryn: str,  # noqa: F811
) -> None:
    await _of_every_kind(temp_db, bryn)
    before = await _faces(temp_db)

    done = await reject_named(service, admin, bryn)

    receipt = await _receipt(written, done.decision_id)
    held = json.loads(receipt.payload)
    lists = {key: len(one) for key, one in held.items() if isinstance(one, list)}
    assert lists == {"shown": SHOWN_AT_MOST} and SHOWN_AT_MOST == PREVIEW < FACES
    assert "track_ids" not in held, "an older Sift would undo only the faces it lists"
    assert _line(service, receipt) == f" said {FACES + 1} faces are not "
    rows = await temp_db.fetch_all("SELECT row FROM undo_rows WHERE receipt_id = ?", (receipt.id,))
    pages = [json.loads(str(row["row"])) for row in rows]
    assert sorted(face["track_id"] for page in pages for face in page.get("faces", ())) == [
        one[0] for one in before
    ]

    assert await IdentifiedRecords(service).reverse(admin, receipt.id, receipt.payload)
    assert await _faces(temp_db) == before
    assert await temp_db.fetch_all("SELECT 1 FROM undo_rows", ()) == []


async def test_a_receipt_written_before_still_reads_and_its_undo_puts_every_face_back(
    temp_db: Database,
    service: FaceService,
    admin: Viewer,  # noqa: F811
    written: WorkbenchStore,  # noqa: F811
    bryn: str,  # noqa: F811
) -> None:
    await _of_every_kind(temp_db, bryn)
    before = await _faces(temp_db)
    standing = await service.standing_to_refuse(admin, bryn, named=True)
    done = await service.refuse_standing(admin, bryn, standing)
    # The whole run in the payload and nothing beside it, as every receipt was.
    older = {**refusal_payload(bryn, standing), "person_id": bryn}
    await temp_db.execute(
        "UPDATE workbench_decisions SET payload = ? WHERE id = ?",
        (json.dumps(older), done.decision_id),
    )
    await temp_db.execute("DELETE FROM undo_rows", ())

    receipt = await _receipt(written, done.decision_id)
    assert _line(service, receipt) == f" said {FACES + 1} faces are not "
    person = await history_of_person(temp_db, admin, bryn)
    assert [one.what for one in person if one.kind == "rejected"] == []
    assert await IdentifiedRecords(service).reverse(admin, receipt.id, receipt.payload)
    assert await _faces(temp_db) == before


@pytest.mark.usefixtures("small_pages")
async def test_the_press_is_one_line_on_the_person_and_on_a_file_with_two_of_the_faces(
    temp_db: Database,
    access: Repository,
    service: FaceService,
    admin: Viewer,  # noqa: F811
    written: WorkbenchStore,  # noqa: F811
    bryn: str,  # noqa: F811
) -> None:
    await _of_every_kind(temp_db, bryn)
    file = str((await _faces(temp_db))[0][1])

    done = await reject_named(service, admin, bryn)

    for thread in (
        await history_of_person(temp_db, admin, bryn),
        await history_of_asset(temp_db, access, admin, file),
    ):
        told = [one for one in thread if one.receipt == done.decision_id or one.kind == "rejected"]
        assert [(one.receipt, one.what) for one in told] == [
            (done.decision_id, SAID.format(FACES + 1))
        ]

    # Taken back, the receipt accounts for no face any more.
    receipt = await _receipt(written, done.decision_id)
    assert await written.mark_reversed(receipt.id)
    person = await history_of_person(temp_db, admin, bryn)
    assert len([one for one in person if one.kind == "rejected"]) == 1


async def test_the_line_draws_a_few_of_the_faces_from_the_receipt(
    temp_db: Database,
    service: FaceService,
    admin: Viewer,  # noqa: F811
    written: WorkbenchStore,  # noqa: F811
    bryn: str,  # noqa: F811
) -> None:
    done = await reject_named(service, admin, bryn)
    receipt = await _receipt(written, done.decision_id)

    drawn = await IdentifiedRecords(service).pictures_of(admin, receipt.payload)

    assert [one.id for one in drawn] == json.loads(receipt.payload)["shown"]
    assert len(drawn) == SHOWN_AT_MOST


async def test_a_receipt_taken_back_during_the_run_is_followed_by_one_for_the_pages_after(
    temp_db: Database,
    service: FaceService,
    admin: Viewer,  # noqa: F811
    written: WorkbenchStore,  # noqa: F811
    bryn: str,  # noqa: F811
) -> None:
    standing = await service.standing_to_refuse(admin, bryn, named=True)
    run = RefusalReceipt(written, admin.id, bryn, "Bryn Calloway", asked=FACES, starters=())
    async with temp_db.write() as connection:
        await run.on_page(connection, standing[:10], ())
    first = run.id
    assert await written.mark_reversed(first)
    for page in (standing[10:14], standing[14:17]):
        async with temp_db.write() as connection:
            await run.on_page(connection, page, ())

    assert run.id != first
    second = await _receipt(written, run.id)
    assert second.title == SAID.format(7) and (await _receipt(written, first)).title == SAID.format(
        10
    )
    assert json.loads(second.payload)["shown"] == [face.track_id for face in standing[10:17]]
    rows = await temp_db.fetch_all(
        "SELECT seq, row FROM undo_rows WHERE receipt_id = ? ORDER BY seq", (run.id,)
    )
    assert [(row["seq"], len(json.loads(row["row"])["faces"])) for row in rows] == [(0, 4), (1, 3)]
