# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person put on files by hand is one line in History with an Undo: it takes off the files that
press put on and no other, and lets go of a person the press created."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Repository
from sift.kernel.access.made_person import files_put_on, press_putting_on
from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.kernel.reach import VAULT_LOCKED, VAULT_LOCKED_MANY
from sift.kernel.vocabulary import PEOPLE_ON_FILES_QUEUE
from sift.kernel.workbench import Recorded, Reversal
from sift.slices.people import service_files
from sift.slices.people.on_files import OnFiles
from sift.slices.people.service import PeopleService
from sift.slices.people.tests.conftest import (
    NEVER_EXISTED,
    Library,
    assign,
    db_path,
    make_person,
    read,
    share,
    sign_in,
    write,
)
from sift.slices.people.tests.test_off_files import _face, _third
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import World, create_user, hide
from sift.testing.writes import some_files

pytestmark = [pytest.mark.integration]

ADA = "Ada Lovelace"
BRYN = "Bryn Calloway"
REMOVED_TOO = f"{ADA} is removed too, because nothing else was filed for {ADA}"


def _put(client: TestClient, files: list[str], *people: str, **more: object) -> dict[str, Any]:
    answer = client.post(
        "/api/assets/people", json={"asset_ids": files, "person_ids": list(people), **more}
    )
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _undo(client: TestClient, receipt: str) -> dict[str, Any]:
    answer = client.post(f"/api/workbench/decisions/{receipt}/undo", json={})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _on(client: TestClient, person: str) -> set[object]:
    rows = read(db_path(client), "SELECT asset_id FROM asset_people WHERE person_id = ?", (person,))
    return {row["asset_id"] for row in rows}


def _people(client: TestClient) -> list[object]:
    return [row["name"] for row in read(db_path(client), "SELECT name FROM people ORDER BY name")]


def _line(client: TestClient) -> tuple[str, dict[str, Any]]:
    line = client.get("/api/ledger").json()["items"][0]
    return "".join(one["text"] for one in line["pieces"]), line["receipt"]


def test_the_undo_takes_off_the_files_the_press_put_on_and_no_other(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    ada, third = make_person(client, ADA), _third(client, library)
    _put(client, [library.shared], ada)

    done = _put(client, [library.shared, library.private, third], ada)

    assert done["changed"] == 2 and done["person"] is None
    [receipt] = done["decision_ids"]
    said, held = _line(client)
    # Two presses on one person within the minute are one line.
    assert said == f"You named {ADA} in 3 files"
    assert (held["final"], held["reversed_at"]) == (False, None)
    assert _undo(client, receipt) == {
        "undone": True,
        "put_back": 1,
        "of": 1,
        "said": None,
        "pieces": [],
    }
    assert _on(client, ada) == {library.shared}
    # She was in the library before the press.
    assert _people(client) == [ADA]
    # The search index lost her name on the files she left.
    found = client.get("/api/assets", params={"q": "Lovelace"}).json()["items"]
    assert [one["id"] for one in found] == [library.shared]


def test_the_line_names_one_file_and_counts_several(client: TestClient, library: Library) -> None:
    sign_in(client)
    ada, bryn = make_person(client, ADA), make_person(client, BRYN)

    _put(client, [library.shared], ada)
    assert _line(client)[0] == f"You named {ADA} in shared.mp4"
    _put(client, [library.shared, library.private], bryn)
    assert _line(client)[0] == f"You named {BRYN} in 2 files"


def test_a_file_s_own_history_keeps_its_line_and_gains_the_undo_s(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    [receipt] = _put(client, [library.shared, library.private], ada)["decision_ids"]

    def said() -> list[str]:
        items = client.get(f"/api/assets/{library.shared}/history").json()["items"]
        return [one["what"] for one in items if ADA in one["what"]]

    named = f"You named {ADA} in shared.mp4"
    assert said() == [named]
    _undo(client, receipt)
    assert sorted(said()) == [named, f"You removed {ADA} from shared.mp4"]


def test_a_file_put_on_again_since_is_the_later_press_s(
    client: TestClient, library: Library
) -> None:
    """Within the same second too, which the moment on the row can't tell apart."""
    sign_in(client)
    ada = make_person(client, ADA)
    [first] = _put(client, [library.shared, library.private], ada)["decision_ids"]
    assign(client, [library.shared], [ada], add=False)
    [second] = _put(client, [library.shared], ada)["decision_ids"]

    assert _undo(client, first)["undone"]
    assert _on(client, ada) == {library.shared}
    assert _undo(client, second)["undone"]
    assert _on(client, ada) == set()


def test_a_file_a_source_or_another_moment_named_her_in_is_kept(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    [receipt] = _put(client, [library.shared, library.private], ada)["decision_ids"]
    write(
        db_path(client),
        [
            ("UPDATE asset_people SET decided_at = 5 WHERE asset_id = ?", (library.shared,)),
            ("UPDATE asset_people SET source = 'folder' WHERE asset_id = ?", (library.private,)),
        ],
    )

    assert _undo(client, receipt)["undone"] is False
    assert _on(client, ada) == {library.shared, library.private}


def test_the_undo_reaches_whoever_she_was_merged_into(client: TestClient, library: Library) -> None:
    sign_in(client)
    bryn = make_person(client, BRYN)
    _put(client, [library.private], bryn)
    done = _put(client, [library.shared], new_name=ADA)
    merged = client.post("/api/people/merge", json={"people": [done["person"]["id"]], "into": bryn})
    assert merged.status_code == 200, merged.text
    assert _on(client, bryn) == {library.shared, library.private}

    undone = _undo(client, done["decision_ids"][0])

    # The press did not create the one kept, who stays with nothing said.
    assert (undone["undone"], undone["said"]) == (True, None)
    assert _on(client, bryn) == {library.private}
    assert _people(client) == [BRYN]


def test_a_file_where_a_face_names_her_keeps_her(client: TestClient, library: Library) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    [receipt] = _put(client, [library.shared, library.private], ada)["decision_ids"]
    _face(client, library.shared, ada)

    assert _undo(client, receipt)["undone"]
    assert _on(client, ada) == {library.shared}


def test_a_refusal_the_press_cleared_stands_again(client: TestClient, library: Library) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    write(
        db_path(client),
        [
            (
                "INSERT INTO asset_person_refusals (asset_id, person_id, refused_at)"
                " VALUES (?, ?, 7)",
                (library.shared, ada),
            )
        ],
    )
    [receipt] = _put(client, [library.shared, library.private], ada)["decision_ids"]
    refusals = "SELECT asset_id, refused_at FROM asset_person_refusals"
    assert read(db_path(client), refusals) == []

    _undo(client, receipt)

    assert read(db_path(client), refusals) == [{"asset_id": library.shared, "refused_at": 7}]
    assert read(db_path(client), "SELECT 1 FROM undo_rows") == []


def test_a_typed_name_creates_a_person_whom_the_undo_removes_and_says_so(
    client: TestClient, library: Library
) -> None:
    sign_in(client)

    done = _put(client, [library.shared, library.private], new_name=f"  {ADA} ")

    who = done["person"]
    assert (who["name"], who["made"], done["changed"]) == (ADA, True, 2)
    assert _on(client, who["id"]) == {library.shared, library.private}
    # The press is one line, not one for her and one for the files.
    assert client.get("/api/ledger").json()["total"] == 1
    [receipt] = done["decision_ids"]
    assert _undo(client, receipt)["said"] == REMOVED_TOO
    assert _people(client) == []


def test_a_person_the_press_created_stays_while_anything_is_kept_for_them(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    done = _put(client, [library.shared], new_name=ADA)
    ada = done["person"]["id"]
    [later] = _put(client, [library.private], ada)["decision_ids"]

    [receipt] = done["decision_ids"]
    assert _undo(client, receipt)["said"] == f"{ADA} stays, because 1 file is filed for {ADA}"
    assert _on(client, ada) == {library.private}
    # The later press created nobody, so its Undo lets nobody go.
    assert _undo(client, later)["said"] is None
    assert _people(client) == [ADA]


def test_a_typed_name_somebody_has_puts_them_on(client: TestClient, library: Library) -> None:
    """By their name in any case, then by another name one person has."""
    sign_in(client)
    ada, bryn = make_person(client, ADA), make_person(client, BRYN)
    client.post(f"/api/people/{bryn}/aliases", json={"alias": ADA})
    client.post(f"/api/people/{bryn}/aliases", json={"alias": "Wren Halloway"})

    done = _put(client, [library.shared], new_name=ADA.upper())
    assert done["person"] == {"id": ada, "name": ADA, "made": False}
    done = _put(client, [library.shared], new_name="wren halloway")
    assert done["person"] == {"id": bryn, "name": BRYN, "made": False}
    [receipt] = done["decision_ids"]
    assert _undo(client, receipt)["said"] is None
    assert _people(client) == [ADA, BRYN]


def test_a_person_created_for_files_that_went_as_the_press_ran_is_let_go_of(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def none_left(*_asked: object, **_more: object) -> int:
        return 0

    sign_in(client)
    monkeypatch.setattr(PeopleService, "assign", none_left)
    done = _put(client, [library.shared], new_name=ADA)
    assert (done["changed"], done["person"], done["decision_ids"]) == (0, None, [])
    assert _people(client) == []


def test_nobody_is_created_where_no_file_is_in_reach(client: TestClient, library: Library) -> None:
    sign_in(client)
    done = _put(client, [NEVER_EXISTED], new_name=ADA)
    assert (done["changed"], done["skipped"]) == (0, 1)
    assert (done["person"], done["decision_ids"]) == (None, [])
    assert _people(client) == []


@pytest.mark.parametrize(
    "body",
    [
        {"asset_ids": ["a"]},
        {"asset_ids": ["a"], "new_name": " "},
        {"asset_ids": ["a"], "new_name": ADA, "add": False},
        {"selection": {"id": "a"}, "new_name": ADA},
    ],
    ids=["nobody", "a blank name", "a new name taken off", "a new name on a selection"],
)
def test_a_press_that_names_nobody_is_refused(client: TestClient, body: dict[str, object]) -> None:
    sign_in(client)
    assert client.post("/api/assets/people", json=body).status_code == 422


def test_a_press_sent_in_parts_is_one_line_and_one_undo(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    first = _put(client, [library.shared], new_name=ADA)
    ada = first["person"]["id"]

    then = _put(client, [library.private], ada, decision_ids=first["decision_ids"])

    assert then["decision_ids"] == first["decision_ids"]
    said, _held = _line(client)
    assert said == f"You named {ADA} in 2 files"
    acts = read(
        db_path(client),
        "SELECT verb, touched FROM workbench_decisions WHERE under = ?",
        (then["decision_ids"][0],),
    )
    assert acts == [{"verb": "linked", "touched": 2}]
    assert _undo(client, then["decision_ids"][0])["said"] == REMOVED_TOO
    assert _people(client) == []


def test_another_admin_s_line_is_not_added_to(client: TestClient, library: Library) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    first = _put(client, [library.shared], ada)["decision_ids"]
    sign_in(client, who="two")

    then = _put(client, [library.private], ada, decision_ids=first)["decision_ids"]

    assert len(then) == 1 and then != first


def test_a_guest_is_told_what_a_guest_was_told_before(client: TestClient, library: Library) -> None:
    sign_in(client)
    ada, bryn = make_person(client, ADA), make_person(client, BRYN)
    _put(client, [library.shared, library.private], ada)
    _put(client, [library.shared], bryn)
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)

    items = client.get(f"/api/assets/{library.shared}/history").json()["items"]

    said = [one["what"] for one in items if one["kind"] != "added"]
    assert said == ["Another user named 2 People in shared.mp4"]
    assert all(one["undo"] is None for one in items)


class _Told:
    def __init__(self) -> None:
        self.files: list[str] = []

    async def __call__(self, files: Any) -> None:
        self.files += files


async def _pressed(
    temp_db: Database, access: Repository, files: list[str]
) -> tuple[OnFiles, _Told, Viewer, str, str, str]:
    """Ada, created by a press on these files: the reverser, the presser, her id and the receipt."""
    admin = await create_user(temp_db, Role.ADMIN)
    people = PeopleService(temp_db, access)
    ada, made = await people.person_for_a_press(admin, ADA, make=True)
    assert ada is not None and made
    press = await press_putting_on(temp_db, PEOPLE_ON_FILES_QUEUE, admin.id, made=[ada.id])
    await people.assign(
        files, [ada.id], actor=Actor.user(admin.id), names={ada.id: ADA}, press=press
    )
    told = _Told()
    receipt = await WorkbenchStore(temp_db).decision(press.receipts[ada.id])
    assert receipt is not None
    on = OnFiles(temp_db, access, touched=told)
    return on, told, admin, ada.id, receipt.id, receipt.payload


async def test_while_a_file_is_in_a_shut_hidden_nothing_goes_and_the_undo_is_kept(
    temp_db: Database, access: Repository, world: World
) -> None:
    files = [world.solo, world.loose]
    on, told, admin, ada, receipt, payload = await _pressed(temp_db, access, files)
    hers = "SELECT 1 FROM asset_people WHERE person_id = ?"
    await hide(temp_db, "asset", world.solo, admin.id)

    assert await on.reverse(admin, receipt, payload) == Reversal(0, 1, VAULT_LOCKED)
    await hide(temp_db, "asset", world.loose, admin.id)
    assert await on.reverse(admin, receipt, payload) == Reversal(0, 1, VAULT_LOCKED_MANY)
    assert len(await temp_db.fetch_all(hers, (ada,))) == 2
    assert told.files == []

    opened = replace(admin, show_hidden=True)
    assert await on.reverse(opened, receipt, payload) == Reversal(1, 1, REMOVED_TOO)
    assert await temp_db.fetch_all(hers, (ada,)) == []
    assert sorted(told.files) == sorted(files)


async def test_an_undo_while_the_person_is_in_a_locked_hidden_says_nothing(
    temp_db: Database, access: Repository, world: World
) -> None:
    on, _told, admin, ada, receipt, payload = await _pressed(temp_db, access, [world.solo])
    await hide(temp_db, "person", ada, admin.id)

    assert await on.reverse(admin, receipt, payload) is False
    hers = await temp_db.fetch_all("SELECT 1 FROM asset_people WHERE person_id = ?", (ada,))
    assert len(hers) == 1


async def test_the_pictures_and_the_words_of_a_line(
    temp_db: Database, access: Repository, world: World
) -> None:
    on, _told, admin, _ada, _receipt, payload = await _pressed(temp_db, access, [world.solo])

    assert [one.id for one in await on.pictures_of(admin, payload)] == [world.solo]
    await hide(temp_db, "asset", world.solo, admin.id)
    assert await on.pictures_of(admin, payload) == ()
    assert on.worded(Recorded("a", on.name, "{}", "", "", 0)) is None


async def test_a_press_of_many_pages_is_one_receipt_and_one_taken_back_between_is_left(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_files, "PAGE_FIRST", 2)
    monkeypatch.setattr(service_files, "PAGE_MOST", 2)
    files = await some_files(temp_db, 7)
    _on, _told, admin, ada, receipt, _payload = await _pressed(temp_db, access, files[:5])
    assert sorted(await files_put_on(temp_db, receipt)) == sorted(files[:5])

    people, ledger = PeopleService(temp_db, access), WorkbenchStore(temp_db)
    begun = await press_putting_on(temp_db, PEOPLE_ON_FILES_QUEUE, admin.id, begun=[receipt])
    assert begun.receipts == {ada: receipt}
    stored = await ledger.decision(receipt)
    assert stored is not None and begun.at == json.loads(stored.payload)["at"]

    # A receipt this user cannot see, or that no longer stands: skipped, not an error.
    none_left = await press_putting_on(
        temp_db, PEOPLE_ON_FILES_QUEUE, admin.id, begun=["never-a-receipt"]
    )
    assert none_left.receipts == {}
    assert await ledger.mark_reversed(receipt)
    await people.assign(files[5:], [ada], actor=Actor.user(admin.id), names={ada: ADA}, press=begun)

    assert begun.receipts[ada] != receipt
    assert sorted(await files_put_on(temp_db, begun.receipts[ada])) == sorted(files[5:])
    assert len(await files_put_on(temp_db, receipt)) == 5


def test_files_deleted_as_the_press_writes_fail_nothing_and_leave_nobody_created(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client)
    put_on = PeopleService.assign

    async def after_the_files_went(self: PeopleService, *asked: Any, **more: Any) -> Any:
        await self._db.execute("DELETE FROM assets")
        return await put_on(self, *asked, **more)

    monkeypatch.setattr(PeopleService, "assign", after_the_files_went)
    done = _put(client, [library.shared], new_name=ADA)

    assert (done["person"], done["changed"], done["decision_ids"]) == (None, 0, [])
    assert _people(client) == []
