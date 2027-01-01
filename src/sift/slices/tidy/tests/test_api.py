# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import functools
import importlib
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.db import Database
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.ids import new_id
from sift.kernel.tidy import SURVEY_FRESH_FOR
from sift.kernel.wiring import QUEUE, part_of_app
from sift.main import create_app
from sift.slices.tidy.jobs import TIDY_SURVEY
from sift.testing.auth import TEST_PIN, establish_session, give_pin
from sift.testing.eventually import EVENTUALLY_SECONDS
from sift.testing.jobs import pressed_by
from sift.testing.library import hide_for, seed_asset, seed_root

pytestmark = pytest.mark.integration

_EPOCH = 1_700_000_000
tidy_router = importlib.import_module("sift.slices.tidy.router")
PASSWORD = "A-Tidy-Test-Passw0rd!"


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
        db_path(client), role=role, username=f"tidy-{role}", password=PASSWORD
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


def seed_stranded_asset(client: TestClient) -> str:
    asset_id = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'image', ?)",
                (asset_id, f"digest-{asset_id}", _EPOCH),
            )
        ],
    )
    return asset_id


def counted(payload: dict[str, object], name: str) -> int | None:
    leftovers = payload["leftovers"]
    assert isinstance(leftovers, list)
    count: int | None = next(one["count"] for one in leftovers if one["name"] == name)
    return count


def surveyed_at(payload: dict[str, object], name: str) -> int | None:
    leftovers = payload["leftovers"]
    assert isinstance(leftovers, list)
    when: int | None = next(one["surveyed_at"] for one in leftovers if one["name"] == name)
    return when


def cache_dir(client: TestClient) -> Path:
    return Path(get_settings().cache_dir)


GONE = "/api/tidy/gone-files/files"
STRANDED = "/api/tidy/stranded-assets/files"
A_ROOT, A_FOLDER = "01HX0000000000000000000001", "01HX0000000000000000000002"


def _seed_gone(client: TestClient, count: int) -> list[str]:
    ids = [f"01HX0000000000000000001{nth}00" for nth in range(count)]
    root = Path(get_settings().data_dir).parent / "media"
    root.mkdir(exist_ok=True)
    seed_root(db_path(client), A_ROOT, folder_id=A_FOLDER, path=root)
    for nth, asset_id in enumerate(ids):
        seed_asset(
            db_path(client),
            asset_id,
            root_id=A_ROOT,
            folder_id=A_FOLDER,
            root_path=root,
            cache_dir=cache_dir(client),
            filename=f"f{nth}.mp4",
        )
    write(db_path(client), [("UPDATE asset_locations SET status = 'missing'", ())])
    return ids


def test_the_files_gone_from_disk_are_read_by_name_a_page_at_a_time(client: TestClient) -> None:
    sign_in(client, "admin")
    ids = _seed_gone(client, 3)
    rows = {one["name"]: one["listed"] for one in client.get("/api/tidy").json()["leftovers"]}
    assert [name for name, listed in rows.items() if listed] == ["stranded-assets", "gone-files"]
    (gone,) = [
        one for one in client.get("/api/tidy").json()["leftovers"] if one["name"] == "gone-files"
    ]
    assert gone["places"] == [{"name": "Videos", "count": 3, "folder_id": A_FOLDER}]

    first = client.get(GONE, params={"limit": 2}).json()
    rest = client.get(GONE, params={"limit": 2, "after": first["next"]}).json()

    assert [(one["id"], one["name"]) for one in first["files"]] == [
        (ids[0], "f0.mp4"),
        (ids[1], "f1.mp4"),
    ]
    assert [one["name"] for one in rest["files"]] == ["f2.mp4"]
    assert (rest["next"], rest["unlisted"]) == (None, 0)


def test_a_gone_file_in_hidden_is_counted_out_of_the_list_and_never_named(
    client: TestClient,
) -> None:
    user_id = sign_in(client, "admin")
    ids = _seed_gone(client, 3)
    hide_for(db_path(client), "asset", ids[0], user_id)

    page = client.get(GONE).json()

    assert [one["name"] for one in page["files"]] == ["f1.mp4", "f2.mp4"]
    assert page["unlisted"] == 1
    assert ids[0] not in str(page)


def test_only_a_row_whose_files_can_be_named_is_listed_and_only_to_an_admin(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    for name in ("settled-failures", "no-such-tidying"):
        assert client.get(f"/api/tidy/{name}/files").status_code == 404
    sign_in(client, "guest")
    assert client.get(GONE).status_code == 403
    assert client.get(STRANDED).status_code == 403


def test_files_missing_from_every_folder_are_named_only_while_hidden_is_unlocked(
    client: TestClient,
) -> None:
    user_id = sign_in(client, "admin")
    ids = _seed_gone(client, 3)
    hide_for(db_path(client), "folder", A_FOLDER, user_id)
    write(
        db_path(client),
        [
            ("UPDATE assets SET original_filename = 'f' || substr(id, 24, 1) || '.mp4'", ()),
            ("DELETE FROM asset_locations", ()),
            ("UPDATE assets SET stranded_at = NULL", ()),
        ],
    )
    assert counted(client.get("/api/tidy").json(), "stranded-assets") == 3

    locked = client.get(STRANDED).json()

    assert (locked["files"], locked["needs_unlock"], locked["next"]) == ([], True, None)
    assert not any(one in str(locked) for one in ids)

    give_pin(db_path(client), user_id)
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200
    first = client.get(STRANDED, params={"limit": 2}).json()
    rest = client.get(STRANDED, params={"limit": 2, "after": first["next"]}).json()

    assert first["needs_unlock"] is False
    assert all(one["gone"] for one in first["files"] + rest["files"])
    assert [(one["id"], one["name"]) for one in first["files"] + rest["files"]] == [
        (asset_id, f"f{nth}.mp4") for nth, asset_id in enumerate(ids)
    ]
    assert rest["next"] is None


def test_a_guest_cannot_see_what_has_built_up(client: TestClient) -> None:
    sign_in(client, "guest")

    assert client.get("/api/tidy").status_code == 403


def test_a_guest_cannot_run_a_tidying(client: TestClient) -> None:
    seed_stranded_asset(client)
    sign_in(client, "guest")

    assert client.post("/api/tidy/stranded-assets").status_code == 403

    sign_in(client, "admin")
    assert counted(client.get("/api/tidy").json(), "stranded-assets") == 1


def test_signed_out_is_refused_before_anything_is_counted(client: TestClient) -> None:
    assert client.get("/api/tidy").status_code == 401


def test_a_name_that_does_not_exist_is_turned_down(client: TestClient) -> None:
    sign_in(client, "admin")

    answer = client.post("/api/tidy/no-such-tidying")

    assert answer.status_code == 404


def test_the_survey_names_everything_registered(client: TestClient) -> None:
    sign_in(client, "admin")

    payload = client.get("/api/tidy").json()

    names = {one["name"] for one in payload["leftovers"]}
    assert names == {
        "stranded-assets",
        "settled-failures",
        "leftover-derivatives",
        "repackaged-copies",
        "leftover-face-pictures",
        "orphaned-descriptions",
        "superseded-descriptions",
        "stranded-samples",
        "gone-files",
    }
    for one in payload["leftovers"]:
        assert one["title"]
        assert one["detail"]


def test_a_count_that_reads_the_disk_is_not_taken_on_a_look(client: TestClient) -> None:
    stray = cache_dir(client) / "ab" / "cd" / "thumb.jpg"
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_bytes(b"orphaned")
    sign_in(client, "admin")

    payload = client.get("/api/tidy").json()

    assert counted(payload, "leftover-derivatives") is None
    assert surveyed_at(payload, "leftover-derivatives") is None
    assert payload["surveying"] is False
    assert counted(payload, "stranded-assets") == 0, "a cheap count is still taken now"


def test_asking_for_a_survey_queues_the_count(client: TestClient) -> None:
    sign_in(client, "admin")

    answer = client.post("/api/tidy/survey")

    assert answer.status_code == 200
    assert answer.json() == {"queued": True}
    database = client.app.state.database.path  # type: ignore[attr-defined]
    assert [who is not None for who in pressed_by(database, TIDY_SURVEY)] == [True]


def test_the_survey_asked_for_is_the_one_the_screen_reads_back(client: TestClient) -> None:
    stray = cache_dir(client) / "ab" / "cd" / "thumb.jpg"
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_bytes(b"orphaned")
    sign_in(client, "admin")
    assert client.post("/api/tidy/survey").json() == {"queued": True}

    deadline = time.monotonic() + 30
    payload = client.get("/api/tidy").json()
    while surveyed_at(payload, "leftover-derivatives") is None or payload["surveying"]:
        assert time.monotonic() < deadline, "the survey never ran"
        time.sleep(0.05)
        payload = client.get("/api/tidy").json()

    assert counted(payload, "leftover-derivatives") == 1
    assert payload["surveying"] is False


def test_a_survey_already_under_way_is_not_doubled(client: TestClient) -> None:
    sign_in(client, "admin")
    portal = client.portal
    assert portal is not None
    queue = part_of_app(client.app, QUEUE)  # type: ignore[arg-type]
    portal.call(functools.partial(queue.enqueue, TIDY_SURVEY, {}, run_after=2**31 - 1))

    assert client.get("/api/tidy").json()["surveying"] is True
    assert client.post("/api/tidy/survey").json() == {"queued": False}


def test_a_guest_cannot_ask_for_a_survey(client: TestClient) -> None:
    sign_in(client, "guest")
    assert client.post("/api/tidy/survey").status_code == 403


def test_running_a_costly_tidying_keeps_a_fresh_count(client: TestClient) -> None:
    stray = cache_dir(client) / "ab" / "cd" / "thumb.jpg"
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_bytes(b"orphaned")
    recent = int(time.time()) - 5
    write(
        db_path(client),
        [
            (
                "INSERT INTO tidy_surveys (name, count, frees_bytes, surveyed_at)"
                " VALUES ('leftover-derivatives', 5, 50, ?)",
                (recent,),
            )
        ],
    )
    sign_in(client, "admin")
    assert counted(client.get("/api/tidy").json(), "leftover-derivatives") == 5

    answer = client.post("/api/tidy/leftover-derivatives").json()

    assert answer["removed"] == 1
    assert counted(answer, "leftover-derivatives") == 0
    when = surveyed_at(answer, "leftover-derivatives")
    assert when is not None and when > recent
    assert not stray.exists()


def test_an_old_count_is_not_deleted_from(client: TestClient) -> None:
    stray = cache_dir(client) / "ab" / "cd" / "thumb.jpg"
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_bytes(b"orphaned")
    old = int(time.time()) - SURVEY_FRESH_FOR - 60
    write(
        db_path(client),
        [
            (
                "INSERT INTO tidy_surveys (name, count, frees_bytes, surveyed_at)"
                " VALUES ('leftover-derivatives', 5, 50, ?)",
                (old,),
            )
        ],
    )
    sign_in(client, "admin")
    listed = client.get("/api/tidy").json()
    assert next(
        one["stale"] for one in listed["leftovers"] if one["name"] == "leftover-derivatives"
    )

    refused = client.post("/api/tidy/leftover-derivatives")

    assert refused.status_code == 409
    assert "Count now" in refused.json()["detail"]
    assert stray.exists()


def test_looking_twice_removes_nothing(client: TestClient) -> None:
    seed_stranded_asset(client)
    sign_in(client, "admin")

    client.get("/api/tidy")
    client.get("/api/tidy")

    assert counted(client.get("/api/tidy").json(), "stranded-assets") == 1


def test_running_one_removes_it_and_says_what_is_left(client: TestClient) -> None:
    seed_stranded_asset(client)
    sign_in(client, "admin")

    answer = client.post("/api/tidy/stranded-assets")

    assert answer.status_code == 200
    assert answer.json()["removed"] == 1
    assert counted(answer.json(), "stranded-assets") == 0


def test_running_one_leaves_the_others_alone(client: TestClient) -> None:
    seed_stranded_asset(client)
    write(
        db_path(client),
        [
            (
                "INSERT INTO jobs (id, type, state, priority, payload, attempts, max_attempts, "
                "created_at, updated_at) VALUES (?, 'probe', 'failed', 0, '{}', 3, 3, ?, ?)",
                (new_id(), _EPOCH, _EPOCH),
            )
        ],
    )
    sign_in(client, "admin")

    answer = client.post("/api/tidy/settled-failures")

    assert answer.json()["removed"] == 1
    assert counted(answer.json(), "stranded-assets") == 1


OPTIMIZE = "/api/tidy/database/optimize"


def test_settling_the_database_keeps_every_row(client: TestClient) -> None:
    sign_in(client, "admin")
    asset_id = seed_stranded_asset(client)

    response = client.post(OPTIMIZE)

    assert response.status_code == 200
    still_there = client.get("/api/tidy").json()
    assert counted(still_there, "stranded-assets") == 1, f"{asset_id} should have survived"


def test_it_reports_what_the_file_took_before_and_after(client: TestClient) -> None:
    sign_in(client, "admin")

    body = client.post(OPTIMIZE).json()

    assert body["was_bytes"] > 0, "a booted database is not zero bytes"
    assert body["now_bytes"] > 0
    assert body["freed_bytes"] == max(0, body["was_bytes"] - body["now_bytes"])
    assert body["freed_bytes"] >= 0


def test_running_it_twice_is_harmless(client: TestClient) -> None:
    sign_in(client, "admin")

    assert client.post(OPTIMIZE).status_code == 200
    assert client.post(OPTIMIZE).status_code == 200


def test_pressing_it_refreshes_the_statistics_whatever_a_timer_has_just_done(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[str, bool, bool]] = []

    async def note(
        self: Database, *, reason: str, every_table: bool = False, force: bool = False
    ) -> bool:
        asked.append((reason, every_table, force))
        return True

    monkeypatch.setattr(Database, "refresh_statistics", note)
    sign_in(client, "admin")

    assert client.post(OPTIMIZE).status_code == 200
    assert asked == [("tidy", True, True)]


def test_the_log_is_folded_after_the_search_index_is_rebuilt(client: TestClient) -> None:
    sign_in(client, "admin")
    write(
        db_path(client),
        [
            ("INSERT INTO assets_fts (asset_id, title) VALUES (?, ?)", (new_id(), f"harbour {n}"))
            for n in range(6)
        ],
    )

    assert client.post(OPTIMIZE).status_code == 200

    log = db_path(client).with_name(db_path(client).name + "-wal")
    assert not log.exists() or log.stat().st_size == 0


@pytest.mark.parametrize("lets_go", [True, False])
def test_a_fold_a_read_refuses_is_offered_again(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, lets_go: bool
) -> None:
    sign_in(client, "admin")
    offers = len(tidy_router.FOLD_OFFERED_AFTER)
    if not lets_go:
        monkeypatch.setattr(tidy_router, "FOLD_OFFERED_AFTER", (0.0,) * offers)
    reader = sqlite3.connect(db_path(client), isolation_level=None, check_same_thread=False)
    reader.execute("BEGIN")
    reader.execute("SELECT COUNT(*) FROM users").fetchone()
    fold = Database.fold_the_log_back
    answers: list[bool] = []

    async def offered(self: Database, *, between_writes: bool = False) -> tuple[bool, int]:
        if answers and lets_go and reader.in_transaction:
            reader.execute("COMMIT")
        folded, pages = await fold(self, between_writes=between_writes)
        answers.append(folded)
        return folded, pages

    monkeypatch.setattr(Database, "fold_the_log_back", offered)
    try:
        assert client.post(OPTIMIZE).status_code == 200
    finally:
        reader.close()

    if lets_go:
        assert answers[0] is False
        assert answers.index(True) == len(answers) - 1
    else:
        assert answers == [False] * offers


def test_a_guest_cannot_settle_the_database(client: TestClient) -> None:
    sign_in(client, "guest")

    assert client.post(OPTIMIZE).status_code == 403


def test_settling_the_database_needs_a_session(client: TestClient) -> None:
    assert client.post(OPTIMIZE).status_code == 401


def test_it_is_refused_without_the_csrf_header(client: TestClient) -> None:
    sign_in(client, "admin")
    del client.headers[CSRF_HEADER_NAME]

    assert client.post(OPTIMIZE).status_code == 403


async def test_a_library_with_no_search_index_is_settled_anyway(tmp_path: Path) -> None:
    from sift.slices.tidy.router import _optimize_search

    database = Database(tmp_path / "no-index.sqlite3", readers=1)
    await database.connect()
    try:
        async with database.write() as connection:
            await _optimize_search(connection)
    finally:
        await database.close()


def test_the_size_counts_the_write_ahead_log_and_not_the_main_file_alone(tmp_path: Path) -> None:
    from sift.slices.tidy.router import _file_size

    class Somewhere:
        path = tmp_path / "sized.sqlite3"

    Somewhere.path.write_bytes(b"a" * 100)
    main_only = _file_size(Somewhere)  # type: ignore[arg-type]
    Somewhere.path.with_name("sized.sqlite3-wal").write_bytes(b"b" * 250)

    assert main_only == 100
    assert _file_size(Somewhere) == 350  # type: ignore[arg-type]


def test_a_file_that_is_not_there_counts_as_nothing_rather_than_failing(tmp_path: Path) -> None:
    from sift.slices.tidy.router import _file_size

    class Nowhere:
        path = tmp_path / "never-made.sqlite3"

    assert _file_size(Nowhere) == 0  # type: ignore[arg-type]


def seed_gone_file(client: TestClient, folder: Path) -> str:
    asset_id, root_id, folder_id = new_id(), new_id(), new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'image', ?)",
                (asset_id, f"digest-{asset_id}", _EPOCH),
            ),
            (
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
                (root_id, "Pictures", str(folder), _EPOCH),
            ),
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, ?, NULL, '', 'Pictures')",
                (folder_id, root_id),
            ),
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " size_bytes, status, first_seen_at, last_seen_at)"
                " VALUES (?, ?, ?, ?, 'a.jpg', 'a.jpg', 10, 'missing', ?, ?)",
                (new_id(), asset_id, root_id, folder_id, _EPOCH, _EPOCH),
            ),
        ],
    )
    return asset_id


def test_files_no_longer_on_disk_are_cleared_by_a_task(client: TestClient, tmp_path: Path) -> None:
    folder = tmp_path / "pictures"
    folder.mkdir()
    (folder / "other.txt").write_text("the folder is there")
    seed_gone_file(client, folder)
    sign_in(client, "admin")

    looked = client.get("/api/tidy").json()
    row = next(one for one in looked["leftovers"] if one["name"] == "gone-files")
    assert row["count"] == 1
    assert row["places"] == [
        {"name": "Pictures", "count": 1, "folder_id": row["places"][0]["folder_id"]}
    ]
    assert row["running"] is False

    answer = client.post("/api/tidy/gone-files").json()
    assert answer["queued"] is True
    assert answer["removed"] == 0

    deadline = time.monotonic() + EVENTUALLY_SECONDS
    while True:
        payload = client.get("/api/tidy").json()
        row = next(one for one in payload["leftovers"] if one["name"] == "gone-files")
        if row["count"] == 0 and not row["running"]:
            break
        assert time.monotonic() < deadline, "the task never cleared it"
        time.sleep(0.05)
