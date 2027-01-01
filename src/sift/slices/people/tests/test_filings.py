# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi.testclient import TestClient

from sift.kernel import site_icons
from sift.kernel.access import (
    MADE_BY_A_PERSON,
    link_username_to_asset,
    seed_site_username,
)
from sift.kernel.db import Database
from sift.slices.people.tests.conftest import (
    NEVER_EXISTED,
    Library,
    db_path,
    make_username,
    read,
    share,
    sign_in,
    write,
)


def make_site(client: TestClient, name: str) -> str:
    response = client.post("/api/sites", json={"name": name})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def file_under(client: TestClient, asset_ids: list[str], site_ids: list[str]):  # type: ignore[no-untyped-def]
    return client.post(
        "/api/assets/sites",
        json={"asset_ids": asset_ids, "site_ids": site_ids},
    )


def unfile_from(client: TestClient, asset_ids: list[str], site_ids: list[str]):  # type: ignore[no-untyped-def]
    return client.post(
        "/api/assets/sites",
        json={"asset_ids": asset_ids, "site_ids": site_ids, "add": False},
    )


def seed_site(client: TestClient, name: str) -> str:
    import asyncio

    async def run() -> str:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            site_id, _ = await seed_site_username(
                database, site=name, name="poster", made=MADE_BY_A_PERSON
            )
            return site_id
        finally:
            await database.close()

    return asyncio.run(run())


def filings(client: TestClient, asset_id: str) -> list[dict[str, object]]:
    response = client.get(f"/api/assets/{asset_id}/filings")
    assert response.status_code == 200, response.text
    return list(response.json())


def _files_on(client: TestClient, site_id: str) -> int:
    listed = client.get("/api/sites").json()["items"]
    return int(next(row["asset_count"] for row in listed if row["id"] == site_id))


def _link(client: TestClient, asset_id: str, username_id: str) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT OR IGNORE INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
                (asset_id, username_id),
            )
        ],
    )


def test_a_file_filed_under_a_site_says_so_on_itself(client: TestClient, library: Library) -> None:
    sign_in(client)
    site = make_site(client, "Vimeo")

    assert file_under(client, [library.shared], [site]).status_code == 200

    listed = filings(client, library.shared)
    assert [(row["site"], row["username"]) for row in listed] == [("Vimeo", None)]
    assert listed[0]["site_id"] == site
    assert listed[0]["username_id"]


def test_a_filing_a_stash_box_made_names_the_box(client: TestClient, library: Library) -> None:
    sign_in(client)
    by_box = make_username(client, "Vimeo", "")
    by_hand = make_username(client, "Dailymotion", "")
    _link(client, library.shared, by_box)
    _link(client, library.shared, by_hand)
    write(
        db_path(client),
        [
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
            (
                "UPDATE asset_usernames SET source = 'stash_box'"
                " WHERE asset_id = ? AND username_id = ?",
                (library.shared, by_box),
            ),
        ],
    )

    listed = filings(client, library.shared)

    assert {row["site"]: (row["source"], row["source_name"]) for row in listed} == {
        "Vimeo": ("stash_box", "StashDB"),
        "Dailymotion": (None, None),
    }


def test_a_file_nobody_filed_is_filed_under_nothing(client: TestClient, library: Library) -> None:
    sign_in(client)

    assert filings(client, library.shared) == []


def test_the_filing_can_be_taken_off_again(client: TestClient, library: Library) -> None:
    sign_in(client)
    site = make_site(client, "Vimeo")
    file_under(client, [library.shared], [site])
    username = str(filings(client, library.shared)[0]["username_id"])

    removed = client.delete(f"/api/assets/{library.shared}/filings/{username}")

    assert removed.status_code == 204, removed.text
    assert filings(client, library.shared) == []


def test_taking_a_filing_off_takes_the_file_off_the_site(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    site = make_site(client, "Vimeo")
    file_under(client, [library.shared], [site])
    username = str(filings(client, library.shared)[0]["username_id"])
    assert _files_on(client, site) == 1

    client.delete(f"/api/assets/{library.shared}/filings/{username}")

    assert _files_on(client, site) == 0


def test_taking_off_the_unattributed_filing_keeps_the_username_that_posted_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    posted_by = make_username(client, "Vimeo", "alice")
    _link(client, library.shared, posted_by)
    site = str(client.get("/api/sites").json()["items"][0]["id"])
    file_under(client, [library.shared], [site])

    listed = filings(client, library.shared)
    assert sorted(str(row["username"] or "") for row in listed) == ["", "alice"]
    unattributed = next(row for row in listed if row["username"] is None)

    client.delete(f"/api/assets/{library.shared}/filings/{unattributed['username_id']}")

    assert [(row["site"], row["username"]) for row in filings(client, library.shared)] == [
        ("Vimeo", "alice")
    ]


def test_taking_off_a_filing_that_is_already_gone_is_quiet(
    client: TestClient, library: Library
) -> None:
    sign_in(client)

    removed = client.delete(f"/api/assets/{library.shared}/filings/{NEVER_EXISTED}")

    assert removed.status_code == 204, removed.text


def test_a_file_this_user_cannot_see_is_a_404_either_way(
    client: TestClient, library: Library
) -> None:
    sign_in(client)

    assert client.get(f"/api/assets/{NEVER_EXISTED}/filings").status_code == 404
    assert client.delete(f"/api/assets/{NEVER_EXISTED}/filings/{NEVER_EXISTED}").status_code == 404


def test_a_site_in_the_vault_conceals_the_FILE_rather_than_hiding_the_chip(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    site = make_site(client, "Vimeo")
    file_under(client, [library.shared], [site])
    assert client.put(f"/api/sites/{site}/vault", json={"vault": True}).status_code == 204

    refused = client.get(f"/api/assets/{library.shared}/filings")

    assert refused.status_code == 423, refused.text


def test_a_guest_may_read_where_a_file_came_from_and_may_not_change_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    site = make_site(client, "Vimeo")
    file_under(client, [library.shared], [site])
    username = str(filings(client, library.shared)[0]["username_id"])
    guest = sign_in(client, "guest", who="two")
    share(client, library.shared, guest)

    assert client.get(f"/api/assets/{library.shared}/filings").status_code == 200
    assert client.delete(f"/api/assets/{library.shared}/filings/{username}").status_code == 403


def test_a_filing_carries_what_names_its_sites_cover(client: TestClient, library: Library) -> None:
    sign_in(client)
    site = make_site(client, "Marrowvale Studios")
    assert file_under(client, [library.shared], [site]).status_code == 200
    chosen = client.put(
        f"/api/sites/{site}/cover", json={"asset_id": library.shared, "at_ms": 4200}
    )
    assert chosen.status_code == 200, chosen.text

    (row,) = filings(client, library.shared)
    assert (row["cover_asset_id"], row["cover_at_ms"], row["cover_upload_id"]) == (
        library.shared,
        4200,
        None,
    )
    assert row["art"]
    assert row["icon"] == site_icons.icon_token(None, "Marrowvale Studios")
    wall = next(one for one in client.get("/api/sites").json()["items"] if one["id"] == site)
    assert {key: row[key] for key in _COVER} == {key: wall[key] for key in _COVER}


_COVER = ("art", "cover_asset_id", "cover_upload_id", "cover_at_ms", "icon")


def test_a_filing_whose_site_was_deleted_is_still_listed(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    posted_by = make_username(client, "Vimeo", "alice")
    _link(client, library.shared, posted_by)
    write(db_path(client), [("DELETE FROM sites", ())])

    assert [(row["site"], row["username"]) for row in filings(client, library.shared)] == [
        (None, "alice")
    ]
    (row,) = filings(client, library.shared)
    assert all(row[key] is None for key in _COVER)


def test_reading_the_filings_of_a_file_is_the_same_list_the_download_wrote(
    client: TestClient, library: Library
) -> None:
    import asyncio

    async def run() -> str:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            _, username_id = await seed_site_username(
                database, site="OnlyFans", name="bob", made=MADE_BY_A_PERSON
            )
            await link_username_to_asset(database, asset_id=library.shared, username_id=username_id)
            return username_id
        finally:
            await database.close()

    sign_in(client)
    username_id = asyncio.run(run())

    assert [
        (row["username_id"], row["site"], row["username"])
        for row in filings(client, library.shared)
    ] == [(username_id, "OnlyFans", "bob")]
    assert read(db_path(client), "SELECT * FROM asset_usernames")


def test_a_selection_comes_off_a_site_in_one_request(client: TestClient, library: Library) -> None:
    sign_in(client)
    site = seed_site(client, "Harbour")
    assert file_under(client, [library.shared, library.private], [site]).status_code == 200
    assert _files_on(client, site) == 2

    taken = unfile_from(client, [library.shared, library.private], [site])

    assert taken.status_code == 200, taken.text
    assert taken.json()["changed"] == 2
    assert _files_on(client, site) == 0
    assert filings(client, library.shared) == []


def test_taking_a_file_off_a_site_leaves_the_site_and_its_other_files(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    site = seed_site(client, "Harbour")
    file_under(client, [library.shared, library.private], [site])

    unfile_from(client, [library.shared], [site])

    assert _files_on(client, site) == 1
    assert [row["site"] for row in filings(client, library.private)] == ["Harbour"]
    listed = client.get("/api/sites").json()["items"]
    assert [row["id"] for row in listed if row["id"] == site] == [site]


def test_taking_a_file_off_a_site_it_was_never_on_changes_nothing(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    site = seed_site(client, "Harbour")

    taken = unfile_from(client, [library.shared], [site])

    assert taken.status_code == 200, taken.text
    assert filings(client, library.shared) == []


def test_a_guest_may_not_take_a_file_off_a_site(client: TestClient, library: Library) -> None:
    sign_in(client)
    site = seed_site(client, "Harbour")
    file_under(client, [library.shared], [site])

    sign_in(client, "guest")
    share(client, library.shared, sign_in(client, "guest"))

    assert unfile_from(client, [library.shared], [site]).status_code == 403
