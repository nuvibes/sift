# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking files off a Site: one decision, and an Undo that puts every filing back as it stood."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import changes, ledger
from sift.kernel.access import Effect, ObjectType, Repository
from sift.kernel.access.viewer import Role
from sift.kernel.changes import About, ChangeBus
from sift.kernel.db import Connection, Database
from sift.kernel.ledger import Actor
from sift.kernel.workbench import Recorded
from sift.slices.people import off_sites, service_files
from sift.slices.people.off_sites import GONE_SAID, OffSites
from sift.slices.people.service import PeopleService
from sift.slices.people.tests.conftest import Library, db_path, read, sign_in, write
from sift.slices.people.tests.test_off_files import _Told
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import Actors, World, create_user, hide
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


async def taken_back_first(connection: Connection, receipt: str, **more: Any) -> bool:
    """A page's addition to its receipt, where the press was taken back just before it."""
    await connection.execute(
        "UPDATE workbench_decisions SET reversed_at = 1 WHERE id = ?", (receipt,)
    )
    return await ledger.extend_receipt(connection, receipt, **more)


async def test_a_receipt_taken_back_while_the_press_runs_is_left_and_another_begun(
    temp_db: Database, access: Repository, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_files, "PAGE_FIRST", 2)
    monkeypatch.setattr(service_files, "PAGE_MOST", 2)
    admin = await create_user(temp_db, Role.ADMIN)
    off = OffSites(temp_db, access, recorder=WorkbenchStore(temp_db), touched=_Told())
    files = await some_files(temp_db, 4)
    await PeopleService(temp_db, access).file_under_sites(
        files, ["site"], actor=Actor.user(admin.id)
    )
    site = await temp_db.fetch_one("SELECT id FROM sites WHERE name = 'site'")
    assert site is not None
    monkeypatch.setattr(off_sites, "extend_receipt", taken_back_first)

    done = await off.take_off(admin, str(site["id"]), "site", files)

    assert done.files == files
    kept = await temp_db.fetch_all(
        "SELECT receipt_id, COUNT(*) AS n FROM undo_rows GROUP BY receipt_id"
    )
    assert [int(row["n"]) for row in kept] == [2, 2]
    assert done.decision_id in {str(row["receipt_id"]) for row in kept}


async def test_an_undo_tells_a_guest_the_site_is_restricted_for_and_a_locked_site_moves_nothing(
    temp_db: Database, access: Repository, actors: Actors, world: World
) -> None:
    receipts = WorkbenchStore(temp_db)
    off = OffSites(temp_db, access, recorder=receipts, touched=_Told())
    done = await off.take_off(actors.admin, world.site, "site", [world.solo])
    line = await receipts.decision(done.decision_id)
    assert line is not None
    await hide(temp_db, "site", world.site, actors.admin.id)
    assert await off.reverse(actors.admin, line.id, line.payload) is False
    await temp_db.execute("UPDATE site_user_state SET hidden = 0")

    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.SITE, world.site, actors.guest.id, Effect.RESTRICT)
    bus = ChangeBus()
    changes.listens(bus)
    try:
        guest = bus.subscribe(actors.guest.id)
        guest.take(as_admin=False)
        assert await off.reverse(actors.admin, line.id, line.payload) is True
        assert guest.take(as_admin=False).about == (About.LIBRARY, About.TAKEN)
    finally:
        changes.listens(None)


async def test_the_pictures_and_the_words_of_a_line(
    temp_db: Database, access: Repository, actors: Actors, world: World
) -> None:
    off = OffSites(temp_db, access, recorder=WorkbenchStore(temp_db), touched=_Told())
    payload = json.dumps({"files": [world.solo]})

    assert [one.id for one in await off.pictures_of(actors.admin, payload)] == [world.solo]
    await hide(temp_db, "asset", world.solo, actors.admin.id)
    assert await off.pictures_of(actors.admin, payload) == ()
    assert off.worded(Recorded("a", off.name, "{}", "", "", 0)) is None


async def test_a_site_that_is_gone_has_no_name_to_record(
    temp_db: Database, access: Repository, world: World
) -> None:
    people = PeopleService(temp_db, access)
    assert set(await people._site_names([world.site, "gone"])) == {world.site}
