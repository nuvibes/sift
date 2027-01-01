# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Repository
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.photo_sets.service import PhotoSetService
from sift.slices.photo_sets.tests.conftest import (
    NEVER_EXISTED,
    STILLS,
    Shoot,
    contents,
    db_path,
    edit_items,
    grant_on_set,
    grants_naming,
    make_set,
    positions,
    read,
    set_ids,
    share,
    sign_in,
)
from sift.testing.auth import hide_for_caller
from sift.testing.library import a_png

pytestmark = [pytest.mark.integration]


def test_a_set_is_made_empty_and_turns_up_on_the_wall(client: TestClient) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")

    listed = client.get("/api/photo-sets").json()["items"]
    assert [entry["id"] for entry in listed] == [set_id]
    assert listed[0]["name"] == "Beach shoot"
    assert listed[0]["item_count"] == 0
    assert listed[0]["cover_asset_id"] is None
    assert listed[0]["origin"] == "manual"


def test_a_guest_cannot_make_one(client: TestClient) -> None:
    sign_in(client, "guest")
    assert client.post("/api/photo-sets", json={"name": "mine"}).status_code == 403


def test_an_id_that_was_never_minted_is_missing_rather_than_refused(client: TestClient) -> None:
    sign_in(client)
    assert client.get(f"/api/photo-sets/{NEVER_EXISTED}").status_code == 404


def test_adding_pictures_moves_no_file(client: TestClient, shoot: Shoot) -> None:
    sign_in(client)
    before = {name: shoot.path_of(name).read_bytes() for name in STILLS}

    set_id = make_set(client, "Beach shoot")
    assert edit_items(client, set_id, shoot.pictures).status_code == 200

    for name in STILLS:
        assert shoot.path_of(name).exists()
        assert shoot.path_of(name).read_bytes() == before[name]
    assert contents(client, set_id) == shoot.pictures


def test_adding_the_same_picture_twice_changes_nothing_the_second_time(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    put = edit_items(client, set_id, [shoot.first]).json()
    assert (put["changed"], put["only"]["id"]) == (1, shoot.first)
    again = edit_items(client, set_id, [shoot.first]).json()
    assert (again["changed"], again["only"]) == (0, None)
    assert contents(client, set_id) == [shoot.first]


def test_taking_a_picture_out_leaves_the_file_alone(client: TestClient, shoot: Shoot) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    edit_items(client, set_id, shoot.pictures)

    assert edit_items(client, set_id, [shoot.first], remove=True).json()["changed"] == 1
    assert contents(client, set_id) == [shoot.second]
    assert shoot.path_of(STILLS[0]).exists()


def test_a_picture_the_caller_cannot_see_is_skipped_and_the_rest_go_in(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")

    answer = edit_items(client, set_id, [shoot.first, NEVER_EXISTED])

    assert answer.status_code == 200
    assert answer.json()["skipped"] == 1
    assert contents(client, set_id) == [shoot.first]


def test_a_selection_where_NOTHING_can_be_reached_writes_nothing_and_still_answers(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")

    answer = edit_items(client, set_id, [NEVER_EXISTED])

    assert answer.status_code == 200
    assert answer.json()["changed"] == 0
    assert answer.json()["skipped"] == 1
    assert contents(client, set_id) == []


def test_the_set_holds_its_own_order_and_the_wall_reads_it(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    edit_items(client, set_id, [shoot.second, shoot.first])

    assert positions(client, set_id) == {shoot.second: 0, shoot.first: 1}
    assert contents(client, set_id) == [shoot.second, shoot.first]


def test_the_cover_has_to_be_something_in_the_set(client: TestClient, shoot: Shoot) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    edit_items(client, set_id, [shoot.first])

    assert (
        client.put(f"/api/photo-sets/{set_id}/cover", json={"asset_id": shoot.first}).json()[
            "cover_asset_id"
        ]
        == shoot.first
    )


def test_notes_are_kept_and_can_be_cleared(client: TestClient) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    assert (
        client.put(f"/api/photo-sets/{set_id}/notes", json={"notes": "Shot at dusk"}).json()[
            "notes"
        ]
        == "Shot at dusk"
    )
    assert (
        client.put(f"/api/photo-sets/{set_id}/notes", json={"notes": None}).json()["notes"] is None
    )


def test_the_heart_and_the_stars_belong_to_the_account_that_pressed_them(
    client: TestClient,
) -> None:
    admin = sign_in(client)
    set_id = make_set(client, "Beach shoot")
    client.put(f"/api/photo-sets/{set_id}/favorite", json={"favorite": True})
    client.put(f"/api/photo-sets/{set_id}/rating", json={"rating": 4})
    assert client.get(f"/api/photo-sets/{set_id}").json()["favorite"] is True

    other = sign_in(client, "admin", who="two")
    assert other != admin
    assert client.get(f"/api/photo-sets/{set_id}").json()["favorite"] is False
    assert client.get(f"/api/photo-sets/{set_id}").json()["rating"] is None


def test_a_guest_is_not_told_about_a_set_holding_nothing_they_can_see(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    edit_items(client, set_id, shoot.pictures)

    sign_in(client, "guest")
    assert set_ids(client) == []
    assert client.get(f"/api/photo-sets/{set_id}").status_code == 404


def test_sharing_a_set_reveals_what_is_in_it(client: TestClient, shoot: Shoot) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    edit_items(client, set_id, shoot.pictures)

    guest = sign_in(client, "guest")
    assert set_ids(client) == []

    sign_in(client)
    grant_on_set(client, set_id, guest)

    sign_in(client, "guest")
    assert set_ids(client) == [set_id]
    assert sorted(contents(client, set_id)) == sorted(shoot.pictures)


def test_a_guest_shown_one_picture_is_told_that_count_and_no_other(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    edit_items(client, set_id, shoot.pictures)

    guest = sign_in(client, "guest")
    sign_in(client)
    share(client, shoot.first, guest)

    sign_in(client, "guest")
    listed = client.get("/api/photo-sets").json()["items"]
    assert [entry["item_count"] for entry in listed] == [1]
    assert contents(client, set_id) == [shoot.first]


def test_deleting_a_set_keeps_every_file_and_forgets_every_grant(
    client: TestClient, shoot: Shoot
) -> None:
    admin = sign_in(client)
    set_id = make_set(client, "Beach shoot")
    edit_items(client, set_id, shoot.pictures)
    grant_on_set(client, set_id, admin)
    assert grants_naming(client, set_id)

    assert client.delete(f"/api/photo-sets/{set_id}").status_code == 204
    assert set_ids(client) == []
    assert grants_naming(client, set_id) == []
    for name in STILLS:
        assert shoot.path_of(name).exists()


def test_a_guest_cannot_delete_one(client: TestClient) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    sign_in(client, "guest")
    assert client.delete(f"/api/photo-sets/{set_id}").status_code in (403, 404)


def test_an_unknown_order_is_refused_rather_than_quietly_ignored(client: TestClient) -> None:
    sign_in(client)
    assert client.get("/api/photo-sets", params={"sort": "sideways"}).status_code == 422


def test_the_wall_can_be_put_in_every_order_it_offers(client: TestClient, shoot: Shoot) -> None:
    sign_in(client)
    make_set(client, "Alpha")
    edit_items(client, make_set(client, "Beta"), shoot.pictures)
    for order in (
        "newest",
        "oldest",
        "name_az",
        "name_za",
        "largest",
        "smallest",
        "favorite",
        "rating",
        "seen",
    ):
        answer = client.get("/api/photo-sets", params={"sort": order})
        assert answer.status_code == 200, f"{order}: {answer.text}"
        assert len(answer.json()["items"]) == 2


def test_the_size_orders_really_order_a_wall_of_sets(client: TestClient, shoot: Shoot) -> None:
    sign_in(client)
    middling = make_set(client, "a middling one")
    empty = make_set(client, "b nothing in it")
    full = make_set(client, "c every picture")
    edit_items(client, middling, shoot.pictures[:1])
    edit_items(client, full, shoot.pictures)
    assert len(shoot.pictures) > 1, "the fixture needs a set that is bigger than the middling one"

    def wall(order: str) -> list[str]:
        return [
            row["id"]
            for row in client.get("/api/photo-sets", params={"sort": order}).json()["items"]
        ]

    assert wall("name_az") == [middling, empty, full]

    assert wall("largest") == [full, middling, empty]
    assert wall("smallest") == [empty, middling, full]


def test_renaming_a_set_changes_what_the_wall_says(client: TestClient) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    assert client.put(f"/api/photo-sets/{set_id}", json={"name": "Dusk shoot"}).json()["name"] == (
        "Dusk shoot"
    )
    assert client.get(f"/api/photo-sets/{set_id}").json()["name"] == "Dusk shoot"


def test_the_box_above_the_wall_matches_anywhere_in_a_name(client: TestClient) -> None:
    sign_in(client)
    make_set(client, "Beach shoot")
    make_set(client, "Dusk shoot")
    make_set(client, "Harbour")

    def names(**params: str) -> list[str]:
        answer = client.get("/api/photo-sets", params={"sort": "name_az", **params})
        assert answer.status_code == 200, answer.text
        return [one["name"] for one in answer.json()["items"]]

    assert names(prefix="shoot") == []
    assert names(prefix="shoot", anywhere="true") == ["Beach shoot", "Dusk shoot"]


def test_a_set_in_the_vault_is_gone_from_the_wall_until_it_comes_back(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    edit_items(client, set_id, shoot.pictures)

    assert client.put(f"/api/photo-sets/{set_id}/vault", json={"vault": True}).status_code == 204
    assert set_ids(client) == []
    assert client.get(f"/api/photo-sets/{set_id}").status_code == 404

    assert client.put(f"/api/photo-sets/{set_id}/vault", json={"vault": False}).status_code == 404

    hide_for_caller(client, "photo_set", set_id, hidden=False)
    assert set_ids(client) == [set_id]


def test_a_tag_goes_on_a_set_and_comes_off_again(client: TestClient) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    tag_id = client.post("/api/tags", json={"name": "dusk"}).json()["id"]

    assert client.get(f"/api/photo-sets/{set_id}/tags").json() == []
    on = client.post(f"/api/photo-sets/{set_id}/tags", json={"tag_id": tag_id})
    assert [tag["id"] for tag in on.json()] == [tag_id]

    off = client.post(f"/api/photo-sets/{set_id}/tags", json={"tag_id": tag_id, "add": False})
    assert off.json() == []


def test_a_guest_cannot_tag_a_set(client: TestClient) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    tag_id = client.post("/api/tags", json={"name": "dusk"}).json()["id"]
    sign_in(client, "guest")
    assert client.post(f"/api/photo-sets/{set_id}/tags", json={"tag_id": tag_id}).status_code == 403


def test_taking_out_something_that_was_never_in_changes_nothing(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    edit_items(client, set_id, [shoot.first])
    assert edit_items(client, set_id, [shoot.second], remove=True).json()["changed"] == 0
    assert contents(client, set_id) == [shoot.first]


def test_a_moment_of_a_clip_can_be_the_cover(client: TestClient, shoot: Shoot) -> None:
    sign_in(client)
    set_id = make_set(client, "Shoot")
    edit_items(client, set_id, [shoot.clip])

    written = client.put(
        f"/api/photo-sets/{set_id}/cover", json={"asset_id": shoot.clip, "at_ms": 4200}
    )

    assert written.status_code == 200, written.text
    assert written.json()["cover_asset_id"] == shoot.clip


def test_a_picture_from_outside_the_library_can_be_uploaded_and_read_back(
    client: TestClient,
) -> None:
    sign_in(client)
    set_id = make_set(client, "Shoot")

    sent = client.post(
        f"/api/photo-sets/{set_id}/cover-picture",
        files={"file": ("chosen.png", a_png(), "image/png")},
    )

    assert sent.status_code == 200, sent.text
    assert sent.json()["cover_upload_id"] is not None
    assert sent.json()["cover_asset_id"] is None

    served = client.get(f"/api/photo-sets/{set_id}/cover")

    assert served.status_code == 200
    assert served.headers["content-type"] == "image/jpeg"
    assert served.content.startswith(b"\xff\xd8\xff"), "what is served is a JPEG Sift wrote"


def test_bytes_that_are_not_a_picture_are_refused(client: TestClient) -> None:
    sign_in(client)
    set_id = make_set(client, "Shoot")

    sent = client.post(
        f"/api/photo-sets/{set_id}/cover-picture",
        files={"file": ("chosen.png", b"this is a sentence, not a picture", "image/png")},
    )

    assert sent.status_code == 400


def test_a_set_with_no_cover_serves_a_404(client: TestClient) -> None:
    sign_in(client)
    set_id = make_set(client, "Shoot")

    assert client.get(f"/api/photo-sets/{set_id}/cover").status_code == 404
    assert client.get(f"/api/photo-sets/{NEVER_EXISTED}/cover").status_code == 404


def test_uploading_onto_a_set_that_is_not_there_is_a_404(client: TestClient) -> None:
    sign_in(client)

    sent = client.post(
        f"/api/photo-sets/{NEVER_EXISTED}/cover-picture",
        files={"file": ("chosen.png", a_png(), "image/png")},
    )

    assert sent.status_code == 404


def test_a_pinned_set_comes_first_whatever_the_wall_is_sorted_by(client: TestClient) -> None:
    sign_in(client)
    make_set(client, "Ada")
    last = make_set(client, "Zoetrope")

    answer = client.put(f"/api/photo-sets/{last}/pin", json={"pinned": True})
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"pinned": True}

    def wall(sort: str) -> list[str]:
        listed = client.get("/api/photo-sets", params={"sort": sort, "limit": 50})
        assert listed.status_code == 200, listed.text
        return [one["name"] for one in listed.json()["items"]]

    assert wall("name_az")[0] == "Zoetrope"
    assert wall("newest")[0] == "Zoetrope"

    assert client.put(f"/api/photo-sets/{last}/pin", json={"pinned": False}).json() == {
        "pinned": False
    }
    assert wall("name_az") == ["Ada", "Zoetrope"]


def test_a_pin_is_refused_for_a_set_that_is_not_there(client: TestClient) -> None:
    sign_in(client)

    assert (
        client.put(f"/api/photo-sets/{NEVER_EXISTED}/pin", json={"pinned": True}).status_code == 404
    )


def test_a_pin_does_not_float_a_file_out_of_the_sequence_it_is_in(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client)
    set_id = make_set(client, "Shoot")
    ordered = [shoot.first, shoot.second, shoot.clip]
    edit_items(client, set_id, ordered)
    assert contents(client, set_id) == ordered, "the set did not start in the order it was given"

    assert client.put(f"/api/assets/{shoot.clip}/pin", json={"pinned": True}).status_code == 200

    assert contents(client, set_id) == ordered, (
        "a pin floated a file out of the sequence somebody numbered"
    )

    curated = client.get("/api/assets", params={"limit": 50, "pinned_first": True})
    assert curated.status_code == 200, curated.text
    assert next(one["id"] for one in curated.json()["items"]) == shoot.clip


def test_a_prefix_narrows_the_wall_of_sets(client: TestClient) -> None:
    sign_in(client)
    make_set(client, "Alpha")
    make_set(client, "Beta")

    def names(prefix: str) -> list[str]:
        answer = client.get(
            "/api/photo-sets", params={"sort": "name_az", "limit": 50, "prefix": prefix}
        )
        assert answer.status_code == 200, answer.text
        return [one["name"] for one in answer.json()["items"]]

    assert names("") == ["Alpha", "Beta"]
    assert names("al") == ["Alpha"]
    assert names("_") == []


def test_the_photo_sets_wall_can_be_opened_where_it_was_left(client: TestClient) -> None:
    sign_in(client)
    for name in ("Alpha", "Beta", "Gamma", "Delta"):
        make_set(client, name)

    every = client.get("/api/photo-sets", params={"sort": "name_az", "limit": 50}).json()
    ordered = [one["id"] for one in every["items"]]
    assert len(ordered) == 4

    landed = client.get(
        "/api/photo-sets", params={"sort": "name_az", "limit": 2, "from": ordered[2]}
    ).json()

    assert [one["id"] for one in landed["items"]] == ordered[2:4]
    assert landed["offset"] == 2, "the answer says where it landed, so the pager can say so too"
    assert landed["total"] == every["total"], "anchoring narrows nothing"


def test_a_sets_position_is_read_in_the_order_the_page_is_taken_in(client: TestClient) -> None:
    sign_in(client)
    for name in ("Alpha", "Beta", "Gamma", "Delta"):
        make_set(client, name)

    backwards = client.get("/api/photo-sets", params={"sort": "name_za", "limit": 50}).json()
    ordered = [one["id"] for one in backwards["items"]]

    landed = client.get(
        "/api/photo-sets", params={"sort": "name_za", "limit": 2, "from": ordered[2]}
    ).json()

    assert landed["offset"] == 2, "the position was read in the reversed order, not the default"
    assert [one["id"] for one in landed["items"]] == ordered[2:4]


def test_an_anchor_that_resolves_to_nothing_serves_the_first_page(client: TestClient) -> None:
    sign_in(client)
    for name in ("Alpha", "Beta"):
        make_set(client, name)

    first = client.get("/api/photo-sets", params={"sort": "name_az", "limit": 50}).json()
    stale = client.get(
        "/api/photo-sets", params={"sort": "name_az", "limit": 50, "from": NEVER_EXISTED}
    ).json()

    assert stale["offset"] == 0
    assert [one["id"] for one in stale["items"]] == [one["id"] for one in first["items"]]


def test_a_photo_set_listing_names_an_uploaded_cover_so_it_is_kept(client: TestClient) -> None:
    sign_in(client)
    thing = make_set(client, "Shoot")
    sent = client.post(
        f"/api/photo-sets/{thing}/cover-picture",
        files={"file": ("chosen.png", a_png(), "image/png")},
    )
    assert sent.status_code == 200, sent.text

    listed = client.get("/api/photo-sets")
    assert listed.status_code == 200, listed.text
    row = next(one for one in listed.json()["items"] if one["id"] == thing)
    assert row["art"], "the wall row carries the account's token"
    served = client.get(
        f"/api/photo-sets/{thing}/cover", params={"v": f"{row['art']}.{row['cover_upload_id']}"}
    )

    assert served.status_code == 200
    assert "immutable" in served.headers["cache-control"]


def test_renaming_a_set_to_the_name_it_has_records_nothing(client: TestClient) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")

    assert client.put(f"/api/photo-sets/{set_id}", json={"name": "Beach shoot"}).status_code == 200
    assert read(db_path(client), "SELECT id FROM workbench_decisions WHERE verb = 'renamed'") == []


def test_a_set_gone_before_the_write_is_answered_as_missing_and_records_nothing(
    client: TestClient,
) -> None:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    actor = Actor.user("someone")
    written_before = read(db_path(client), "SELECT id FROM workbench_decisions", ())

    async def go() -> list[object]:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            content = ContentStore(database, settings)
            service = PhotoSetService(database, Repository(database, content))
            answers: list[object] = [
                await service.rename(NEVER_EXISTED, "Dusk", actor=actor),
                await service.set_notes(NEVER_EXISTED, "a note", actor=actor),
                await service.set_cover(NEVER_EXISTED, None, actor=actor),
            ]
            await service.delete(NEVER_EXISTED, actor=actor)
            return answers
        finally:
            await database.close()

    assert asyncio.run(go()) == [None, None, None]
    assert read(db_path(client), "SELECT id FROM workbench_decisions", ()) == written_before
