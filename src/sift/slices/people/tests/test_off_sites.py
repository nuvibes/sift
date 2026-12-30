# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking files off a Site: one decision, and an Undo that puts every filing back as it stood."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Repository
from sift.kernel.access.viewer import Role
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.people import service_files
from sift.slices.people.off_sites import GONE_SAID, OffSites
from sift.slices.people.service import PeopleService
from sift.slices.people.tests.conftest import Library, db_path, read, sign_in, write
from sift.slices.people.tests.test_off_files import _Told
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user
from sift.testing.writes import some_files

pytestmark = [pytest.mark.integration]

_FILINGS = "SELECT * FROM asset_usernames ORDER BY asset_id, username_id"


def _filed(client: TestClient, files: list[str], name: str = "dunes") -> str:
    site = str(client.post("/api/sites", json={"name": name}).json()["id"])
    client.post("/api/assets/sites", json={"asset_ids": files, "site_ids": [site]})
    write(db_path(client), [("UPDATE asset_usernames SET source = 'folder', decided_at = 4", ())])
    return site


def _off(client: TestClient, files: list[str], *sites: str) -> dict[str, object]:
    asked = {"asset_ids": files, "site_ids": list(sites), "add": False}
    answer = client.post("/api/assets/sites", json=asked)
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _undo(client: TestClient, receipt: str) -> dict[str, object]:
    answer = client.post(f"/api/workbench/decisions/{receipt}/undo", json={})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _receipts(done: dict[str, object]) -> list[str]:
    receipts = done["decision_ids"]
    assert isinstance(receipts, list)
    return receipts


def _lines(client: TestClient, path: str) -> list[dict[str, object]]:
    items = client.get(f"/api/{path}/history").json()["items"]
    return [one for one in items if "removed" in str(one["what"])]


def test_undo_puts_every_filing_back_as_it_stood(client: TestClient, library: Library) -> None:
    sign_in(client)
    files = [library.shared, library.private]
    dunes, marram = _filed(client, files), _filed(client, files, "marram")
    before = read(db_path(client), _FILINGS)
    assert len(before) == 4

    done = _off(client, files, dunes, marram)

    assert done["changed"] == 2
    first, second = _receipts(done)
    assert read(db_path(client), _FILINGS) == []
    assert _undo(client, second)["undone"] is True
    assert {row["asset_id"] for row in read(db_path(client), _FILINGS)} == set(files)
    assert _undo(client, first)["undone"] is True
    assert read(db_path(client), _FILINGS) == before
    assert read(db_path(client), "SELECT 1 FROM undo_rows") == []


def test_one_file_is_one_line_on_its_page_and_on_the_sites(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    site = _filed(client, [library.shared])
    [receipt] = _receipts(_off(client, [library.shared], site))

    for page in (f"assets/{library.shared}", f"sites/{site}"):
        [line] = _lines(client, page)
        assert line["what"] == "You removed shared.mp4 from the Site dunes"
        assert line["undo"] == {"kind": "decision", "id": receipt}
    assert _undo(client, receipt)["undone"] is True
    said = [(one["kind"], one["reversed"]) for one in _lines(client, f"sites/{site}")]
    assert sorted(said) == [("decided", True), ("undone", False)]


def test_a_file_that_was_not_on_the_site_leaves_no_line(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    site = _filed(client, [library.shared])

    nothing = _off(client, [library.private], site)
    assert (nothing["changed"], nothing["decision_ids"]) == (0, [])
    done = _off(client, [library.shared, library.private], site)
    assert done["changed"] == 1
    [receipt] = _receipts(done)
    assert read(
        db_path(client),
        "SELECT kind, subject_id FROM workbench_decision_subjects WHERE decision_id = ?"
        " AND kind = 'asset'",
        (receipt,),
    ) == [{"kind": "asset", "subject_id": library.shared}]


def test_a_filing_made_again_since_is_left_and_one_whose_file_went_is_passed_over(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    site = _filed(client, [library.shared, library.private])
    [receipt] = _receipts(_off(client, [library.shared, library.private], site))
    client.post("/api/assets/sites", json={"asset_ids": [library.shared], "site_ids": [site]})
    again = read(db_path(client), _FILINGS)
    write(db_path(client), [("DELETE FROM assets WHERE id = ?", (library.private,))])

    assert _undo(client, receipt)["undone"] is False
    assert read(db_path(client), _FILINGS) == again


def test_an_undo_after_the_site_was_deleted_says_why(client: TestClient, library: Library) -> None:
    sign_in(client)
    site = _filed(client, [library.shared])
    [receipt] = _receipts(_off(client, [library.shared], site))
    assert client.delete(f"/api/sites/{site}").status_code < 300

    answer = _undo(client, receipt)
    assert answer["undone"] is False
    assert GONE_SAID in str(answer)


async def test_pages_of_one_press_share_a_receipt_until_it_is_taken_back(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_files, "PAGE_FIRST", 2)
    monkeypatch.setattr(service_files, "PAGE_MOST", 2)
    admin = await create_user(temp_db, Role.ADMIN)
    ledger, told = WorkbenchStore(temp_db), _Told()
    off = OffSites(temp_db, access, recorder=ledger, touched=told)
    people = PeopleService(temp_db, access)
    site = await people.create_site(admin, "dunes")
    files = await some_files(temp_db, 7)
    await people.file_under_sites(files, ["dunes"], actor=Actor.user(admin.id))

    first = await off.take_off(admin, site.id, "dunes", files[:3], longer=True)
    second = await off.take_off(
        admin, site.id, "dunes", files[3:5], longer=True, receipt=first.decision_id
    )
    assert second.decision_id == first.decision_id
    receipt = await ledger.decision(first.decision_id)
    assert receipt is not None
    assert receipt.title == "You removed the selected files from the Site dunes"
    assert await off.reverse(admin, receipt.id, receipt.payload) is True
    assert await ledger.mark_reversed(receipt.id)
    assert sorted(told.files) == sorted(files[:5])

    third = await off.take_off(
        admin, site.id, "dunes", files[5:], longer=True, receipt=first.decision_id
    )
    assert third.decision_id not in ("", first.decision_id)
    on = await temp_db.fetch_all("SELECT asset_id FROM asset_usernames")
    assert {str(row["asset_id"]) for row in on} == set(files[:5])
