# SPDX-License-Identifier: AGPL-3.0-or-later
"""A No over one person's whole run of faces goes a page at a time: one write a page with the
receipt in it, so a run cut half way leaves a line whose Undo puts back what it reached."""

from __future__ import annotations

import pytest

# For its side effect: registering the table the receipts are written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Role, Viewer
from sift.kernel.content import Root
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.faces import service_runs
from sift.slices.faces.queue import IdentifiedRecords
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import make_person, many_files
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
    done = await service.reject_named(admin, bryn)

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
        await service.reject_named(admin, bryn)

    assert await _named(temp_db, bryn) == FACES - 2 * PAGE
    (receipt,) = await _receipts(written)
    assert receipt.title == f"You said {2 * PAGE} faces are not Bryn Calloway"
    assert await IdentifiedRecords(service).reverse(admin, receipt.id, receipt.payload)
    assert await _named(temp_db, bryn) == FACES
