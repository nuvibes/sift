# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.ids import new_id
from sift.kernel.jobs import worker_pool
from sift.main import create_app
from sift.slices.search.tests.conftest import (
    EPOCH,
    World,
    db_path,
    found,
    read,
    sign_in,
    submit,
    write,
)
from sift.testing.eventually import until_here


def _running(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    return TestClient(create_app())


_INDEXED_ROOT = "01JZZZINDEXROOTZZZZZZZZZZZ"


def _add(client: TestClient, name: str) -> str:
    asset_id = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT OR IGNORE INTO library_roots (id, name, abs_path, created_at) "
                "VALUES (?, 'indexed', '/indexed', ?)",
                (_INDEXED_ROOT, EPOCH),
            ),
            (
                "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename, "
                "added_at) VALUES (?, ?, 'video', 1, ?, ?)",
                (asset_id, f"digest-{name}", f"{name}.mp4", EPOCH),
            ),
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, "
                "filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, NULL, ?, ?, ?, ?)",
                (new_id(), asset_id, _INDEXED_ROOT, f"{name}.mp4", f"{name}.mp4", EPOCH, EPOCH),
            ),
        ],
    )
    return asset_id


def _wait_for(client: TestClient, term: str) -> list[str]:

    def ids() -> list[str]:
        submit(client, term)
        return found(client, q=term)[0]

    return until_here(ids, f"{term} is findable")


@pytest.mark.indexes_itself
@pytest.mark.starts_empty
def test_a_booted_application_indexes_the_library_it_finds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()

    try:
        with TestClient(create_app()) as first:
            sign_in(first, "admin", who="lays-it-down")
            asset_id = _add(first, "alreadyhere")
            path = db_path(first)
    finally:
        get_settings.cache_clear()

    worker_pool._HANDLERS.clear()
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as second:
            assert db_path(second) == path, "the second application opened a different database"
            sign_in(second, "admin", who="finds-it")
            assert _wait_for(second, "alreadyhere") == [asset_id], (
                "starting up did not index the library that was already there"
            )
    finally:
        get_settings.cache_clear()


@pytest.mark.indexes_itself
def test_an_asset_added_while_running_becomes_findable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _running(tmp_path, monkeypatch)
    try:
        with client:
            sign_in(client, "admin", who="adds-later")

            settled = _add(client, "beforeboot")
            assert _wait_for(client, "beforeboot") == [settled], "the boot pass never ran"

            later = _add(client, "addedlater")
            assert _wait_for(client, "addedlater") == [later], (
                "an asset added while running never became findable"
            )
    finally:
        get_settings.cache_clear()


@pytest.mark.indexes_itself
def test_an_idle_library_queues_no_work_at_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _running(tmp_path, monkeypatch)
    try:
        with client:
            sign_in(client, "admin", who="idles")

            asset_id = _add(client, "settled")
            assert _wait_for(client, "settled") == [asset_id]

            for _ in range(5):
                submit(client, "settled")
                found(client, q="settled")
                submit(client, "nothing at all")
                found(client, q="nothing at all")
            time.sleep(0.5)

            queued = read(
                db_path(client),
                "SELECT id FROM jobs WHERE type = 'fts_reindex' AND state = 'queued'",
            )
            assert queued == [], "an idle library is still queueing reindex work"
    finally:
        get_settings.cache_clear()


def test_a_search_can_be_saved_named_and_read_back(client: TestClient, world: World) -> None:
    sign_in(client, "admin")

    assert (
        client.post(
            "/api/search/saved", json={"name": "Beach clips", "query": "tags:beach type:video"}
        ).status_code
        == 204
    )

    body = client.get("/api/search/saved").json()
    assert len(body["items"]) == 1
    assert body["items"][0]["name"] == "Beach clips"
    assert body["items"][0]["query"] == "tags:beach type:video"
    assert body["items"][0]["id"]


def test_saving_under_a_used_name_replaces_the_query_rather_than_duplicating(
    client: TestClient, world: World
) -> None:
    sign_in(client, "admin")
    client.post("/api/search/saved", json={"name": "Beach clips", "query": "tags:beach"})
    client.post("/api/search/saved", json={"name": "Beach clips", "query": "tags:beach rating:4"})

    body = client.get("/api/search/saved").json()
    assert len(body["items"]) == 1
    assert body["items"][0]["query"] == "tags:beach rating:4"


def test_an_account_may_not_keep_more_saved_searches_than_the_cap(
    client: TestClient, world: World
) -> None:
    from sift.slices.search.service import MAX_SAVED_SEARCHES

    sign_in(client, "admin")
    for index in range(MAX_SAVED_SEARCHES):
        assert (
            client.post(
                "/api/search/saved", json={"name": f"Search {index}", "query": "tags:beach"}
            ).status_code
            == 204
        )

    full = client.post("/api/search/saved", json={"name": "One more", "query": "tags:beach"})
    assert full.status_code == 409
    assert full.json()["detail"] == (
        f"You can have up to {MAX_SAVED_SEARCHES} saved filters. Delete one to save another."
    )
    assert full.headers.get("Sift-Said") == "words"

    assert (
        client.post(
            "/api/search/saved", json={"name": "Search 0", "query": "tags:sunset"}
        ).status_code
        == 204
    )
    assert len(client.get("/api/search/saved").json()["items"]) == MAX_SAVED_SEARCHES


def test_a_saved_search_can_be_deleted(client: TestClient, world: World) -> None:
    sign_in(client, "admin")
    client.post("/api/search/saved", json={"name": "Keep", "query": "tags:beach"})
    saved_id = client.get("/api/search/saved").json()["items"][0]["id"]

    assert client.delete(f"/api/search/saved/{saved_id}").status_code == 204
    assert client.get("/api/search/saved").json()["items"] == []


def test_saved_searches_belong_to_the_account_that_made_them(
    client: TestClient, world: World
) -> None:
    sign_in(client, "admin")
    client.post("/api/search/saved", json={"name": "Private", "query": "tags:beach"})
    admin_id = client.get("/api/search/saved").json()["items"][0]["id"]

    sign_in(client, "guest")
    assert client.get("/api/search/saved").json()["items"] == []
    assert client.delete(f"/api/search/saved/{admin_id}").status_code == 204

    sign_in(client, "admin")
    assert len(client.get("/api/search/saved").json()["items"]) == 1


def test_renaming_a_saved_search_keeps_the_query_it_points_at(
    client: TestClient, world: World
) -> None:
    sign_in(client, "admin")
    client.post("/api/search/saved", json={"name": "Beach clips", "query": "tags:beach type:video"})
    saved_id = client.get("/api/search/saved").json()["items"][0]["id"]

    assert client.patch(f"/api/search/saved/{saved_id}", json={"name": "Summer"}).status_code == 204

    body = client.get("/api/search/saved").json()
    assert len(body["items"]) == 1
    assert body["items"][0]["name"] == "Summer"
    assert body["items"][0]["query"] == "tags:beach type:video"


def test_one_account_cannot_rename_anothers_saved_search(client: TestClient, world: World) -> None:
    sign_in(client, "admin")
    client.post("/api/search/saved", json={"name": "Private", "query": "tags:beach"})
    admin_id = client.get("/api/search/saved").json()["items"][0]["id"]

    sign_in(client, "guest")
    assert client.patch(f"/api/search/saved/{admin_id}", json={"name": "Mine"}).status_code == 404

    sign_in(client, "admin")
    kept = client.get("/api/search/saved").json()["items"][0]
    assert kept["name"] == "Private"
    assert kept["query"] == "tags:beach"


def test_renaming_a_saved_search_that_is_not_there_is_a_plain_not_found(
    client: TestClient, world: World
) -> None:
    sign_in(client, "admin")
    assert client.patch("/api/search/saved/nope", json={"name": "x"}).status_code == 404


def test_renaming_onto_a_name_already_used_is_refused_rather_than_merging(
    client: TestClient, world: World
) -> None:
    sign_in(client, "admin")
    client.post("/api/search/saved", json={"name": "Beach", "query": "tags:beach"})
    client.post("/api/search/saved", json={"name": "Summer", "query": "tags:sun"})
    beach = next(
        item["id"]
        for item in client.get("/api/search/saved").json()["items"]
        if item["name"] == "Beach"
    )

    clash = client.patch(f"/api/search/saved/{beach}", json={"name": "Summer"})

    assert clash.status_code == 409
    assert clash.json()["detail"] == 'You already have a saved filter called "Summer".'
    assert clash.headers.get("Sift-Said") == "words"
    kept = {item["name"]: item["query"] for item in client.get("/api/search/saved").json()["items"]}
    assert kept == {"Beach": "tags:beach", "Summer": "tags:sun"}


def test_a_renamed_saved_search_still_needs_a_name(client: TestClient, world: World) -> None:
    sign_in(client, "admin")
    client.post("/api/search/saved", json={"name": "Keep", "query": "tags:beach"})
    saved_id = client.get("/api/search/saved").json()["items"][0]["id"]

    assert client.patch(f"/api/search/saved/{saved_id}", json={"name": ""}).status_code == 422
    assert client.patch(f"/api/search/saved/{saved_id}", json={"name": "   "}).status_code == 422


def test_a_kept_filter_says_which_wall_it_is_about(client: TestClient, world: World) -> None:
    sign_in(client, "admin")
    client.post(
        "/api/search/saved", json={"name": "Tall ones", "query": "hair=brown", "kind": "person"}
    )
    client.post("/api/search/saved", json={"name": "Long ones", "query": "duration:20m+"})

    kept = {item["name"]: item["kind"] for item in client.get("/api/search/saved").json()["items"]}

    assert kept == {"Tall ones": "person", "Long ones": "asset"}


def test_one_name_on_two_walls_is_two_filters(client: TestClient, world: World) -> None:
    sign_in(client, "admin")
    client.post("/api/search/saved", json={"name": "Favourites", "query": "fav:yes"})
    client.post(
        "/api/search/saved", json={"name": "Favourites", "query": "mine=yes", "kind": "person"}
    )

    items = client.get("/api/search/saved").json()["items"]
    assert {(one["kind"], one["query"]) for one in items} == {
        ("asset", "fav:yes"),
        ("person", "mine=yes"),
    }

    client.post("/api/search/saved", json={"name": "Favourites", "query": "fav:yes tags:beach"})
    items = client.get("/api/search/saved").json()["items"]
    assert len(items) == 2
    assert {one["query"] for one in items} == {"fav:yes tags:beach", "mine=yes"}


def test_a_filter_cannot_be_kept_on_a_wall_that_does_not_exist(
    client: TestClient, world: World
) -> None:
    sign_in(client, "admin")

    refused = client.post(
        "/api/search/saved", json={"name": "Nowhere", "query": "fav:yes", "kind": "sculpture"}
    )

    assert refused.status_code == 422
    assert client.get("/api/search/saved").json()["items"] == []


def test_a_name_is_free_on_another_wall_when_a_rename_asks_for_it(
    client: TestClient, world: World
) -> None:
    sign_in(client, "admin")
    client.post("/api/search/saved", json={"name": "Long ones", "query": "duration:20m+"})
    client.post(
        "/api/search/saved", json={"name": "Everyone", "query": "mine=yes", "kind": "person"}
    )
    theirs = next(
        one["id"]
        for one in client.get("/api/search/saved").json()["items"]
        if one["kind"] == "person"
    )

    assert (
        client.patch(f"/api/search/saved/{theirs}", json={"name": "Long ones"}).status_code == 204
    )

    kept = {(one["kind"], one["name"]) for one in client.get("/api/search/saved").json()["items"]}
    assert kept == {("asset", "Long ones"), ("person", "Long ones")}


def test_a_saved_search_needs_a_name(client: TestClient, world: World) -> None:
    sign_in(client, "admin")
    assert client.post("/api/search/saved", json={"name": "", "query": "x"}).status_code == 422
    assert client.post("/api/search/saved", json={"name": "   ", "query": "x"}).status_code == 422
