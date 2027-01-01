# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from sift.kernel.access import (
    MADE_BY_A_PERSON,
    Repository,
    link_username_to_asset,
    seed_site_username,
)
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.people.service import PeopleService
from sift.slices.people.tests.conftest import (
    NEVER_EXISTED,
    Library,
    assign,
    db_path,
    grant_on,
    make_person,
    make_username,
    read,
    sign_in,
    write,
)
from sift.testing.fixtures import Actors, World


def _seed_like_a_download(path: Path, *, site: str, name: str, asset_id: str) -> str:

    async def run() -> str:
        database = Database(path, readers=1)
        await database.connect()
        try:
            _, username_id = await seed_site_username(
                database, site=site, name=name, made=MADE_BY_A_PERSON
            )
            await link_username_to_asset(database, asset_id=asset_id, username_id=username_id)
            return username_id
        finally:
            await database.close()

    return asyncio.run(run())


def _receipts(client: TestClient) -> list[object]:
    rows = read(
        db_path(client), "SELECT id FROM workbench_decisions WHERE queue = 'people_on_files'"
    )
    assert len(rows) == 1
    return [row["id"] for row in rows]


def test_assigning_a_person_moves_no_file(client: TestClient, library: Library) -> None:
    sign_in(client)
    person = make_person(client, "Jane Doe")

    before_bytes = library.path_of("shared").read_bytes()
    before_locations = read(db_path(client), "SELECT * FROM asset_locations ORDER BY id")

    response = assign(client, [library.shared], [person])

    assert response.status_code == 200, response.text
    assert response.json() == {
        "changed": 1,
        "skipped": 0,
        "reason": None,
        "reason_many": None,
        "vault_locked": False,
        "only": {"id": library.shared, "name": "shared.mp4"},
        "decision_ids": _receipts(client),
        "faces": 0,
        "person": None,
        "job_id": None,
    }

    assert library.path_of("shared").exists()
    assert library.path_of("shared").read_bytes() == before_bytes
    assert read(db_path(client), "SELECT * FROM asset_locations ORDER BY id") == before_locations
    assert sorted(p.name for p in (library.media / "clips").iterdir()) == [
        "private.mp4",
        "shared.mp4",
    ]


def test_assigning_the_same_person_twice_changes_nothing_the_second_time(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    person = make_person(client, "Jane Doe")

    assert assign(client, [library.shared], [person]).json() == {
        "changed": 1,
        "skipped": 0,
        "reason": None,
        "reason_many": None,
        "vault_locked": False,
        "only": {"id": library.shared, "name": "shared.mp4"},
        "decision_ids": _receipts(client),
        "faces": 0,
        "person": None,
        "job_id": None,
    }
    assert assign(client, [library.shared], [person]).json() == {
        "changed": 0,
        "skipped": 0,
        "reason": None,
        "reason_many": None,
        "vault_locked": False,
        "only": None,
        "decision_ids": [],
        "faces": 0,
        "person": None,
        "job_id": None,
    }


def test_a_person_can_be_taken_off_again(client: TestClient, library: Library) -> None:
    sign_in(client)
    person = make_person(client, "Jane Doe")
    assign(client, [library.shared], [person])

    done = assign(client, [library.shared], [person], add=False).json()

    assert len(done.pop("decision_ids")) == 1
    assert done == {
        "changed": 1,
        "skipped": 0,
        "reason": None,
        "reason_many": None,
        "vault_locked": False,
        "only": {"id": library.shared, "name": "shared.mp4"},
        "faces": 0,
        "job_id": None,
        "person": None,
    }
    assert client.get(f"/api/assets/{library.shared}/people").json() == []


def _count_of(client: TestClient, person_id: str) -> int:
    listed = client.get("/api/people").json()["items"]
    return int(next(row["asset_count"] for row in listed if row["id"] == person_id))


def test_taking_a_person_off_takes_the_file_off_their_count(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    person = make_person(client, "Jane Doe")
    assign(client, [library.shared], [person])
    assert _count_of(client, person) == 1

    assign(client, [library.shared], [person], add=False)

    assert _count_of(client, person) == 0


def test_one_unknown_asset_is_skipped_and_the_rest_are_assigned(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    person = make_person(client, "Jane Doe")

    response = assign(client, [library.shared, NEVER_EXISTED], [person])

    assert response.status_code == 200
    assert response.json() == {
        "changed": 1,
        "skipped": 1,
        "reason": "Sift couldn't find the file.",
        "reason_many": "Sift couldn't find the files.",
        "vault_locked": False,
        "only": {"id": library.shared, "name": "shared.mp4"},
        "decision_ids": _receipts(client),
        "faces": 0,
        "person": None,
        "job_id": None,
    }
    assert [row["name"] for row in client.get(f"/api/assets/{library.shared}/people").json()] == [
        "Jane Doe"
    ]


def test_a_selection_where_NOTHING_can_be_reached_writes_nothing_and_says_so(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    person = make_person(client, "Jane Doe")

    response = assign(client, [NEVER_EXISTED], [person])

    assert response.status_code == 200
    assert response.json() == {
        "changed": 0,
        "skipped": 1,
        "reason": "Sift couldn't find the file.",
        "reason_many": "Sift couldn't find the files.",
        "vault_locked": False,
        "only": None,
        "decision_ids": [],
        "faces": 0,
        "person": None,
        "job_id": None,
    }
    assert client.get(f"/api/assets/{library.shared}/people").json() == []


def test_one_unknown_person_fails_the_whole_call(client: TestClient, library: Library) -> None:
    sign_in(client)
    person = make_person(client, "Jane Doe")

    response = assign(client, [library.shared], [person, NEVER_EXISTED])

    assert response.status_code == 404
    assert client.get(f"/api/assets/{library.shared}/people").json() == []


def test_who_is_in_an_asset_comes_back_in_a_stable_order(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    zoe = make_person(client, "Zoe")
    alex = make_person(client, "Alex")
    assign(client, [library.shared], [zoe, alex])

    listed = client.get(f"/api/assets/{library.shared}/people").json()

    assert [person["name"] for person in listed] == ["Alex", "Zoe"]


def test_a_pass_that_named_somebody_says_which_pass_and_names_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    by_box = make_person(client, "Recognised Rosalind")
    by_folder = make_person(client, "Filed Fenella")
    by_username = make_person(client, "Resolved Rhona")
    assign(client, [library.shared], [by_box, by_folder, by_username])

    username = _seed_like_a_download(
        db_path(client), site="examplesite", name="rhona", asset_id=library.shared
    )
    marked = "UPDATE asset_people SET source = ? WHERE asset_id = ? AND person_id = ?"
    statements: list[tuple[str, tuple[object, ...]]] = [
        ("UPDATE usernames SET person_id = ? WHERE id = ?", (by_username, username)),
        (
            "INSERT INTO stash_boxes (id, name, endpoint, created_at)"
            " VALUES ('box', 'PMVStash', 'https://example.invalid/box', 0)",
            (),
        ),
        (
            "INSERT INTO asset_stash_box_matches"
            " (asset_id, box_id, remote_id, payload, grade, state, found_at, decided_at)"
            " VALUES (?, 'box', 'remote', '[]', 'certain', 'applied', 0, 1)",
            (library.shared,),
        ),
        (marked, ("stash_box", library.shared, by_box)),
        (marked, ("folder", library.shared, by_folder)),
        (marked, ("username", library.shared, by_username)),
    ]
    write(db_path(client), statements)

    listed = client.get(f"/api/assets/{library.shared}/people").json()

    assert {row["name"]: (row["source"], row["source_name"]) for row in listed} == {
        "Recognised Rosalind": ("stash_box", "PMVStash"),
        "Filed Fenella": ("folder", "its folder"),
        "Resolved Rhona": ("username", "rhona"),
    }
    assert all(row["automatic"] for row in listed)


def test_a_name_somebody_put_there_by_hand_is_named_by_nobody(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    by_hand = make_person(client, "Chosen Clemency")
    assign(client, [library.shared], [by_hand])
    recognised: list[tuple[str, tuple[object, ...]]] = [
        (
            "INSERT INTO stash_boxes (id, name, endpoint, created_at)"
            " VALUES ('box', 'StashDB', 'https://example.invalid/box', 0)",
            (),
        ),
        (
            "INSERT INTO asset_stash_box_matches"
            " (asset_id, box_id, remote_id, payload, grade, state, found_at, decided_at)"
            " VALUES (?, 'box', 'remote', '[]', 'certain', 'applied', 0, 1)",
            (library.shared,),
        ),
    ]
    write(db_path(client), recognised)

    listed = client.get(f"/api/assets/{library.shared}/people").json()

    assert [(row["automatic"], row["source"], row["source_name"]) for row in listed] == [
        (False, None, None)
    ]


def test_a_pass_this_version_has_never_heard_of_travels_without_a_name(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    somebody = make_person(client, "Inferred Isolde")
    assign(client, [library.shared], [somebody])
    write(
        db_path(client),
        [
            (
                "UPDATE asset_people SET source = ? WHERE asset_id = ? AND person_id = ?",
                ("a_pass_from_the_future", library.shared, somebody),
            )
        ],
    )

    listed = client.get(f"/api/assets/{library.shared}/people").json()

    assert [(row["automatic"], row["source"], row["source_name"]) for row in listed] == [
        (True, "a_pass_from_the_future", None)
    ]


def test_a_download_seeds_its_site_with_no_user_action(
    client: TestClient, library: Library
) -> None:
    sign_in(client)

    _seed_like_a_download(db_path(client), site="TikTok", name="@creator", asset_id=library.shared)

    sites = client.get("/api/sites").json()["items"]

    assert [one["name"] for one in sites] == ["TikTok"]


def test_a_second_download_from_one_username_does_not_duplicate_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client)

    first = _seed_like_a_download(
        db_path(client), site="TikTok", name="creator", asset_id=library.shared
    )
    second = _seed_like_a_download(
        db_path(client), site="TikTok", name="creator", asset_id=library.private
    )

    assert first == second
    assert len(client.get("/api/sites").json()["items"]) == 1
    assert len(client.get("/api/usernames").json()["items"]) == 1

    links = read(db_path(client), "SELECT * FROM asset_usernames WHERE username_id = ?", (first,))

    assert len(links) == 2, "one username, two files"


def test_a_download_and_the_screen_write_the_same_username(
    client: TestClient, library: Library
) -> None:
    sign_in(client)

    typed = make_username(client, "TikTok", "creator")
    seeded = _seed_like_a_download(
        db_path(client), site="TikTok", name="creator", asset_id=library.shared
    )

    assert typed == seeded


def _stamp_of(client: TestClient, user_id: str) -> int:
    rows = read(db_path(client), "SELECT cache_stamp FROM users WHERE id = ?", (user_id,))
    assert rows, "no such username"
    return int(str(rows[0]["cache_stamp"]))


def test_detaching_somebody_reaches_the_guest_that_person_was_shared_with(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    admin = sign_in(client)
    person_id = make_person(client, "Alex")
    assert assign(client, [library.shared], [person_id]).status_code == 200
    grant_on(client, "person", person_id, guest)
    before_guest = _stamp_of(client, guest)
    before_admin = _stamp_of(client, admin)

    assert assign(client, [library.shared], [person_id], add=False).status_code == 200

    assert _stamp_of(client, guest) > before_guest, (
        "the guest's picture addresses still work after the Person who reached them was detached"
    )
    assert _stamp_of(client, admin) == before_admin, (
        "the admin's whole grid was thrown away for a change to somebody else's access"
    )


def test_attaching_somebody_already_attached_costs_nobody_anything(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client)
    person_id = make_person(client, "Alex")
    assert assign(client, [library.shared], [person_id]).status_code == 200
    grant_on(client, "person", person_id, guest)
    before = _stamp_of(client, guest)

    assert assign(client, [library.shared], [person_id]).status_code == 200

    assert _stamp_of(client, guest) == before, "a repeated attach invalidated everybody's pictures"


def test_taking_a_person_off_is_remembered(client: TestClient, library: Library) -> None:
    sign_in(client)
    person = make_person(client, "Jane Doe")
    assert assign(client, [library.shared], [person]).status_code == 200

    assert assign(client, [library.shared], [person], add=False).status_code == 200
    refusals = read(
        db_path(client),
        "SELECT asset_id, person_id FROM asset_person_refusals",
    )
    assert refusals == [{"asset_id": library.shared, "person_id": person}]

    assert assign(client, [library.shared], [person]).status_code == 200
    assert read(db_path(client), "SELECT asset_id FROM asset_person_refusals") == []


def _file_under(client: TestClient, asset_ids: list[str], site_ids: list[str]):  # type: ignore[no-untyped-def]
    return client.post(
        "/api/assets/sites",
        json={"asset_ids": asset_ids, "site_ids": site_ids},
    )


def _site_id(client: TestClient, name: str) -> str:
    make_username(client, site=name, name="somebody")
    rows = read(db_path(client), "SELECT id FROM sites WHERE name = ?", (name,))
    return str(rows[0]["id"])


def test_filing_a_selection_where_NOTHING_can_be_reached_writes_nothing(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    site = _site_id(client, "Northlight")

    answer = _file_under(client, [NEVER_EXISTED], [site])

    assert answer.status_code == 200
    assert answer.json()["changed"] == 0
    assert answer.json()["skipped"] == 1


def test_filing_a_selection_under_a_site_moves_no_file(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    before = library.path_of("shared").read_bytes()
    locations = read(db_path(client), "SELECT * FROM asset_locations ORDER BY id")

    site = _site_id(client, "Northlight")
    answer = _file_under(client, [library.shared, library.private], [site])

    assert answer.status_code == 200, answer.text
    assert (answer.json()["changed"], answer.json()["only"]) == (2, None)
    assert library.path_of("shared").read_bytes() == before
    assert read(db_path(client), "SELECT * FROM asset_locations ORDER BY id") == locations


def test_a_file_filed_under_a_site_is_found_through_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    site = _site_id(client, "Northlight")

    _file_under(client, [library.shared], [site])

    rows = read(
        db_path(client),
        "SELECT au.asset_id FROM asset_usernames au"
        " JOIN usernames u ON u.id = au.username_id"
        " WHERE u.site_id = ? AND u.name = ''",
        (site,),
    )
    assert [row["asset_id"] for row in rows] == [library.shared]


def test_filing_the_same_files_twice_writes_one_row(client: TestClient, library: Library) -> None:
    sign_in(client)
    site = _site_id(client, "Northlight")

    _file_under(client, [library.shared], [site])
    _file_under(client, [library.shared], [site])

    rows = read(
        db_path(client),
        "SELECT au.asset_id FROM asset_usernames au"
        " JOIN usernames u ON u.id = au.username_id"
        " WHERE u.site_id = ? AND u.name = ''",
        (site,),
    )
    assert len(rows) == 1


def test_a_site_that_does_not_exist_files_nothing_at_all(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    site = _site_id(client, "Northlight")

    answer = _file_under(client, [library.shared], [site, NEVER_EXISTED])

    assert answer.status_code == 404
    assert read(db_path(client), "SELECT asset_id FROM asset_usernames") == []


def test_a_file_that_does_not_exist_is_skipped_and_the_rest_are_filed(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    site = _site_id(client, "Northlight")

    answer = _file_under(client, [library.shared, NEVER_EXISTED], [site])

    assert answer.status_code == 200
    assert answer.json()["skipped"] == 1
    assert [
        row["asset_id"] for row in read(db_path(client), "SELECT asset_id FROM asset_usernames")
    ] == [library.shared]


def test_the_count_is_files_rather_than_pairs(client: TestClient, library: Library) -> None:
    sign_in(client)
    one = _site_id(client, "Northlight")
    two = _site_id(client, "Mirrorbeam")

    answer = _file_under(client, [library.shared, library.private], [one, two])

    assert answer.json()["changed"] == 2


def test_a_site_press_counts_and_names_only_what_it_changed(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    site = _site_id(client, "Northlight")
    both = [library.shared, library.private]
    _file_under(client, [library.shared], [site])

    filed = _file_under(client, both, [site]).json()
    assert (filed["changed"], filed["skipped"], filed["only"]["id"]) == (1, 0, library.private)
    again = _file_under(client, both, [site]).json()
    assert (again["changed"], again["only"]) == (0, None)

    def off(asset_ids: list[str]) -> dict[str, Any]:
        body = {"asset_ids": asset_ids, "site_ids": [site], "add": False}
        answer: dict[str, Any] = client.post("/api/assets/sites", json=body).json()
        return answer

    off([library.shared])
    taken = off(both)
    assert (taken["changed"], taken["only"]["id"]) == (1, library.private)


async def _maker_of_site(database: Database, name: str) -> tuple[str, str | None, str | None]:
    row = await database.fetch_one(
        "SELECT created_by_kind, created_by_via, created_by_user_id FROM sites WHERE name = ?",
        (name,),
    )
    assert row is not None, f"no Site called {name}"
    return (row["created_by_kind"], row["created_by_via"], row["created_by_user_id"])


async def test_a_site_a_filing_invents_names_whoever_filed(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    service = PeopleService(temp_db, access)
    user_id = actors.admin.id

    await service.file_under_sites([world.solo], ["Northlight Group"], actor=Actor.user(user_id))
    await service.file_under_sites([world.solo], ["Quiet Studio"], actor=Actor.sift("folder"))

    assert await _maker_of_site(temp_db, "Northlight Group") == ("user", None, user_id)
    assert await _maker_of_site(temp_db, "Quiet Studio") == ("sift", "folder", None)


async def test_filing_nothing_under_nothing_opens_no_write(
    temp_db: Database, access: Repository
) -> None:
    service = PeopleService(temp_db, access)

    assert await service.file_under_sites([], ["Northlight"], actor=Actor.sift("folder")) == []
    assert (
        await service.file_under_sites(
            ["01HX0000000000000000000001"], [], actor=Actor.sift("folder")
        )
        == []
    )
