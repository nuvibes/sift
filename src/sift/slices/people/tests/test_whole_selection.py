# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything a wall matches, put on a person or a Site and taken off again: one task each way,
one line in History however many pages it took, and an Undo of a removal that puts back every file."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Repository
from sift.kernel.db import Database
from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.ledger import Actor
from sift.kernel.selections import store
from sift.kernel.selections.store import GONE
from sift.slices.people import off_files
from sift.slices.people.service import PeopleService
from sift.slices.people.tests.conftest import (
    Library,
    assign,
    db_path,
    make_person,
    read,
    sign_in,
    write,
)
from sift.slices.people.tests.test_off_files import (
    ADA,
    _built,
    _face,
    _standing,
    _third,
    _Told,
    _undo,
)
from sift.testing.eventually import until_here
from sift.testing.whole_selection import carry_out_a_page, select_everything
from sift.testing.writes import some_files

pytestmark = [pytest.mark.integration]

NEVER_EXISTED = "01HX0000000000000000000099"


@pytest.fixture(autouse=True)
def a_file_a_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "PAGE_FILES", 1)


def _press(client: TestClient, path: str, selected: str, **body: object) -> dict[str, Any]:
    """The task of one press on a whole selection, once it has ended."""
    answer = client.post(path, json={"selection": {"id": selected}, **body})
    assert answer.status_code == 200, answer.text
    said = answer.json()
    assert (said["changed"], said["skipped"], said["only"]) == (0, 0, None)

    def ended() -> dict[str, Any] | None:
        task = client.get(f"/api/selections/{selected}").json()["task"]
        assert task["job_id"] == said["job_id"]
        return dict(task) if task["state"] in ("done", "failed") else None

    return until_here(ended, "the task ends")


def _acts(client: TestClient, thing: str) -> list[tuple[object, object]]:
    rows = read(
        db_path(client),
        "SELECT verb, touched FROM workbench_decisions WHERE queue = 'ledger' AND object_id = ?"
        " AND verb IN ('linked', 'unlinked', 'filed') ORDER BY id",
        (thing,),
    )
    return [(row["verb"], row["touched"]) for row in rows]


def _receipts(client: TestClient) -> list[dict[str, Any]]:
    return read(
        db_path(client),
        "SELECT id FROM workbench_decisions WHERE queue = 'people_off_files' ORDER BY id",
        (),
    )


def test_a_person_is_put_on_everything_by_one_task_and_one_line(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    assign(client, [library.shared], [ada])
    selected = select_everything(client)

    done = _press(client, "/api/assets/people", selected, person_ids=[ada])

    assert done["title"] == "Add Ada Lovelace to 2 files"
    assert done["note"] == "Added Ada Lovelace to 1 file. 1 file was already up to date."
    on = read(db_path(client), "SELECT asset_id FROM asset_people WHERE person_id = ?", (ada,))
    assert {row["asset_id"] for row in on} == {library.shared, library.private}
    assert _acts(client, ada) == [("linked", 1), ("linked", 1)]
    # The word index is told once the pages are done, so a search for the name finds both.
    found = client.get("/api/assets", params={"q": "Lovelace"}).json()["items"]
    assert {one["id"] for one in found} == {library.shared, library.private}


def test_the_undo_of_a_person_put_on_everything_takes_every_page_back(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    _press(client, "/api/assets/people", select_everything(client), person_ids=[ada])

    # A file a page, and one line for them.
    line = client.get("/api/ledger").json()["items"][0]
    assert "".join(one["text"] for one in line["pieces"]) == "You named Ada Lovelace in 2 files"
    assert _undo(client, line["id"])
    assert read(db_path(client), "SELECT 1 FROM asset_people") == []


def test_a_person_taken_off_everything_goes_back_on_every_file_by_one_undo(
    client: TestClient, library: Library
) -> None:
    """Two files she is on, one of them by a face, and one she never was on: a page each."""
    sign_in(client)
    ada = make_person(client, ADA)
    third = _third(client, library)
    _face(client, library.private, ada)
    assign(client, [library.shared, library.private], [ada])
    before = _standing(client)
    selected = select_everything(client)

    done = _press(client, "/api/assets/people", selected, person_ids=[ada], add=False)

    assert done["title"] == "Remove Ada Lovelace from 3 files"
    assert done["note"] == "Removed Ada Lovelace from 2 files. 1 file was already up to date."
    gone = _standing(client)
    assert gone["asset_people"] == [] and gone["face_tracks"][0]["person_id"] is None
    # A file she was never on says nothing about her afterwards.
    assert third not in {row["asset_id"] for row in gone["asset_person_refusals"]}
    [receipt] = _receipts(client)
    line = client.get("/api/ledger").json()["items"][0]
    assert "".join(one["text"] for one in line["pieces"]) == (
        "You removed Ada Lovelace from 2 files"
    )
    assert _undo(client, receipt["id"])
    assert _standing(client) == before


def test_each_of_two_people_has_a_line_and_an_undo_of_their_own(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    people = [make_person(client, name) for name in (ADA, "Bryn Calloway")]
    assign(client, [library.shared, library.private], people)
    before = _standing(client)
    selected = select_everything(client)

    done = _press(client, "/api/assets/people", selected, person_ids=people, add=False)

    assert (done["title"], done["note"]) == (
        "Remove 2 People from 2 files",
        "Removed 2 People from 2 files.",
    )
    receipts = _receipts(client)
    assert len(receipts) == 2
    assert all(_undo(client, one["id"]) for one in receipts)
    assert _standing(client) == before


async def test_a_stop_between_two_pages_leaves_one_receipt_that_puts_everything_back(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second page is another day's, by another run: what it is handed is the receipt."""
    off, ledger, admin, ada = await _built(temp_db, access, _Told())
    files = await some_files(temp_db, 5)
    await PeopleService(temp_db, access).assign(files, [ada], actor=Actor.user(admin.id))
    hand = SimpleNamespace(now=1_700_000_000, monotonic=time.monotonic)
    hand.time = lambda: hand.now
    monkeypatch.setattr(off_files, "time", hand)

    first = await off.take_off_next(admin, ada, ADA, files[:3])
    hand.now += 90_000
    second = await off.take_off_next(admin, ada, ADA, files[3:], receipt=first.decision_id)

    assert second.decision_id == first.decision_id
    assert (first.files, second.files) == (files[:3], files[3:])
    receipt = await ledger.decision(first.decision_id)
    assert receipt is not None and json.loads(receipt.payload)["files"] == files
    assert await off.reverse(admin, receipt.id, receipt.payload) is True
    on = await temp_db.fetch_all("SELECT asset_id FROM asset_people")
    assert {str(row["asset_id"]) for row in on} == set(files)
    assert await temp_db.fetch_all("SELECT 1 FROM asset_person_refusals") == []


async def test_a_receipt_taken_back_between_two_pages_is_left_and_another_begun(
    temp_db: Database, access: Repository
) -> None:
    off, ledger, admin, ada = await _built(temp_db, access, _Told())
    files = await some_files(temp_db, 4)
    await PeopleService(temp_db, access).assign(files, [ada], actor=Actor.user(admin.id))
    first = await off.take_off_next(admin, ada, ADA, files[:3])
    assert await ledger.mark_reversed(first.decision_id)

    second = await off.take_off_next(admin, ada, ADA, files[3:], receipt=first.decision_id)

    assert second.decision_id not in ("", first.decision_id)
    receipt = await ledger.decision(second.decision_id)
    assert receipt is not None and json.loads(receipt.payload)["files"] == files[3:]
    assert await off.reverse(admin, receipt.id, receipt.payload) is True
    on = await temp_db.fetch_all("SELECT asset_id FROM asset_people")
    assert [str(row["asset_id"]) for row in on] == files[3:]


def test_everything_is_filed_under_a_site_and_taken_off_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    site = client.post("/api/sites", json={"name": "dunes"}).json()["id"]
    client.post("/api/assets/sites", json={"asset_ids": [library.shared], "site_ids": [site]})
    selected = select_everything(client)

    put = _press(client, "/api/assets/sites", selected, site_ids=[site])
    under = read(db_path(client), "SELECT asset_id FROM asset_usernames")
    took = _press(client, "/api/assets/sites", selected, site_ids=[site], add=False)
    again = _press(client, "/api/assets/sites", selected, site_ids=[site], add=False)

    assert put["title"] == "Add to the Site dunes: 2 files"
    assert put["note"] == "Added to the Site dunes: 1 file. 1 file was already up to date."
    assert {row["asset_id"] for row in under} == {library.shared, library.private}
    assert took["title"] == "Remove from the Site dunes: 2 files"
    assert took["note"] == "Removed from the Site dunes: 2 files."
    assert again["note"] == "No files changed. 2 files were already up to date."
    assert read(db_path(client), "SELECT asset_id FROM asset_usernames") == []
    assert _acts(client, site) == [("filed", 1), ("filed", 1)]
    [line] = [
        one
        for one in client.get(f"/api/sites/{site}/history").json()["items"]
        if "removed" in one["what"]
    ]
    assert line["what"] == "You removed 2 files from the Site dunes"
    undone = client.post(f"/api/workbench/decisions/{line['undo']['id']}/undo", json={}).json()
    assert undone["undone"] is True
    assert len(read(db_path(client), "SELECT asset_id FROM asset_usernames")) == 2


def test_a_file_gone_since_the_selection_is_left_out(client: TestClient, library: Library) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    selected = select_everything(client)
    write(db_path(client), [("DELETE FROM assets WHERE id = ?", (library.private,))])

    done = _press(client, "/api/assets/people", selected, person_ids=[ada])

    assert done["note"] == (
        "Added Ada Lovelace to 1 file. Sift couldn't open 1 file, so it didn't change it."
    )


def test_a_press_that_cannot_be_is_refused_before_anything_is_queued(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    selected = select_everything(client)
    whole = {"selection": {"id": selected}}
    people, sites = "/api/assets/people", "/api/assets/sites"
    for path, body, status in (
        (people, {**whole, "person_ids": [ada, NEVER_EXISTED]}, 404),
        (sites, {**whole, "site_ids": [NEVER_EXISTED]}, 404),
        (people, {**whole, "asset_ids": [library.shared], "person_ids": [ada]}, 422),
        (sites, {"site_ids": [NEVER_EXISTED]}, 422),
    ):
        assert client.post(path, json=body).status_code == status
    assert client.get(f"/api/selections/{selected}").json()["task"] is None

    sign_in(client, who="two")
    theirs = client.post(people, json={**whole, "person_ids": [ada]})
    assert (theirs.status_code, theirs.json()["detail"]) == (404, GONE)
    sign_in(client, "guest")
    assert client.post(people, json={**whole, "person_ids": [ada]}).status_code == 403


@pytest.mark.parametrize(
    ("action", "asked", "said"),
    [
        ("people", "person_ids", "Sift couldn't find that Person. They may have been deleted."),
        ("sites", "site_ids", "Sift couldn't find that Site. It may have been deleted."),
    ],
)
def test_one_deleted_meanwhile_ends_the_task_in_its_own_words(
    client: TestClient, library: Library, action: str, asked: str, said: str
) -> None:
    admin = sign_in(client)
    with pytest.raises(JobFailedPermanently, match=said):
        carry_out_a_page(
            client, action, admin, [library.shared], **{asked: [NEVER_EXISTED], "add": True}
        )
