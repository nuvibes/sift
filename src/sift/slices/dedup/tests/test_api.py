# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import importlib
import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.access import Role, Viewer
from sift.kernel.access.catalog import (
    MADE_BY_A_PERSON,
    attribute_assets_recording_on,
    create_person_on,
)
from sift.kernel.config import get_settings
from sift.kernel.content.duplicates import DuplicateReads
from sift.kernel.db import Database
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.ids import new_id
from sift.kernel.settings_registry import get_registered
from sift.main import create_app
from sift.slices.auth import current_viewer
from sift.slices.dedup import MAX_DURATION_GAP_KEY
from sift.slices.dedup.service import DedupService, NotAllowed
from sift.slices.dedup.tests.conftest import NoneHeld
from sift.testing.auth import establish_session, hide_for_caller

dedup_router = importlib.import_module("sift.slices.dedup.router")
copies_router = importlib.import_module("sift.slices.dedup.copies_router")

pytestmark = pytest.mark.integration

_EPOCH = 1_700_000_000
PASSWORD = "A-Dedup-Test-Passw0rd!"

NEVER_EXISTED = "01HX0000000000000000000099"

_PHASH = "0f0f0f0f0f0f0f0f"
_NEAR = "0f0f0f0f0f0f0f0e"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as running:
        yield running


def db_path(client: TestClient) -> Path:
    return client.app.state.database.path  # type: ignore[attr-defined,no-any-return]


def write(path: Path, statements: list[tuple[str, tuple[object, ...]]]) -> None:

    async def run() -> None:
        database = Database(path, readers=1)
        await database.connect()
        try:
            for sql, params in statements:
                await database.execute(sql, params)
        finally:
            await database.close()

    asyncio.run(run())


def sign_in(client: TestClient, role: str) -> str:
    user_id, token, csrf = establish_session(
        db_path(client), role=role, username=f"dedup-{role}", password=PASSWORD
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


def seed_near_duplicate(client: TestClient) -> tuple[str, str]:
    root_id, folder_id = new_id(), new_id()
    first, second = new_id(), new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
                (root_id, "Videos", "/library/videos", _EPOCH),
            ),
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) "
                "VALUES (?, ?, NULL, '', 'Videos')",
                (folder_id, root_id),
            ),
            (
                "INSERT INTO assets (id, identity, media_type, phash, size_bytes, added_at) "
                "VALUES (?, ?, 'image', ?, 1000, ?)",
                (first, f"digest-{first}", _PHASH, _EPOCH),
            ),
            (
                "INSERT INTO assets (id, identity, media_type, phash, size_bytes, added_at) "
                "VALUES (?, ?, 'image', ?, 1000, ?)",
                (second, f"digest-{second}", _NEAR, _EPOCH),
            ),
            *[
                (
                    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, "
                    "filename, size_bytes, first_seen_at, last_seen_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 1000, ?, ?)",
                    (new_id(), asset_id, root_id, folder_id, name, name, _EPOCH, _EPOCH),
                )
                for asset_id, name in ((first, "first.jpg"), (second, "second.jpg"))
            ],
        ],
    )
    return first, second


def _another_near_duplicate(client: TestClient) -> tuple[str, str]:
    root_id, folder_id = new_id(), new_id()
    first, second = new_id(), new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
                (root_id, "More", "/library/more", _EPOCH),
            ),
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) "
                "VALUES (?, ?, NULL, '', 'More')",
                (folder_id, root_id),
            ),
            (
                "INSERT INTO assets (id, identity, media_type, phash, size_bytes, added_at) "
                "VALUES (?, ?, 'image', ?, 1000, ?)",
                (first, f"digest-{first}", "f0f0f0f0f0f0f0f0", _EPOCH),
            ),
            (
                "INSERT INTO assets (id, identity, media_type, phash, size_bytes, added_at) "
                "VALUES (?, ?, 'image', ?, 1000, ?)",
                (second, f"digest-{second}", "f0f0f0f0f0f0f0f1", _EPOCH),
            ),
            *[
                (
                    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, "
                    "filename, size_bytes, first_seen_at, last_seen_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 1000, ?, ?)",
                    (new_id(), asset_id, root_id, folder_id, name, name, _EPOCH, _EPOCH),
                )
                for asset_id, name in ((first, "third.jpg"), (second, "fourth.jpg"))
            ],
        ],
    )
    return first, second


def put_on_disk(client: TestClient, folder: Path) -> Callable[[], set[str]]:
    for name, files in (("Videos", ("first", "second")), ("More", ("third", "fourth"))):
        root = folder / name
        root.mkdir()
        for file in files:
            (root / f"{file}.jpg").write_bytes(b"x" * 1000)
        write(
            db_path(client),
            [("UPDATE library_roots SET abs_path = ? WHERE name = ?", (str(root), name))],
        )
    return lambda: {one.stem for one in folder.rglob("*.jpg")}


def measure_assets(client: TestClient, sizes: dict[str, tuple[int, int, int]]) -> None:
    write(
        db_path(client),
        [
            (
                "UPDATE assets SET size_bytes = ?, width = ?, height = ? WHERE id = ?",
                (size, width, height, asset_id),
            )
            for asset_id, (size, width, height) in sizes.items()
        ],
    )


def seed_exact_duplicate(client: TestClient) -> str:
    root_id, folder_id, asset_id = new_id(), new_id(), new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
                (root_id, "Videos", "/library/videos", _EPOCH),
            ),
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) "
                "VALUES (?, ?, NULL, '', 'Videos')",
                (folder_id, root_id),
            ),
            (
                "INSERT INTO assets (id, identity, media_type, phash, size_bytes, added_at) "
                "VALUES (?, ?, 'video', ?, 5000, ?)",
                (asset_id, f"digest-{asset_id}", _PHASH, _EPOCH),
            ),
            *[
                (
                    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, "
                    "filename, size_bytes, first_seen_at, last_seen_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 5000, ?, ?)",
                    (new_id(), asset_id, root_id, folder_id, name, name, _EPOCH, _EPOCH),
                )
                for name in ("one.mp4", "two.mp4")
            ],
        ],
    )
    return asset_id


def test_a_guest_cannot_see_the_review_queue(client: TestClient) -> None:
    sign_in(client, "guest")

    assert client.get("/api/dedup/groups").status_code == 403


def test_a_guest_cannot_see_what_could_be_reclaimed(client: TestClient) -> None:
    sign_in(client, "guest")

    assert client.get("/api/reclaim").status_code == 403


def test_a_guest_cannot_settle_a_group(client: TestClient) -> None:
    sign_in(client, "guest")
    body = {"groups": [{"ids": [NEVER_EXISTED], "keep": NEVER_EXISTED}]}

    assert client.post("/api/dedup/groups/confirm", json=body).status_code == 403
    assert client.post("/api/dedup/groups/dismiss", json=body).status_code == 403


def test_a_guest_cannot_release_a_copy(client: TestClient) -> None:
    sign_in(client, "guest")

    response = client.post(
        f"/api/reclaim/{NEVER_EXISTED}/release", json={"location_id": NEVER_EXISTED}
    )

    assert response.status_code == 403


def test_nobody_signed_in_is_refused_from_both_surfaces(client: TestClient) -> None:
    assert client.get("/api/dedup/groups").status_code in (401, 403)
    assert client.get("/api/reclaim").status_code in (401, 403)


def test_an_admin_sees_a_near_duplicate_as_one_group(client: TestClient) -> None:
    first, second = seed_near_duplicate(client)
    sign_in(client, "admin")

    scan(client)
    response = client.get("/api/dedup/groups")

    assert response.status_code == 200
    body = response.json()
    (group,) = body["groups"]
    assert {one["id"] for one in group["files"]} == {first, second}
    assert group["method"] == "phash"
    assert group["distance"] == 1
    assert group["too_big"] is False
    assert body["total"] == 1
    assert {one["where"] for one in group["files"]} == {
        os.sep.join(["/library/videos", "first.jpg"]),
        os.sep.join(["/library/videos", "second.jpg"]),
    }


def test_the_rule_marks_a_keeper_and_the_stored_setting_says_which(client: TestClient) -> None:
    first, second = seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)
    measure_assets(client, {first: (1000, 1920, 1080), second: (9000, 1280, 720)})

    (by_pixels,) = client.get("/api/dedup/groups").json()["groups"]
    assert by_pixels["keeper"] == first, "the default rule keeps the higher resolution"

    set_setting(client, "dedup.keep", "larger")
    body = client.get("/api/dedup/groups").json()

    assert body["rule"] == "larger"
    assert body["groups"][0]["keeper"] == second, "and the stored rule is what decides"
    assert body["total"] == 1


def test_the_rules_come_with_the_queue_so_the_screen_holds_no_second_list(
    client: TestClient,
) -> None:
    seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)

    body = client.get("/api/dedup/groups").json()

    assert [one["key"] for one in body["rules"]] == [
        "higher_res",
        "larger",
        "smaller",
        "newer",
        "older",
    ]
    assert body["rules"][0]["label"] == "Higher resolution"


def test_the_groups_a_rule_could_not_settle_are_counted_and_can_be_asked_for_alone(
    client: TestClient,
) -> None:
    first, second = seed_near_duplicate(client)
    third, fourth = _another_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)
    measure_assets(
        client,
        {
            first: (1000, 1920, 1080),
            second: (2000, 1280, 720),
            third: (5000, 1920, 1080),
            fourth: (5000, 1920, 1080),
        },
    )

    body = client.get("/api/dedup/groups").json()
    assert body["total"] == 2
    assert body["needs_you"] == 1

    narrowed = client.get("/api/dedup/groups", params={"needs_you": True}).json()
    assert narrowed["total"] == 1
    (group,) = narrowed["groups"]
    assert group["keeper"] is None
    assert {one["id"] for one in group["files"]} == {third, fourth}


def test_a_group_holding_a_file_shown_as_a_locked_placeholder_carries_no_keeper(
    client: TestClient,
) -> None:
    first, second = seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)
    measure_assets(client, {first: (1000, 1920, 1080), second: (9000, 1280, 720)})
    set_setting(client, "vault.concealment", "placeholder")
    hide_for_caller(client, "asset", first)

    (group,) = client.get("/api/dedup/groups").json()["groups"]

    assert len(group["files"]) == 2, "the group is its real size"
    assert group["keeper"] is None
    hidden = next(one for one in group["files"] if one["id"] == first)
    assert hidden["concealed"] is True
    assert hidden["where"] is None
    assert hidden["original_filename"] is None
    assert hidden["size_bytes"] is None


def test_a_group_holding_a_placeholder_cannot_be_settled_either(
    client: TestClient, tmp_path: Path
) -> None:
    first, second = seed_near_duplicate(client)
    on_disk = put_on_disk(client, tmp_path)
    sign_in(client, "admin")
    scan(client)
    set_setting(client, "vault.concealment", "placeholder")
    hide_for_caller(client, "asset", first)

    response = client.post(
        "/api/dedup/groups/confirm",
        json={"groups": [{"ids": [first, second], "keep": second}]},
    )

    assert response.json() == {
        "settled": 0,
        "removed": 0,
        "copies": 0,
        "refused": 0,
        "refused_files": [],
        "kept_missing": [],
        "unknown": 1,
        "decision_ids": [],
    }
    assert len(client.get("/api/dedup/groups").json()["groups"]) == 1
    assert on_disk() == {"first", "second", "third", "fourth"}


def test_a_group_with_a_file_in_a_locked_hidden_is_left_alone_and_the_other_group_goes(
    client: TestClient, tmp_path: Path
) -> None:
    first, second = seed_near_duplicate(client)
    third, fourth = _another_near_duplicate(client)
    on_disk = put_on_disk(client, tmp_path)
    sign_in(client, "admin")
    scan(client)
    hide_for_caller(client, "asset", first)

    def confirm(*groups: tuple[str, str]) -> tuple[int, int]:
        named = [{"ids": [keep, goes], "keep": keep} for keep, goes in groups]
        done = client.post("/api/dedup/groups/confirm", json={"groups": named}).json()
        return done["removed"], done["unknown"]

    assert confirm((first, second)) == (0, 1)
    assert confirm((second, first)) == (0, 1)
    assert on_disk() == {"first", "second", "third", "fourth"}
    assert confirm((second, first), (third, fourth)) == (1, 1)
    assert on_disk() == {"first", "second", "third"}


def test_a_vaulted_near_duplicate_is_absent_from_the_queue_while_the_vault_is_shut(
    client: TestClient,
) -> None:
    first, _second = seed_near_duplicate(client)
    sign_in(client, "admin")
    hide_for_caller(client, "asset", first)
    scan(client)

    body = client.get("/api/dedup/groups").json()
    assert body["groups"] == []
    assert body["concealed"] == 1


def test_a_vaulted_group_is_stepped_over_and_the_rest_of_the_page_still_arrives(
    client: TestClient,
) -> None:
    first_pair = seed_near_duplicate(client)
    second_pair = _another_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)
    hide_for_caller(client, "asset", first_pair[0])

    body = client.get("/api/dedup/groups").json()

    (group,) = body["groups"]
    assert {one["id"] for one in group["files"]} == set(second_pair)
    assert body["concealed"] == 1
    assert body["total"] == 2, "the concealed group is still counted in what the dials make"


def test_the_board_draws_nothing_of_a_group_the_shut_vault_keeps_off_the_queue(
    client: TestClient,
) -> None:
    held_back, beside_it = seed_near_duplicate(client)
    shown_pair = _another_near_duplicate(client)
    write(
        db_path(client),
        [
            (
                "INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, params, size_bytes, "
                "created_at) VALUES (?, ?, 'thumb', ?, '{}', 10, ?)",
                (new_id(), asset_id, f"{asset_id}/thumb.jpg", _EPOCH),
            )
            for asset_id in (held_back, beside_it, *shown_pair)
        ],
    )
    sign_in(client, "admin")
    scan(client)
    hide_for_caller(client, "asset", held_back)

    names = [one["name"] for one in client.get("/api/workbench").json()["queues"]]
    board = client.get("/api/workbench", params={"only": names})

    assert board.status_code == 200, board.text
    assert "duplicates" in names and len(names) > 1
    assert held_back not in board.text, "the board names a file the shut vault holds back"
    assert beside_it not in board.text, "the board draws a group the queue's page leaves out"
    (card,) = [one for one in board.json()["queues"] if one["name"] == "duplicates"]
    assert {one["id"] for one in card["preview"]} == set(shown_pair)
    assert {one["href"] for one in card["preview"]} == {
        f"/organize/duplicates#group-phash:{min(shown_pair)}"
    }


def _more_near_duplicates(client: TestClient, count: int) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for index in range(count):
        root_id, folder_id = new_id(), new_id()
        first, second = new_id(), new_id()
        base = ("ff00" if index % 2 == 0 else "00ff") * 4
        write(
            db_path(client),
            [
                (
                    "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
                    (root_id, f"Extra {index}", f"/library/extra-{index}", _EPOCH),
                ),
                (
                    "INSERT INTO folders (id, root_id, parent_id, rel_path, name) "
                    "VALUES (?, ?, NULL, '', ?)",
                    (folder_id, root_id, f"Extra {index}"),
                ),
                (
                    "INSERT INTO assets (id, identity, media_type, phash, size_bytes, added_at) "
                    "VALUES (?, ?, 'image', ?, 1000, ?)",
                    (first, f"digest-{first}", base, _EPOCH),
                ),
                (
                    "INSERT INTO assets (id, identity, media_type, phash, size_bytes, added_at) "
                    "VALUES (?, ?, 'image', ?, 1000, ?)",
                    (
                        second,
                        f"digest-{second}",
                        base[:-1] + ("1" if base.endswith("0") else "e"),
                        _EPOCH,
                    ),
                ),
                *[
                    (
                        "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, "
                        "filename, size_bytes, first_seen_at, last_seen_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, 1000, ?, ?)",
                        (new_id(), asset_id, root_id, folder_id, name, name, _EPOCH, _EPOCH),
                    )
                    for asset_id, name in ((first, "fifth.jpg"), (second, "sixth.jpg"))
                ],
            ],
        )
        pairs.append((first, second))
    return pairs


def test_one_group_can_be_opened_by_its_method_and_smallest_file(client: TestClient) -> None:
    seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)

    listed = client.get("/api/dedup/groups").json()["groups"]
    assert listed, "the seeded pair is a group"
    one = listed[0]

    answer = client.get(f"/api/dedup/groups/{one['method']}/{one['files'][0]['id']}")

    assert answer.status_code == 200, answer.text
    assert [f["id"] for f in answer.json()["files"]] == [f["id"] for f in one["files"]]
    assert client.get(f"/api/dedup/groups/{one['method']}/{NEVER_EXISTED}").status_code == 404


def test_a_group_too_long_a_chain_to_judge_is_refused_by_the_bulk_press_too(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, _second = seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)
    (group,) = client.get("/api/dedup/groups").json()["groups"]
    ids = [one["id"] for one in group["files"]]

    def too_long(*_args: object, **_kwargs: object) -> None:
        raise NotAllowed("That group is too long a chain to settle in one press.")

    monkeypatch.setattr(DedupService, "settle_groups", too_long)

    response = client.post(
        "/api/dedup/groups/confirm",
        json={"groups": [{"ids": ids, "keep": first}]},
    )

    assert response.status_code == 403, response.text
    assert "too long a chain" in response.json()["detail"]


def test_a_registry_that_has_lost_the_dial_still_draws_the_queue(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)

    monkeypatch.setattr(dedup_router, "get_registered", lambda _key: None)
    body = client.get("/api/dedup/groups").json()

    assert body["levels"] == []
    assert body["max_duration_gap_word"] is None
    assert len(body["groups"]) == 1, "the queue stopped drawing because a preference was missing"


def test_the_queue_names_the_length_dials_zero_in_the_settings_words(client: TestClient) -> None:
    seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)
    declared = get_registered(MAX_DURATION_GAP_KEY)
    assert declared is not None and declared.automatic_label

    body = client.get("/api/dedup/groups").json()

    assert body["max_duration_gap_word"] == declared.automatic_label


def test_opening_a_group_with_a_vaulted_file_in_it_is_a_404_not_a_short_group(
    client: TestClient,
) -> None:
    first, _second = seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)
    listed = client.get("/api/dedup/groups").json()["groups"]
    assert listed, "the seeded pair is a group"
    one = listed[0]

    hide_for_caller(client, "asset", first)

    answer = client.get(f"/api/dedup/groups/{one['method']}/{one['files'][0]['id']}")

    assert answer.status_code == 404
    assert "You don't have access to one of the files in that group." in answer.json()["detail"]


def test_paging_the_groups_neither_skips_one_nor_shows_one_twice(client: TestClient) -> None:
    seed_near_duplicate(client)
    _another_near_duplicate(client)
    _more_near_duplicates(client, 2)
    sign_in(client, "admin")
    scan(client)

    whole = client.get("/api/dedup/groups").json()
    assert whole["total"] == 4

    seen: list[str] = []
    for offset in (0, 2):
        page = client.get("/api/dedup/groups", params={"limit": 2, "offset": offset}).json()
        assert page["offset"] == offset
        assert page["total"] == 4
        assert len(page["groups"]) == 2
        seen.extend(one["files"][0]["id"] for one in page["groups"])

    assert len(set(seen)) == 4, "two pages of two covered every group exactly once"
    assert seen == [one["files"][0]["id"] for one in whole["groups"]]


def test_dismissing_a_group_takes_it_out_of_the_queue_for_good(client: TestClient) -> None:
    seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)

    group = client.get("/api/dedup/groups").json()["groups"][0]
    settled = client.post(
        "/api/dedup/groups/dismiss",
        json={"groups": [{"ids": [one["id"] for one in group["files"]]}]},
    )

    assert settled.status_code == 200
    said = settled.json()
    (decision_id,) = said["decision_ids"]
    assert said == {
        "settled": 1,
        "removed": 0,
        "copies": 0,
        "refused": 0,
        "refused_files": [],
        "kept_missing": [],
        "unknown": 0,
        "decision_ids": [decision_id],
    }
    assert client.get("/api/dedup/groups").json()["groups"] == []

    scan(client)
    assert client.get("/api/dedup/groups").json()["groups"] == []


def test_the_decision_a_dismissal_answers_with_is_the_one_history_undoes(
    client: TestClient,
) -> None:
    seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)
    before = client.get("/api/dedup/groups").json()["groups"]
    (decision_id,) = client.post(
        "/api/dedup/groups/dismiss",
        json={"groups": [{"ids": [one["id"] for one in before[0]["files"]]}]},
    ).json()["decision_ids"]

    undone = client.post(f"/api/workbench/decisions/{decision_id}/undo", json={})

    assert undone.status_code == 200, undone.text
    assert undone.json()["undone"] is True
    assert client.get("/api/dedup/groups").json()["groups"] == before


def test_a_set_of_files_that_is_not_one_of_the_servers_own_groups_is_never_acted_on(
    client: TestClient, tmp_path: Path
) -> None:
    first, second = seed_near_duplicate(client)
    elsewhere, _its_twin = _another_near_duplicate(client)
    on_disk = put_on_disk(client, tmp_path)
    sign_in(client, "admin")
    scan(client)

    response = client.post(
        "/api/dedup/groups/confirm",
        json={"groups": [{"ids": [first, second, elsewhere], "keep": first}]},
    )

    assert response.status_code == 200
    assert response.json() == {
        "settled": 0,
        "removed": 0,
        "copies": 0,
        "refused": 0,
        "refused_files": [],
        "kept_missing": [],
        "unknown": 1,
        "decision_ids": [],
    }
    assert on_disk() == {"first", "second", "third", "fourth"}
    assert len(client.get("/api/dedup/groups").json()["groups"]) == 2


def test_a_keeper_that_is_not_in_the_group_settles_nothing(client: TestClient) -> None:
    first, second = seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)

    response = client.post(
        "/api/dedup/groups/confirm",
        json={"groups": [{"ids": [first, second], "keep": NEVER_EXISTED}]},
    )

    assert response.json()["settled"] == 0
    assert response.json()["unknown"] == 1
    assert len(client.get("/api/dedup/groups").json()["groups"]) == 1


def test_keep_all_takes_a_group_off_the_list_when_its_file_to_keep_is_gone(
    client: TestClient,
) -> None:
    first, second = seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)
    body = {"groups": [{"ids": [first, second], "keep": first}]}
    asked = client.post("/api/dedup/groups/confirm", json=body).json()
    assert asked["kept_missing"] == [first]

    kept = client.post("/api/dedup/groups/dismiss", json=body).json()

    assert (kept["settled"], kept["kept_missing"]) == (1, [])
    assert client.get("/api/dedup/groups").json()["groups"] == []


def test_a_group_says_which_of_its_files_are_not_on_the_disk(
    client: TestClient, tmp_path: Path
) -> None:
    first, second = seed_near_duplicate(client)
    on_disk = put_on_disk(client, tmp_path)
    sign_in(client, "admin")
    scan(client)
    [group] = client.get("/api/dedup/groups").json()["groups"]
    path = f"/api/dedup/groups/{group['method']}/{group['files'][0]['id']}/missing"
    assert client.get(path).json() == {"missing": []}

    (tmp_path / "Videos" / "first.jpg").unlink()

    assert client.get(path).json() == {"missing": [first]}
    assert "second" in on_disk() and second not in client.get(path).text
    assert len(client.get("/api/dedup/groups").json()["groups"]) == 1


def test_a_locked_placeholder_is_not_said_to_be_off_the_disk(
    client: TestClient, tmp_path: Path
) -> None:
    first, _ = seed_near_duplicate(client)
    put_on_disk(client, tmp_path)
    sign_in(client, "admin")
    scan(client)
    [group] = client.get("/api/dedup/groups").json()["groups"]
    set_setting(client, "vault.concealment", "placeholder")
    hide_for_caller(client, "asset", first)
    (tmp_path / "Videos" / "first.jpg").unlink()

    path = f"/api/dedup/groups/{group['method']}/{group['files'][0]['id']}/missing"
    assert client.get(path).json() == {"missing": []}


def test_confirming_a_real_group_settles_it_and_says_what_went(
    client: TestClient, tmp_path: Path
) -> None:
    first, second = seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)

    (group,) = client.get("/api/dedup/groups").json()["groups"]
    ids = [one["id"] for one in group["files"]]
    body = {"groups": [{"ids": ids, "keep": first}]}
    missing = client.post("/api/dedup/groups/confirm", json=body).json()
    assert (missing["settled"], missing["removed"], missing["unknown"]) == (0, 0, 0)
    assert missing["kept_missing"] == [first]

    on_disk = put_on_disk(client, tmp_path)
    response = client.post("/api/dedup/groups/confirm", json=body)

    assert response.status_code == 200
    body = response.json()
    assert (body["settled"], body["unknown"]) == (1, 0)
    assert (body["removed"], body["refused"], body["refused_files"]) == (1, 0, [])
    assert on_disk() == {"first", "third", "fourth"}
    assert second != first


def titles(path: Path, said: str = "title") -> list[str]:

    async def run() -> list[str]:
        database = Database(path, readers=1)
        await database.connect()
        try:
            rows = await database.fetch_all(
                "SELECT title, detail FROM workbench_decisions WHERE title LIKE 'Kept %'"
            )
        finally:
            await database.close()
        return [str(row[said]) for row in rows]

    return asyncio.run(run())


def test_a_group_names_its_files_as_history_does(client: TestClient, tmp_path: Path) -> None:
    first, second = seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)
    put_on_disk(client, tmp_path)
    write(
        db_path(client),
        [
            ("UPDATE assets SET original_filename = 'IMG_1.jpg'", ()),
            ("UPDATE assets SET title = 'Dunes at noon' WHERE id = ?", (second,)),
        ],
    )

    (group,) = client.get("/api/dedup/groups").json()["groups"]
    names = {one["id"]: one["original_filename"] for one in group["files"]}
    assert names == {first: "first.jpg", second: "Dunes at noon"}

    body = {"groups": [{"ids": [first, second], "keep": first}]}
    assert client.post("/api/dedup/groups/confirm", json=body).json()["removed"] == 1
    assert titles(db_path(client)) == [f"Kept {names[first]}, deleted {names[second]}"]


def test_a_file_stored_twice_goes_with_both_copies_and_they_are_counted(
    client: TestClient, tmp_path: Path
) -> None:
    first, second = seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)
    on_disk = put_on_disk(client, tmp_path)
    (tmp_path / "Videos" / "again.jpg").write_bytes(b"x" * 1000)
    write(
        db_path(client),
        [
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " size_bytes, first_seen_at, last_seen_at)"
                " SELECT ?, asset_id, root_id, folder_id, 'again.jpg', 'again.jpg', size_bytes,"
                " first_seen_at + 1, last_seen_at FROM asset_locations WHERE asset_id = ?",
                (new_id(), second),
            )
        ],
    )

    (group,) = client.get("/api/dedup/groups").json()["groups"]
    assert {one["id"]: one["copies"] for one in group["files"]} == {first: 1, second: 2}

    body = {"groups": [{"ids": [first, second], "keep": first}]}
    done = client.post("/api/dedup/groups/confirm", json=body).json()

    assert (done["removed"], done["copies"]) == (1, 2)
    [told] = titles(db_path(client), "detail")
    assert "you kept one and permanently deleted 2 copies of 1 file from your disk" in told
    assert on_disk() == {"first", "third", "fourth"}


def test_an_admin_sees_what_a_second_copy_is_costing(client: TestClient) -> None:
    asset_id = seed_exact_duplicate(client)
    sign_in(client, "admin")

    response = client.get("/api/reclaim")

    assert response.status_code == 200
    body = response.json()
    (entry,) = body["assets"]
    assert entry["asset_id"] == asset_id
    assert len(entry["copies"]) == 2
    assert entry["reclaimable_bytes"] == 5000
    assert body["total_reclaimable_bytes"] == 5000


def test_a_reclaim_tile_carries_the_token_its_still_is_kept_by(client: TestClient) -> None:
    asset_id = seed_exact_duplicate(client)
    sign_in(client, "admin")
    assert client.get("/api/reclaim").json()["assets"][0]["art"] is None

    write(
        db_path(client),
        [
            (
                "INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, params, size_bytes, "
                "created_at, content_hash) VALUES (?, ?, 'thumb', ?, '{}', 10, ?, 'abc123')",
                (new_id(), asset_id, f"{asset_id}/thumb.jpg", _EPOCH),
            )
        ],
    )
    token = client.get("/api/reclaim").json()["assets"][0]["art"]
    assert isinstance(token, str) and token


def test_a_vaulted_redundancy_is_absent_from_reclaim_while_the_vault_is_shut(
    client: TestClient,
) -> None:
    asset_id = seed_exact_duplicate(client)
    sign_in(client, "admin")
    hide_for_caller(client, "asset", asset_id)

    body = client.get("/api/reclaim").json()
    assert body["assets"] == []
    assert body["concealed"] == 1
    assert body["total"] == 1
    assert body["total_reclaimable_bytes"] > 0


def _open_hidden(client: TestClient, user_id: str) -> None:
    client.app.dependency_overrides[current_viewer] = lambda: Viewer(  # type: ignore[attr-defined]
        id=user_id, role=Role.ADMIN, show_hidden=True
    )


def test_a_file_in_hidden_has_its_row_of_copies_once_hidden_is_unlocked(
    client: TestClient,
) -> None:
    asset_id = seed_exact_duplicate(client)
    admin = sign_in(client, "admin")
    hide_for_caller(client, "asset", asset_id)
    _open_hidden(client, admin)

    body = client.get("/api/reclaim").json()

    (row,) = body["assets"]
    assert row["asset_id"] == asset_id and len(row["copies"]) == 2
    assert all(copy["path"] for copy in row["copies"])
    assert body["concealed"] == 0


def test_a_group_with_a_file_in_hidden_is_drawn_and_settled_once_hidden_is_unlocked(
    client: TestClient, tmp_path: Path
) -> None:
    first, second = seed_near_duplicate(client)
    on_disk = put_on_disk(client, tmp_path)
    admin = sign_in(client, "admin")
    scan(client)
    hide_for_caller(client, "asset", first)
    _open_hidden(client, admin)

    body = client.get("/api/dedup/groups").json()
    (group,) = body["groups"]
    assert body["concealed"] == 0
    assert not any(one["concealed"] for one in group["files"])
    assert all(one["original_filename"] and one["size_bytes"] for one in group["files"])

    done = client.post(
        "/api/dedup/groups/confirm",
        json={"groups": [{"ids": [first, second], "keep": first}]},
    ).json()
    assert (done["removed"], done["unknown"]) == (1, 0)
    assert on_disk() == {"first", "third", "fourth"}


def test_a_vaulted_redundancy_is_absent_from_reclaim_where_hidden_leaves_a_locked_tile(
    client: TestClient,
) -> None:
    asset_id = seed_exact_duplicate(client)
    sign_in(client, "admin")
    changed = client.put("/api/settings", json={"values": {"vault.concealment": "placeholder"}})
    assert changed.status_code == 204
    hide_for_caller(client, "asset", asset_id)

    body = client.get("/api/reclaim").json()
    assert body["assets"] == []
    assert body["concealed"] == 1


def test_reclaim_names_each_copy_by_its_full_path_for_an_admin(client: TestClient) -> None:
    seed_exact_duplicate(client)
    sign_in(client, "admin")

    copies = client.get("/api/reclaim").json()["assets"][0]["copies"]
    paths = sorted(copy["path"] for copy in copies)
    assert [path.startswith("/library/videos") for path in paths] == [True, True]
    assert all(
        path.endswith(name) for path, name in zip(paths, ("one.mp4", "two.mp4"), strict=True)
    )


def _seed_archive_member(client: TestClient, archive: str, *, listed: bool) -> tuple[str, str]:
    first, second = seed_near_duplicate(client)
    member = f"{archive}/inside/clip.jpg"
    statements: list[tuple[str, tuple[object, ...]]] = [
        (
            "UPDATE asset_locations SET rel_path = ?, archive_rel_path = ?, member_path = ? "
            "WHERE asset_id = ?",
            (member, archive, "inside/clip.jpg", first),
        ),
        (
            "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename, "
            "size_bytes, first_seen_at, last_seen_at) SELECT ?, ?, root_id, folder_id, ?, ?, "
            "size_bytes, first_seen_at + 1, last_seen_at FROM asset_locations WHERE asset_id = ?",
            (new_id(), first, "plain.jpg", "plain.jpg", first),
        ),
    ]
    folder = archive.rpartition("/")[0]
    if listed and folder:
        statements.append(
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) "
                "SELECT ?, root_id, NULL, ?, ? FROM folders WHERE rel_path = ''",
                (new_id(), folder, folder),
            )
        )
    write(db_path(client), statements)
    return first, second


def test_an_archive_member_is_named_with_its_archive_on_both_dedup_screens(
    client: TestClient,
) -> None:
    first, _second = _seed_archive_member(client, "Trips/day.zip", listed=True)
    sign_in(client, "admin")
    scan(client)

    group = client.get("/api/dedup/groups").json()["groups"][0]
    where = {one["id"]: one["where"] for one in group["files"]}[first]
    assert where == os.sep.join(["/library/videos", "Trips", "day.zip", "inside", "clip.jpg"])
    copies = client.get("/api/reclaim").json()["assets"][0]["copies"]
    assert os.sep.join(["/library/videos", "Trips", "day.zip", "inside", "clip.jpg"]) in {
        copy["path"] for copy in copies
    }


def test_an_archive_in_a_folder_the_reader_may_not_see_is_not_named(client: TestClient) -> None:
    first, _second = _seed_archive_member(client, "Trips/day.zip", listed=False)
    sign_in(client, "admin")
    scan(client)

    group = client.get("/api/dedup/groups").json()["groups"][0]
    where = {one["id"]: one["where"] for one in group["files"]}[first]
    assert where == os.sep.join(["/library/videos", "...", "clip.jpg"])
    copies = client.get("/api/reclaim").json()["assets"][0]["copies"]
    paths = {copy["path"] for copy in copies}
    assert os.sep.join(["/library/videos", "...", "clip.jpg"]) in paths
    assert not any("day.zip" in path for path in paths)


def test_an_exact_duplicate_is_absent_from_the_queue(client: TestClient) -> None:
    seed_exact_duplicate(client)
    sign_in(client, "admin")

    scan(client)

    assert client.get("/api/dedup/groups").json()["groups"] == []
    assert client.get("/api/reclaim").json()["assets"] != []


def seed_exact_duplicate_on_disk(client: TestClient) -> str:
    root = db_path(client).parent.parent / "copies"
    root.mkdir(parents=True, exist_ok=True)
    for name in ("one.mp4", "two.mp4"):
        (root / name).write_bytes(b"x" * 5000)

    root_id, folder_id, asset_id = new_id(), new_id(), new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
                (root_id, "Copies", str(root), _EPOCH),
            ),
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) "
                "VALUES (?, ?, NULL, '', 'Copies')",
                (folder_id, root_id),
            ),
            (
                "INSERT INTO assets (id, identity, media_type, phash, size_bytes, added_at) "
                "VALUES (?, ?, 'video', ?, 5000, ?)",
                (asset_id, f"digest-{asset_id}", _PHASH, _EPOCH),
            ),
            *[
                (
                    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, "
                    "filename, size_bytes, first_seen_at, last_seen_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 5000, ?, ?)",
                    (new_id(), asset_id, root_id, folder_id, name, name, _EPOCH, _EPOCH),
                )
                for name in ("one.mp4", "two.mp4")
            ],
        ],
    )
    return asset_id


def test_a_page_of_copies_is_let_go_of_in_one_press(client: TestClient) -> None:
    asset_id = seed_exact_duplicate_on_disk(client)
    sign_in(client, "admin")
    copies = client.get("/api/reclaim").json()["assets"][0]["copies"]
    going = copies[1:]

    response = client.post(
        "/api/reclaim/release-many",
        json={
            "releases": [{"asset_id": asset_id, "location_id": one["location_id"]} for one in going]
        },
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"released": len(going), "refused": 0, "refused_copies": []}
    assert client.get("/api/reclaim").json()["assets"] == []


def test_a_copy_that_cannot_go_is_counted_rather_than_stopping_the_page(
    client: TestClient,
) -> None:
    asset_id = seed_exact_duplicate_on_disk(client)
    sign_in(client, "admin")
    copies = client.get("/api/reclaim").json()["assets"][0]["copies"]

    response = client.post(
        "/api/reclaim/release-many",
        json={
            "releases": [
                {"asset_id": asset_id, "location_id": NEVER_EXISTED},
                {"asset_id": asset_id, "location_id": copies[1]["location_id"]},
            ]
        },
    )

    assert response.json() == {
        "released": 1,
        "refused": 1,
        "refused_copies": [{"asset_id": asset_id, "location_id": NEVER_EXISTED}],
    }


def test_every_copy_sent_is_answered_for_however_many_a_page_holds(client: TestClient) -> None:
    asset_id = seed_exact_duplicate_on_disk(client)
    sign_in(client, "admin")
    sent = [{"asset_id": asset_id, "location_id": f"{NEVER_EXISTED}-{n}"} for n in range(30)]

    answer = client.post("/api/reclaim/release-many", json={"releases": sent})

    assert (answer.json()["released"], answer.json()["refused"]) == (0, 30)


def test_more_copies_than_one_press_takes_are_refused_whole(client: TestClient) -> None:
    sign_in(client, "admin")
    sent = [{"asset_id": "a", "location_id": f"l-{n}"} for n in range(1001)]

    assert client.post("/api/reclaim/release-many", json={"releases": sent}).status_code == 422


def test_letting_a_page_of_copies_go_is_refused_for_a_guest(client: TestClient) -> None:
    sign_in(client, "guest")

    answer = client.post("/api/reclaim/release-many", json={"releases": []})

    assert answer.status_code == 403


def test_releasing_a_copy_that_is_not_there_is_a_miss(client: TestClient) -> None:
    asset_id = seed_exact_duplicate(client)
    sign_in(client, "admin")

    response = client.post(f"/api/reclaim/{asset_id}/release", json={"location_id": NEVER_EXISTED})

    assert response.status_code == 404


def scan(client: TestClient) -> None:

    async def run() -> None:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            service = DedupService(database, DuplicateReads(database), _NeverRemoves())
            await service.scan()
        finally:
            await database.close()

    asyncio.run(run())


class _NeverRemoves(NoneHeld):
    async def is_there(self, asset_id: str) -> bool:
        raise AssertionError("a scan asked about a file to keep")

    async def remove(self, asset_id: str, **kwargs: object) -> None:
        raise AssertionError("a scan asked to remove a file; it must never do that")


def set_setting(client: TestClient, key: str, value: object) -> None:
    response = client.put("/api/settings", json={"values": {key: value}})
    assert response.status_code == 204, response.text


def test_the_queue_says_what_the_settings_are_hiding(client: TestClient) -> None:
    seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)

    set_setting(client, "dedup.level", "high")
    loose = client.get("/api/dedup/groups").json()
    assert (loose["matching"], loose["pending_total"]) == (1, 1)
    assert len(loose["groups"]) == 1
    assert loose["level"] == "high"

    set_setting(client, "dedup.level", "exact")
    tight = client.get("/api/dedup/groups").json()
    assert tight["groups"] == []
    assert (tight["matching"], tight["pending_total"]) == (0, 1), "the pair is hidden, not gone"
    assert tight["level"] == "exact"


def test_moving_the_level_needs_no_second_scan(client: TestClient) -> None:
    seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)

    set_setting(client, "dedup.level", "exact")
    assert client.get("/api/dedup/groups").json()["groups"] == []

    set_setting(client, "dedup.level", "low")
    assert len(client.get("/api/dedup/groups").json()["groups"]) == 1


def test_the_length_rule_can_be_switched_off_with_a_zero(client: TestClient) -> None:
    seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)

    set_setting(client, "dedup.max_duration_gap_seconds", 0)
    off = client.get("/api/dedup/groups").json()
    assert off["max_duration_gap_ms"] is None
    assert len(off["groups"]) == 1

    set_setting(client, "dedup.max_duration_gap_seconds", 10)
    assert client.get("/api/dedup/groups").json()["max_duration_gap_ms"] == 10_000


def test_a_concealed_group_is_counted_rather_than_silently_missing(client: TestClient) -> None:
    first, _second = seed_near_duplicate(client)
    sign_in(client, "admin")
    hide_for_caller(client, "asset", first)
    scan(client)

    body = client.get("/api/dedup/groups").json()
    assert body["groups"] == []
    assert body["concealed"] == 1


def test_videos_nothing_has_fingerprinted_are_counted(client: TestClient) -> None:
    sign_in(client, "admin")
    assert client.get("/api/dedup/groups").json()["awaiting_fingerprint"] == 0

    root_id, folder_id, asset_id = new_id(), new_id(), new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
                (root_id, "Videos", "/library/videos", _EPOCH),
            ),
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) "
                "VALUES (?, ?, NULL, '', 'Videos')",
                (folder_id, root_id),
            ),
            (
                "INSERT INTO assets (id, identity, media_type, size_bytes, added_at) "
                "VALUES (?, ?, 'video', 5000, ?)",
                (asset_id, f"digest-{asset_id}", _EPOCH),
            ),
        ],
    )

    assert client.get("/api/dedup/groups").json()["awaiting_fingerprint"] == 1

    write(
        db_path(client),
        [
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'fingerprints', 'not_decodable', 'the frames would not decode', 0, ?)",
                (asset_id, _EPOCH),
            )
        ],
    )

    body = client.get("/api/dedup/groups").json()
    assert body["awaiting_fingerprint"] == 0
    assert body["cannot_fingerprint"] == 1


def test_the_one_waiting_video_is_named_unless_it_is_in_the_admins_hidden(
    client: TestClient,
) -> None:
    first, second = seed_near_duplicate(client)
    sign_in(client, "admin")
    waiting = "UPDATE assets SET media_type = 'video', fingerprint_version = 0 WHERE id = ?"
    write(db_path(client), [(waiting, (first,))])

    body = client.get("/api/dedup/groups").json()
    assert body["awaiting_fingerprint"] == 1
    assert body["awaiting_one"] == {"id": first, "name": "first.jpg"}

    hide_for_caller(client, "asset", first)
    hidden = client.get("/api/dedup/groups").json()
    assert hidden["awaiting_fingerprint"] == 1
    assert hidden["awaiting_one"] is None

    hide_for_caller(client, "asset", first, hidden=False)
    write(db_path(client), [(waiting, (second,))])
    both = client.get("/api/dedup/groups").json()
    assert both["awaiting_fingerprint"] == 2
    assert both["awaiting_one"] is None


def test_the_one_waiting_video_fingerprinted_between_the_two_reads_is_not_named(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, _ = seed_near_duplicate(client)
    sign_in(client, "admin")
    waiting = "UPDATE assets SET media_type = 'video', fingerprint_version = 0 WHERE id = ?"
    write(db_path(client), [(waiting, (first,))])

    async def none_left(self: DedupService) -> None:
        return None

    monkeypatch.setattr(DedupService, "awaiting_one", none_left)
    body = client.get("/api/dedup/groups").json()
    assert (body["awaiting_fingerprint"], body["awaiting_one"]) == (1, None)


def test_both_queues_open_where_the_page_was_for_a_row_that_is_gone(client: TestClient) -> None:
    sign_in(client, "admin")
    cases: tuple[tuple[str, dict[str, str | bool]], ...] = (
        ("/api/dedup/groups", {}),
        ("/api/dedup/groups", {"needs_you": True}),
        ("/api/reclaim", {}),
    )
    for address, params in cases:
        answer = client.get(address, params={**params, "from": "phash:gone", "near": 2})
        assert answer.status_code == 200, answer.text
        assert answer.json()["offset"] == 2, f"{address} served the top for a row that is gone"


def test_a_page_asked_for_from_a_group_opens_at_that_group(client: TestClient) -> None:
    seed_near_duplicate(client)
    _another_near_duplicate(client)
    _more_near_duplicates(client, 2)
    sign_in(client, "admin")
    scan(client)
    whole = client.get("/api/dedup/groups").json()["groups"]
    third = whole[2]

    page = client.get(
        "/api/dedup/groups",
        params={"limit": 2, "from": f"{third['method']}:{third['files'][0]['id']}"},
    ).json()

    assert page["offset"] == 2
    assert [one["files"][0]["id"] for one in page["groups"]] == [
        one["files"][0]["id"] for one in whole[2:4]
    ]


def _name_on(client: TestClient, asset_id: str) -> None:

    async def run() -> None:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            async with database.write() as connection:
                person_id = await create_person_on(connection, "Ada Lumen", made=MADE_BY_A_PERSON)
                assert person_id is not None
                await attribute_assets_recording_on(
                    connection, asset_ids=[asset_id], person_id=person_id, source="folder"
                )
        finally:
            await database.close()

    asyncio.run(run())


def test_the_carry_count_is_what_the_press_then_writes(client: TestClient) -> None:
    first, second = seed_near_duplicate(client)
    write(db_path(client), [("UPDATE assets SET phash = ? WHERE id = ?", (_PHASH, second))])
    _name_on(client, first)
    sign_in(client, "admin")
    scan(client)

    assert client.get("/api/dedup/carry").json() == {"groups": 1, "files": 1}

    done = client.post("/api/dedup/carry/all")
    assert done.status_code == 200, done.text
    assert done.json() == {"carried": 1, "files": 1}
    people = asyncio.run(_people_on(client, second))
    assert people == ["Ada Lumen"]
    assert client.get("/api/dedup/carry").json() == {"groups": 0, "files": 0}


def test_a_group_whose_carry_wrote_nothing_is_not_counted(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = seed_near_duplicate(client)
    write(db_path(client), [("UPDATE assets SET phash = ? WHERE id = ?", (_PHASH, second))])
    _name_on(client, first)
    sign_in(client, "admin")
    scan(client)
    assert client.get("/api/dedup/carry").json() == {"groups": 1, "files": 1}

    async def nothing(self: DedupService, offer: object, *, actor: object) -> int:
        return 0

    monkeypatch.setattr(DedupService, "carry", nothing)
    done = client.post("/api/dedup/carry/all")
    assert done.status_code == 200, done.text
    assert done.json() == {"carried": 0, "files": 0}


async def _people_on(client: TestClient, asset_id: str) -> list[str]:
    database = Database(db_path(client), readers=1)
    await database.connect()
    try:
        rows = await database.fetch_all(
            "SELECT p.name FROM asset_people ap JOIN people p ON p.id = ap.person_id "
            "WHERE ap.asset_id = ?",
            (asset_id,),
        )
    finally:
        await database.close()
    return [str(row["name"]) for row in rows]


def test_a_carry_reaches_a_file_in_hidden_only_while_hidden_is_unlocked(
    client: TestClient,
) -> None:
    first, second = seed_near_duplicate(client)
    write(db_path(client), [("UPDATE assets SET phash = ? WHERE id = ?", (_PHASH, second))])
    _name_on(client, first)
    admin = sign_in(client, "admin")
    scan(client)
    hide_for_caller(client, "asset", first)

    assert client.get("/api/dedup/carry").json() == {"groups": 0, "files": 0}

    _open_hidden(client, admin)
    assert client.get("/api/dedup/carry").json() == {"groups": 1, "files": 1}


def test_a_guest_can_neither_count_nor_press_a_carry(client: TestClient) -> None:
    sign_in(client, "guest")

    assert client.get("/api/dedup/carry").status_code == 403
    assert client.post("/api/dedup/carry/all").status_code == 403


def test_a_guest_can_neither_read_count_nor_turn_on_removing_extra_copies(
    client: TestClient,
) -> None:
    sign_in(client, "guest")

    assert client.get("/api/reclaim/automatic").status_code == 403
    assert client.get("/api/reclaim/automatic/count").status_code == 403
    assert client.post("/api/reclaim/automatic", json={"mode": "sift"}).status_code == 403


def test_the_count_the_confirm_shows_removes_nothing(client: TestClient) -> None:
    asset_id = seed_exact_duplicate_on_disk(client)
    sign_in(client, "admin")

    counted = client.get("/api/reclaim/automatic/count").json()
    assert counted == {"copies": 1, "files": 1, "size_bytes": 5000, "after": None}
    past = client.get("/api/reclaim/automatic/count", params={"after": asset_id}).json()
    assert (past["copies"], past["files"]) == (0, 0)
    assert len(client.get("/api/reclaim").json()["assets"]) == 1


def test_turning_it_on_starts_one_pass_and_turning_it_off_starts_none(client: TestClient) -> None:
    sign_in(client, "admin")
    fresh = client.get("/api/reclaim/automatic").json()
    assert (fresh["mode"], fresh["last"], fresh["left"], fresh["left_total"]) == (
        "off",
        None,
        [],
        0,
    )
    assert fresh["choices"] == [
        {"key": "off", "label": "Off"},
        {"key": "sift", "label": "Remove from Sift"},
        {"key": "disk", "label": "Delete from disk"},
    ]

    on = client.post("/api/reclaim/automatic", json={"mode": "sift"}).json()
    assert on["mode"] == "sift" and on["job_id"]
    assert client.get("/api/reclaim/automatic").json()["mode"] == "sift"
    again = client.post("/api/reclaim/automatic", json={"mode": "sift"}).json()
    assert again == {"mode": "sift", "job_id": None}

    set_setting(client, "dedup.extra_copies", "disk")
    assert client.get("/api/reclaim/automatic").json()["mode"] == "off"

    off = client.post("/api/reclaim/automatic", json={"mode": "off"}).json()
    assert off == {"mode": "off", "job_id": None}
    assert client.get("/api/reclaim/automatic").json()["mode"] == "off"


def test_the_panel_says_what_the_last_pass_left_and_prints_nothing_of_a_hidden_file(
    client: TestClient,
) -> None:
    first, second = seed_near_duplicate(client)
    admin = sign_in(client, "admin")
    left = (
        "INSERT INTO dedup_extra_copies_left (location_id, asset_id, reason, root_id, rel_path)"
        " SELECT id, asset_id, ?, root_id, rel_path FROM asset_locations WHERE asset_id = ?"
    )
    write(
        db_path(client),
        [
            (
                "INSERT INTO dedup_extra_copies (id, by_user, since, ended_at, ran_mode, removed,"
                " files, freed, left_said) VALUES (1, ?, 0, 77, 'disk', 3, 2, 900, ?)",
                (admin, '{"in_use": 1, "changed": 1}'),
            ),
            (left, ("changed", first)),
            (left, ("in_use", second)),
        ],
    )
    hide_for_caller(client, "asset", first)

    body = client.get("/api/reclaim/automatic").json()

    assert body["last"] == {
        "ended_at": 77,
        "mode": "disk",
        "removed": 3,
        "files": 2,
        "freed_bytes": 900,
        "left": [{"reason": "changed", "count": 1}, {"reason": "in_use", "count": 1}],
    }
    (shown,) = body["left"]
    assert (shown["asset_id"], shown["reason"]) == (second, "in_use")
    assert shown["path"] == os.sep.join(["/library/videos", "second.jpg"])
    assert body["left_total"] == 2
    assert "first.jpg" not in str(body)

    _open_hidden(client, admin)
    opened = client.get("/api/reclaim/automatic").json()
    assert {one["asset_id"] for one in opened["left"]} == {first, second}
    assert all(one["path"] for one in opened["left"])


def test_a_registry_that_has_lost_the_setting_still_draws_the_panel(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    monkeypatch.setattr(copies_router, "get_registered", lambda _key: None)

    answer = client.get("/api/reclaim/automatic")

    assert answer.status_code == 200, answer.text
    assert (answer.json()["choices"], answer.json()["mode"]) == ([], "off")
