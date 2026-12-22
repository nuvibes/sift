# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Photo Set's history and its maker, over HTTP.

Thin for the reason a collection's is (`photo_set_items` records no moment), with one thing it has
not got: `origin` says HOW the set came to be, and the first line says which. What is proved here is
what only the route decides.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import wiring
from sift.kernel.access import Repository
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.photo_sets import service
from sift.slices.photo_sets.schema import initialize_photo_set_undo
from sift.slices.photo_sets.service import PhotoSetService
from sift.slices.photo_sets.tests.conftest import (
    NEVER_EXISTED,
    Shoot,
    db_path,
    make_set,
    read,
    sign_in,
    write,
)
from sift.testing.library import a_png

pytestmark = [pytest.mark.integration]


def test_a_set_made_by_hand_says_so_and_names_itself(client: TestClient) -> None:
    """A set made through this route has `origin = 'manual'`, which is somebody assembling it."""
    sign_in(client, "admin")
    shoot = make_set(client, "Pool shoot")

    answer = client.get(f"/api/photo-sets/{shoot}/history")

    assert answer.status_code == 200
    events = answer.json()
    assert [event["kind"] for event in events] == ["added"]
    assert events[0]["what"] == "The Photo Set Pool shoot was created"
    assert events[0]["actor"] == "somebody"
    assert [
        (one["kind"], one["id"], one["text"]) for one in events[0]["pieces"] if one["kind"]
    ] == [("photo_set", shoot, "Pool shoot")]
    assert events[0]["via"] is None


def test_a_set_that_was_never_minted_is_a_404(client: TestClient) -> None:
    sign_in(client, "admin")

    assert client.get(f"/api/photo-sets/{NEVER_EXISTED}/history").status_code == 404


def test_signing_out_is_refused_rather_than_answered(client: TestClient) -> None:
    assert client.get(f"/api/photo-sets/{new_id()}/history").status_code == 401


@pytest.mark.parametrize("limit", [0, -1, 501])
def test_a_limit_outside_the_bound_is_refused_rather_than_clamped(
    client: TestClient, limit: int
) -> None:
    sign_in(client, "admin")
    shoot = make_set(client, "Pool shoot")

    assert client.get(f"/api/photo-sets/{shoot}/history?limit={limit}").status_code == 422


def test_a_set_says_who_made_it_and_which_pass_did(client: TestClient) -> None:
    """The line the header draws: the word, the pass, and never a name for another user.

    A set made through the route is `origin = 'manual'`, which the insert reads as somebody typing
    a name, so the user who made it is told "you" and no other user is ever named. The
    folder case is written onto the row rather than derived here, because what is being proved is
    that the read carries the pass across, not that the derivation picks one.
    """
    mine = sign_in(client, "admin")
    shoot = make_set(client, "Pool shoot")

    answer = client.get(f"/api/photo-sets/{shoot}/made-by")

    assert answer.status_code == 200
    assert answer.json() == {
        "kind": "you",
        "via": None,
        "act": None,
        "box_id": None,
        "box_name": None,
        "box_slug": None,
    }

    write(
        db_path(client),
        [
            (
                "UPDATE photo_sets SET created_by_kind = 'sift', created_by_via = 'folder',"
                " created_by_user_id = NULL WHERE id = ?",
                (shoot,),
            )
        ],
    )
    made = client.get(f"/api/photo-sets/{shoot}/made-by").json()
    assert (made["kind"], made["via"]) == ("sift", "folder")

    # Somebody else's, and the other user is not named: the withholding the sharing screens
    # already make, and the one answer on this route that is about the viewer at all.
    write(
        db_path(client),
        [
            (
                "UPDATE photo_sets SET created_by_kind = 'user', created_by_via = NULL,"
                " created_by_user_id = ? WHERE id = ?",
                ("somebody-else", shoot),
            )
        ],
    )
    theirs = client.get(f"/api/photo-sets/{shoot}/made-by").json()
    assert theirs == {
        "kind": "another_user",
        "via": None,
        "act": None,
        "box_id": None,
        "box_name": None,
        "box_slug": None,
    }
    assert mine not in answer.text


def test_a_set_whose_row_never_said_answers_nothing_rather_than_guessing(
    client: TestClient,
) -> None:
    """Every set made before the catalog recorded this. Null is the honest answer and not an error."""
    sign_in(client, "admin")
    shoot = make_set(client, "Pool shoot")
    write(
        db_path(client),
        [("UPDATE photo_sets SET created_by_kind = NULL WHERE id = ?", (shoot,))],
    )

    answer = client.get(f"/api/photo-sets/{shoot}/made-by")

    assert answer.status_code == 200
    assert answer.json() is None


def test_a_maker_is_refused_for_a_set_that_was_never_minted(client: TestClient) -> None:
    """Resolved first, so a set this viewer may not be shown answers what a missing id answers."""
    sign_in(client, "admin")

    assert client.get(f"/api/photo-sets/{NEVER_EXISTED}/made-by").status_code == 404


def test_a_maker_is_refused_to_nobody_at_all(client: TestClient) -> None:
    assert client.get(f"/api/photo-sets/{new_id()}/made-by").status_code == 401


def test_a_rename_is_undone_from_the_sets_history(client: TestClient) -> None:
    sign_in(client, "admin")
    shoot = make_set(client, "Pool shoot")
    assert client.put(f"/api/photo-sets/{shoot}", json={"name": "Dusk shoot"}).status_code == 200
    events = client.get(f"/api/photo-sets/{shoot}/history").json()
    (renamed,) = [one for one in events if one["kind"] == "renamed"]
    assert renamed["undo"]["kind"] == "photo_set_change"
    # Only the rename: a set made by hand has nothing else to take back.
    assert [one["undo"] for one in events if one["kind"] != "renamed"] == [None]

    undo = renamed["undo"]["id"]
    assert client.post(f"/api/photo-sets/changes/{undo}/undo").json() == {
        "put_back": 1,
        "of": 1,
        "said": None,
    }
    assert client.get(f"/api/photo-sets/{shoot}").json()["name"] == "Pool shoot"
    assert client.post(f"/api/photo-sets/changes/{undo}/undo").status_code == 404
    sign_in(client, "guest", who="two")
    assert client.post(f"/api/photo-sets/changes/{undo}/undo").status_code == 403


def _undoable(client: TestClient, set_id: str) -> list[dict[str, Any]]:
    """The set's History lines that offer Undo, oldest first."""
    events: list[dict[str, Any]] = client.get(f"/api/photo-sets/{set_id}/history").json()
    return [one for one in events if one["undo"] is not None]


def _items(client: TestClient, set_id: str) -> dict[str, object]:
    rows = read(
        db_path(client),
        "SELECT asset_id, position FROM photo_set_items WHERE photo_set_id = ?",
        (set_id,),
    )
    return {str(row["asset_id"]): row["position"] for row in rows}


def _items_write(client: TestClient, set_id: str, ids: list[str], *, remove: bool = False) -> None:
    answer = client.post(
        f"/api/photo-sets/{set_id}/items",
        params={"remove": remove},
        json={"asset_ids": ids},
    )
    assert answer.status_code == 200, answer.text


def test_files_taken_out_go_back_to_their_places(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    set_id = make_set(client, "Pool shoot")
    _items_write(client, set_id, [shoot.first, shoot.second, shoot.clip])
    placed = _items(client, set_id)
    _items_write(client, set_id, [shoot.first, shoot.clip], remove=True)

    # The newest act on the files is the one offered; the add under it waits its turn.
    (out,) = _undoable(client, set_id)
    assert out["undo"]["kind"] == "photo_set_change"
    answer = client.post(f"/api/photo-sets/changes/{out['undo']['id']}/undo").json()

    assert answer == {"put_back": 2, "of": 2, "said": None}
    assert _items(client, set_id) == placed
    assert client.post(f"/api/photo-sets/changes/{out['undo']['id']}/undo").status_code == 404
    lines = client.get(f"/api/photo-sets/{set_id}/history").json()
    assert [one["reversed"] for one in lines if one["kind"] == "removed"] == [True]


def test_a_file_deleted_since_stays_out_and_is_said(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    set_id = make_set(client, "Pool shoot")
    _items_write(client, set_id, [shoot.first, shoot.second])
    _items_write(client, set_id, shoot.pictures, remove=True)
    write(db_path(client), [("DELETE FROM assets WHERE id = ?", (shoot.second,))])

    (out,) = _undoable(client, set_id)
    answer = client.post(f"/api/photo-sets/changes/{out['undo']['id']}/undo").json()

    assert answer == {
        "put_back": 1,
        "of": 2,
        "said": "Put 1 of the 2 files back. The others were deleted since, or are already in "
        "the Photo Set.",
    }
    assert list(_items(client, set_id)) == [shoot.first]


def test_undoing_an_add_takes_out_only_what_that_add_put_in(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    set_id = make_set(client, "Pool shoot")
    _items_write(client, set_id, [shoot.first])
    _items_write(client, set_id, [shoot.second, shoot.first])

    (added,) = _undoable(client, set_id)
    # The older add is not the newest of its sort, so it is refused while this one stands.
    older = [
        str(row["id"])
        for row in read(
            db_path(client),
            "SELECT id FROM workbench_decisions WHERE verb = 'linked' AND id != ?",
            (added["undo"]["id"],),
        )
    ]
    assert client.post(f"/api/photo-sets/changes/{older[0]}/undo").status_code == 404
    answer = client.post(f"/api/photo-sets/changes/{added['undo']['id']}/undo").json()

    # The first file was in already, so the second add never put it in.
    assert answer == {"put_back": 1, "of": 1, "said": None}
    assert list(_items(client, set_id)) == [shoot.first]
    # Then the first add is the newest standing one, and is offered in its turn.
    (first,) = _undoable(client, set_id)
    assert first["undo"]["id"] != added["undo"]["id"]


def test_the_cover_before_comes_back_while_that_file_is_in_the_set(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    set_id = make_set(client, "Pool shoot")
    _items_write(client, set_id, shoot.pictures)
    for one in shoot.pictures:
        assert client.put(f"/api/photo-sets/{set_id}/cover", json={"asset_id": one}).is_success
    cover = [one for one in _undoable(client, set_id) if one["kind"] != "removed"]
    newest = [one for one in cover if one["kind"] == "edited"]
    assert len(newest) == 1
    undo = newest[0]["undo"]["id"]

    # Taken out since: the cover stays, said, and the line stays offered.
    _items_write(client, set_id, [shoot.first], remove=True)
    refused = client.post(f"/api/photo-sets/changes/{undo}/undo").json()
    assert refused == {
        "put_back": 0,
        "of": 1,
        "said": "That picture is no longer in the Photo Set, so it can't be the cover again.",
    }
    assert client.get(f"/api/photo-sets/{set_id}").json()["cover_asset_id"] == shoot.second

    _items_write(client, set_id, [shoot.first])
    assert client.post(f"/api/photo-sets/changes/{undo}/undo").json()["put_back"] == 1
    assert client.get(f"/api/photo-sets/{set_id}").json()["cover_asset_id"] == shoot.first


def test_details_come_back_and_are_never_in_a_line(client: TestClient) -> None:
    sign_in(client, "admin")
    set_id = make_set(client, "Pool shoot")
    for notes in ("Shot at dusk", "Shot at noon"):
        assert client.put(f"/api/photo-sets/{set_id}/notes", json={"notes": notes}).is_success
    history = client.get(f"/api/photo-sets/{set_id}/history").text
    assert "dusk" not in history and "noon" not in history

    (edited,) = _undoable(client, set_id)
    assert client.post(f"/api/photo-sets/changes/{edited['undo']['id']}/undo").is_success
    assert client.get(f"/api/photo-sets/{set_id}").json()["notes"] == "Shot at dusk"

    # An edit from before the text was kept offers no Undo.
    (older,) = _undoable(client, set_id)
    write(
        db_path(client),
        [("DELETE FROM photo_set_before WHERE event_id = ?", (older["undo"]["id"],))],
    )
    assert client.post(f"/api/photo-sets/changes/{older['undo']['id']}/undo").status_code == 404


def test_the_undo_step_adds_its_tables_once(client: TestClient) -> None:
    """On a library from before Undo kept anything: the tables appear, and a second run is a no-op."""
    path = db_path(client)
    write(path, [("DROP TABLE photo_set_places", ()), ("DROP TABLE photo_set_before", ())])

    async def run() -> None:
        database = Database(path, readers=1)
        await database.connect()
        try:
            for _ in range(2):
                async with database.write() as connection:
                    await initialize_photo_set_undo(connection, 0)
        finally:
            await database.close()

    asyncio.run(run())
    tables = read(
        path,
        "SELECT name FROM sqlite_master WHERE name IN ('photo_set_places', 'photo_set_before')",
    )
    assert sorted(str(row["name"]) for row in tables) == ["photo_set_before", "photo_set_places"]


def test_undoing_an_add_says_how_many_had_left_the_set_already(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A page at a time: one page finds its file gone, the next takes its own back out."""
    monkeypatch.setattr(service, "_UNDO_PAGE", 1)
    sign_in(client, "admin")
    set_id = make_set(client, "Pool shoot")
    _items_write(client, set_id, shoot.pictures)
    write(db_path(client), [("DELETE FROM assets WHERE id = ?", (shoot.second,))])

    (added,) = _undoable(client, set_id)
    answer = client.post(f"/api/photo-sets/changes/{added['undo']['id']}/undo").json()

    assert answer == {
        "put_back": 1,
        "of": 2,
        "said": "Removed 1 of the 2 files again. The others had already left the Photo Set.",
    }
    assert _items(client, set_id) == {}


def test_a_clip_moment_put_back_as_the_cover_asks_for_its_still(
    client: TestClient, shoot: Shoot
) -> None:
    asked: list[tuple[str, int]] = []

    class _Stills:
        async def wants_still(self, asset_id: str, at_ms: int) -> None:
            asked.append((asset_id, at_ms))

    sign_in(client, "admin")
    set_id = make_set(client, "Pool shoot")
    _items_write(client, set_id, [shoot.clip, shoot.first])
    chosen = {"asset_id": shoot.clip, "at_ms": 4200}
    assert client.put(f"/api/photo-sets/{set_id}/cover", json=chosen).is_success
    assert client.put(f"/api/photo-sets/{set_id}/cover", json={"asset_id": shoot.first}).is_success
    (newest,) = [one for one in _undoable(client, set_id) if one["kind"] == "edited"]
    client.app.dependency_overrides[wiring.stills] = _Stills  # type: ignore[attr-defined]

    answer = client.post(f"/api/photo-sets/changes/{newest['undo']['id']}/undo")

    assert answer.json() == {"put_back": 1, "of": 1, "said": None}
    assert client.get(f"/api/photo-sets/{set_id}").json()["cover_asset_id"] == shoot.clip
    assert asked == [(shoot.clip, 4200)]


def test_a_cover_chosen_over_an_uploaded_picture_offers_no_undo(client: TestClient) -> None:
    """An uploaded picture is dropped once replaced, so there is nothing to put back."""
    sign_in(client, "admin")
    set_id = make_set(client, "Pool shoot")
    sent = client.post(
        f"/api/photo-sets/{set_id}/cover-picture",
        files={"file": ("chosen.png", a_png(), "image/png")},
    )
    assert sent.status_code == 200, sent.text
    offered = [one["undo"]["id"] for one in _undoable(client, set_id)]

    assert client.put(f"/api/photo-sets/{set_id}/cover", json={"asset_id": None}).is_success

    events = client.get(f"/api/photo-sets/{set_id}/history").json()
    assert [one["undo"]["id"] for one in events if one["undo"] is not None] == offered
    assert len([one for one in events if one["kind"] == "edited"]) == len(offered) + 1


def _with_service(client: TestClient, act: Callable[[PhotoSetService], Awaitable[Any]]) -> Any:
    """The service on its own connection, as a second press arriving at once would reach it."""
    settings = client.app.state.settings  # type: ignore[attr-defined]

    async def go() -> Any:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            return await act(
                PhotoSetService(database, Repository(database, ContentStore(database, settings)))
            )
        finally:
            await database.close()

    return asyncio.run(go())


def test_files_put_back_twice_at_once_are_put_back_once(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    set_id = make_set(client, "Pool shoot")
    _items_write(client, set_id, shoot.pictures)
    _items_write(client, set_id, shoot.pictures, remove=True)
    (out,) = _undoable(client, set_id)
    event_id = out["undo"]["id"]
    assert client.post(f"/api/photo-sets/changes/{event_id}/undo").json()["put_back"] == 2

    # Past the check that it stands, as the second of two presses is, and refused at its claim.
    again = _with_service(client, lambda one: one._files_back(event_id, set_id, "unlinked"))

    assert again is None
    assert sorted(_items(client, set_id)) == sorted(shoot.pictures)


def test_a_rename_taken_back_already_or_of_a_set_gone_since_is_not_taken_back(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    taken, gone = make_set(client, "Pool shoot"), make_set(client, "Beach shoot")
    for set_id in (taken, gone):
        assert client.put(f"/api/photo-sets/{set_id}", json={"name": "Dusk"}).is_success
    (first,), (second,) = (
        [one["undo"]["id"] for one in _undoable(client, set_id)] for set_id in (taken, gone)
    )
    assert client.post(f"/api/photo-sets/changes/{first}/undo").is_success
    write(db_path(client), [("DELETE FROM photo_sets WHERE id = ?", (gone,))])

    assert _with_service(client, lambda one: one.rename_back(first)) is None
    assert _with_service(client, lambda one: one.rename_back(second)) is None
    assert client.get(f"/api/photo-sets/{taken}").json()["name"] == "Pool shoot"
