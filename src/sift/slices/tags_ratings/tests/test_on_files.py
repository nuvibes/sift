# SPDX-License-Identifier: AGPL-3.0-or-later
"""A tag put on files by hand is one line in History with an Undo: it takes the tag off the files
that press put it on and no other, and lets go of a tag the press created."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Repository
from sift.kernel.access.made_person import press_putting_on
from sift.kernel.access.viewer import Role
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.kernel.reach import VAULT_LOCKED, VAULT_LOCKED_MANY
from sift.kernel.vocabulary import TAGS_ON_FILES_QUEUE
from sift.kernel.workbench import Recorded, Reversal
from sift.slices.tags_ratings import on_files
from sift.slices.tags_ratings.on_files import TagsOnFiles
from sift.slices.tags_ratings.service import DuplicateTag, TagService
from sift.slices.tags_ratings.tests.conftest import (
    NEVER_EXISTED,
    Library,
    assign,
    db_path,
    make_tag,
    read,
    share,
    sign_in,
    write,
)
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import World, create_user, hide

pytestmark = [pytest.mark.integration]

DUNES = "dunes"
REMOVED_TOO = "dunes is removed too, because nothing else was filed for dunes"


def _put(client: TestClient, files: list[str], *tags: str, **more: object) -> dict[str, Any]:
    answer = client.post(
        "/api/assets/tags", json={"asset_ids": files, "tag_ids": list(tags), **more}
    )
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _undo(client: TestClient, receipt: str) -> dict[str, Any]:
    answer = client.post(f"/api/workbench/decisions/{receipt}/undo", json={})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _on(client: TestClient, tag: str) -> set[object]:
    rows = read(db_path(client), "SELECT asset_id FROM asset_tags WHERE tag_id = ?", (tag,))
    return {row["asset_id"] for row in rows}


def _tags(client: TestClient) -> list[object]:
    return [row["name"] for row in read(db_path(client), "SELECT name FROM tags ORDER BY name")]


def _line(client: TestClient) -> str:
    line = client.get("/api/ledger").json()["items"][0]
    assert line["receipt"]["final"] is False
    return "".join(one["text"] for one in line["pieces"])


def test_the_undo_takes_the_tag_off_the_files_the_press_put_it_on_and_no_other(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    dunes = make_tag(client, DUNES)
    _put(client, [library.shared], dunes)
    assert _line(client) == "You added the Tag dunes to shared.mp4"

    done = _put(client, [library.shared, library.private], dunes)

    assert (done["changed"], done["tag"]) == (1, None)
    [receipt] = done["decision_ids"]
    undone = _undo(client, receipt)
    assert (undone["undone"], undone["said"]) == (True, None)
    assert _on(client, dunes) == {library.shared}
    assert _tags(client) == [DUNES]
    # Nothing is left for a second one.
    assert client.post(f"/api/workbench/decisions/{receipt}/undo", json={}).status_code == 404


def test_a_file_s_own_history_gains_the_undo_s_line(client: TestClient, library: Library) -> None:
    sign_in(client)
    dunes = make_tag(client, DUNES)
    [receipt] = _put(client, [library.shared, library.private], dunes)["decision_ids"]

    def said() -> list[str]:
        items = client.get(f"/api/assets/{library.shared}/history").json()["items"]
        return sorted(one["what"] for one in items if DUNES in one["what"])

    added = "You added the Tag dunes to shared.mp4"
    assert said() == [added]
    _undo(client, receipt)
    assert said() == [added, "You removed the Tag dunes from shared.mp4"]


def test_a_file_tagged_again_since_or_by_a_source_keeps_the_tag(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    dunes = make_tag(client, DUNES)
    [first] = _put(client, [library.shared, library.private], dunes)["decision_ids"]
    assert assign(client, [library.shared], [dunes], add=False).json()["decision_ids"] == []
    [second] = _put(client, [library.shared], dunes)["decision_ids"]

    assert _undo(client, first)["undone"]
    assert _on(client, dunes) == {library.shared}

    write(db_path(client), [("UPDATE asset_tags SET source = 'stash_box'", ())])
    assert _undo(client, second)["undone"] is False
    assert _on(client, dunes) == {library.shared}


def test_a_typed_name_creates_a_tag_that_the_undo_removes_and_says_so(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    first = _put(client, [library.shared], new_name=" dunes ")
    made = first["tag"]
    assert (made["name"], made["made"]) == (DUNES, True)

    # The rest of a selection too large for one request.
    then = _put(client, [library.private], made["id"], decision_ids=first["decision_ids"])

    assert then["decision_ids"] == first["decision_ids"]
    assert _line(client) == "You added the Tag dunes to 2 files"
    assert _undo(client, first["decision_ids"][0])["said"] == REMOVED_TOO
    assert _tags(client) == []


def test_a_tag_the_press_created_stays_while_anything_holds_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    done = _put(client, [library.shared], new_name=DUNES)
    dunes = done["tag"]["id"]
    _put(client, [library.private], dunes)
    said = _undo(client, done["decision_ids"][0])["said"]
    assert said == "dunes stays, because 1 file is filed for dunes"
    assert _on(client, dunes) == {library.private}

    done = _put(client, [library.shared], new_name="tide")
    child = make_tag(client, "low tide")
    write(
        db_path(client),
        [("UPDATE tags SET parent_id = ? WHERE id = ?", (done["tag"]["id"], child))],
    )
    said = _undo(client, done["decision_ids"][0])["said"]
    assert said == "tide stays, because something else in your library is kept for tide"
    assert _tags(client) == [DUNES, "low tide", "tide"]


def test_a_typed_name_a_tag_has_puts_that_tag_on(client: TestClient, library: Library) -> None:
    sign_in(client)
    dunes = make_tag(client, DUNES)
    done = _put(client, [library.shared], new_name="DUNES")
    assert done["tag"] == {"id": dunes, "name": DUNES, "made": False}
    assert _on(client, dunes) == {library.shared}


def test_no_tag_is_created_where_no_file_is_in_reach(client: TestClient, library: Library) -> None:
    sign_in(client)
    done = _put(client, [NEVER_EXISTED], new_name=DUNES)
    assert (done["changed"], done["tag"], done["decision_ids"]) == (0, None, [])
    assert _tags(client) == []


def test_a_tag_created_for_files_gone_as_the_press_ran_is_not_left_behind(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client)
    real = TagService.assign

    async def too_late(self: TagService, _files: list[str], *args: Any, **about: Any) -> int:
        return await real(self, [], *args, **about)

    monkeypatch.setattr(TagService, "assign", too_late)
    done = _put(client, [library.shared], new_name=DUNES)
    assert (done["changed"], done["tag"], done["decision_ids"]) == (0, None, [])
    assert _tags(client) == []


def test_a_name_of_a_tag_in_a_shut_hidden_is_refused_as_creating_it_is(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client)
    dunes = make_tag(client, DUNES)
    write(
        db_path(client),
        [
            (
                "INSERT INTO tag_user_state (tag_id, user_id, hidden, updated_at)"
                " VALUES (?, ?, 1, 0)",
                (dunes, admin),
            )
        ],
    )
    asked = {"asset_ids": [library.shared], "new_name": DUNES}
    refused = client.post("/api/assets/tags", json=asked)
    created = client.post("/api/tags", json={"name": DUNES})
    assert refused.status_code == created.status_code == 409
    assert refused.json()["detail"] == created.json()["detail"]
    assert _on(client, dunes) == set()


@pytest.mark.parametrize(
    "body",
    [
        {"asset_ids": ["a"]},
        {"asset_ids": ["a"], "new_name": DUNES, "add": False},
        {"selection": {"id": "a"}, "new_name": DUNES},
    ],
    ids=["no tag", "a new name taken off", "a new name on a selection"],
)
def test_a_press_that_names_no_tag_is_refused(client: TestClient, body: dict[str, object]) -> None:
    sign_in(client)
    assert client.post("/api/assets/tags", json=body).status_code == 422


def test_a_guest_is_told_what_a_guest_was_told_before(client: TestClient, library: Library) -> None:
    sign_in(client)
    _put(client, [library.shared, library.private], make_tag(client, DUNES))
    _put(client, [library.shared], make_tag(client, "tide"))
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)

    items = client.get(f"/api/assets/{library.shared}/history").json()["items"]

    said = [one["what"] for one in items if one["kind"] != "added"]
    assert said == ["Another user added 2 Tags to shared.mp4"]
    assert all(one["undo"] is None for one in items)


async def test_while_a_file_or_the_tag_is_in_a_shut_hidden_nothing_goes(
    temp_db: Database, access: Repository, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(on_files, "PRESS_FIRST_PAGE", 1)
    monkeypatch.setattr(on_files, "PRESS_MOST_PAGE", 1)
    admin, tags = await create_user(temp_db, Role.ADMIN), TagService(temp_db, access)
    dunes, made = await tags.tag_for_a_press(admin, DUNES, make=True)
    assert dunes is not None and made
    press = await press_putting_on(temp_db, TAGS_ON_FILES_QUEUE, admin.id, made=[dunes.id])
    files = [world.solo, world.loose]
    await tags.assign(files, [dunes.id], add=True, actor=Actor.user(admin.id), press=press)
    touched: list[str] = []

    async def told(ids: Any) -> None:
        touched.extend(ids)

    on = TagsOnFiles(temp_db, access, touched=told)
    receipt = await WorkbenchStore(temp_db).decision(press.receipts[dunes.id])
    assert receipt is not None
    assert {one.id for one in await on.pictures_of(admin, receipt.payload)} == set(files)
    assert on.worded(Recorded("a", on.name, "{}", "", "", 0)) is None

    await hide(temp_db, "tag", dunes.id, admin.id)
    assert await on.reverse(admin, receipt.id, receipt.payload) is False
    with pytest.raises(DuplicateTag):
        await tags.tag_for_a_press(admin, DUNES, make=True)
    await hide(temp_db, "tag", dunes.id, admin.id, hidden=False)
    await hide(temp_db, "asset", world.solo, admin.id)
    assert await on.reverse(admin, receipt.id, receipt.payload) == Reversal(0, 1, VAULT_LOCKED)
    await hide(temp_db, "asset", world.loose, admin.id)
    assert await on.reverse(admin, receipt.id, receipt.payload) == Reversal(0, 1, VAULT_LOCKED_MANY)
    assert touched == []

    # What hiding the tag left on its own row would hold it.
    await temp_db.execute("DELETE FROM tag_user_state")
    opened = replace(admin, show_hidden=True)
    assert await on.reverse(opened, receipt.id, receipt.payload) == Reversal(1, 1, REMOVED_TOO)
    assert sorted(touched) == sorted(files)
