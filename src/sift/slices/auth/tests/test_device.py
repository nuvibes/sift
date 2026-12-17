# SPDX-License-Identifier: AGPL-3.0-or-later
"""The device a browser signs in from: a cookie of its own, kept on the session and on every act.

Over real HTTP, because what is under test is the boundary: what the browser is handed, what it
sends back, and what the server writes from it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.client import CLIENT_HEADER, DEVICE_COOKIE_NAME, device_from
from sift.kernel.config import get_settings
from sift.kernel.db import Database
from sift.kernel.http import CSRF_HEADER_NAME
from sift.main import create_app
from sift.slices import auth
from sift.slices.auth import AuthService, Hasher
from sift.slices.auth import schema as auth_schema
from sift.slices.auth.crypto import resolve_argon2_params
from sift.slices.auth.devices import device_name

pytestmark = [pytest.mark.integration]

PASSWORD = "Corr3ct-Horse!staple9"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    with TestClient(create_app()) as c:
        app = c.app
        # The floor hasher, so signing in is not paced by the machine's tuned one.
        app.state.auth = AuthService(  # type: ignore[attr-defined]
            app.state.database,  # type: ignore[attr-defined]
            hasher=Hasher(resolve_argon2_params(None)),
            master_keys=app.state.master_keys,  # type: ignore[attr-defined]
            queue=app.state.queue,  # type: ignore[attr-defined]
            session_ttl_seconds=auth.DEFAULT_SESSION_DAYS * 24 * 60 * 60,
        )
        yield c
    get_settings.cache_clear()


def _read(client: TestClient, sql: str) -> list[dict[str, Any]]:
    """Read on a connection of the test's own: the app's handle lives on the client's loop."""
    path = client.app.state.database.path  # type: ignore[attr-defined]

    async def run() -> list[dict[str, Any]]:
        database = Database(path, readers=1)
        await database.connect()
        try:
            return [dict(row) for row in await database.fetch_all(sql)]
        finally:
            await database.close()

    return asyncio.run(run())


def _setup(client: TestClient) -> None:
    response = client.post(
        "/api/auth/setup",
        json={"username": "wren", "password": PASSWORD},
        headers={CLIENT_HEADER: "app"},
    )
    assert response.status_code == 201, response.text
    client.headers[CSRF_HEADER_NAME] = str(response.json()["csrf_token"])


def test_signing_in_gives_the_browser_a_device_and_the_session_keeps_it(
    client: TestClient,
) -> None:
    _setup(client)
    device = client.cookies.get(DEVICE_COOKIE_NAME)
    assert device is not None and device_from(device) == device
    (session,) = _read(client, "SELECT device_id, client_kind FROM sessions")
    assert session == {"device_id": device, "client_kind": "app"}

    # Signing in again on the same browser is the same device, and ends the session it had.
    again = client.post(
        "/api/auth/login",
        json={"username": "wren", "password": PASSWORD},
        headers={CLIENT_HEADER: "phone"},
    )
    assert again.status_code == 200, again.text
    assert client.cookies.get(DEVICE_COOKIE_NAME) == device
    rows = _read(client, "SELECT device_id, client_kind FROM sessions ORDER BY created_at, id")
    assert rows == [{"device_id": device, "client_kind": "phone"}]


def test_a_browser_signed_in_before_devices_were_kept_is_given_one_when_it_asks_who_it_is(
    client: TestClient,
) -> None:
    _setup(client)
    client.cookies.delete(DEVICE_COOKIE_NAME)
    answered = client.get("/api/auth/me", headers={CLIENT_HEADER: "tablet"})
    assert answered.status_code == 200
    device = answered.cookies.get(DEVICE_COOKIE_NAME)
    assert device is not None and device_from(device) == device
    (session,) = _read(client, "SELECT device_id, client_kind FROM sessions")
    assert session == {"device_id": device, "client_kind": "tablet"}
    # And asked again with one, it is left as it is.
    assert DEVICE_COOKIE_NAME not in client.get("/api/auth/me").cookies


def test_an_act_taken_from_a_window_carries_its_kind_and_device(client: TestClient) -> None:
    _setup(client)
    device = client.cookies.get(DEVICE_COOKIE_NAME)
    made = client.post(
        "/api/auth/users",
        json={"username": "fennick", "password": PASSWORD},
        headers={CLIENT_HEADER: "computer"},
    )
    assert made.status_code == 201, made.text
    (event,) = _read(
        client,
        "SELECT client_kind, device_id FROM workbench_decisions"
        " WHERE verb = 'added' AND actor_kind = 'user'",
    )
    assert event == {"client_kind": "computer", "device_id": device}


async def test_the_sessions_step_adds_the_device_once(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await connection.execute("CREATE TABLE users (id TEXT PRIMARY KEY, role TEXT)")
        await connection.execute(
            "CREATE TABLE sessions (id TEXT PRIMARY KEY, user_id TEXT, token_hash TEXT,"
            " created_at INTEGER, last_seen_at INTEGER, expires_at INTEGER)"
        )
        await auth_schema.initialize_sessions(connection, 2)
        await auth_schema.initialize_sessions(connection, 2)
    columns = {
        str(row["name"])
        for row in await temp_db.fetch_all("SELECT name FROM pragma_table_info('sessions')")
    }
    assert {"device_id", "client_kind"} <= columns


CHROME_ON_WINDOWS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/131.0.0.0 Safari/537.36"
)


def _sign_in_fresh(
    client: TestClient, username: str, device: str | None, said: str = CHROME_ON_WINDOWS
) -> TestClient:
    """A sign-in from a browser with no session yet, carrying `device` as its device cookie."""
    client.cookies.clear()
    if device is not None:
        client.cookies.set(DEVICE_COOKIE_NAME, device)
    answer = client.post(
        "/api/auth/login",
        json={"username": username, "password": PASSWORD},
        headers={CLIENT_HEADER: "computer", "user-agent": said},
    )
    assert answer.status_code == 200, answer.text
    client.headers[CSRF_HEADER_NAME] = str(answer.json()["csrf_token"])
    return client


def _write(client: TestClient, sql: str, values: tuple[object, ...]) -> None:
    path = client.app.state.database.path  # type: ignore[attr-defined]

    async def run() -> None:
        database = Database(path, readers=1)
        await database.connect()
        try:
            await database.execute(sql, values)
        finally:
            await database.close()

    asyncio.run(run())


def _sessions(client: TestClient) -> list[dict[str, Any]]:
    return _read(
        client,
        "SELECT u.username AS who, s.device_id AS device, s.device_name AS name"
        " FROM sessions s JOIN users u ON u.id = s.user_id ORDER BY u.username, s.created_at",
    )


def test_a_new_sign_in_replaces_the_same_users_sign_in_on_the_same_device_only(
    client: TestClient,
) -> None:
    _setup(client)
    made = client.post("/api/auth/users", json={"username": "fennick", "password": PASSWORD})
    assert made.status_code == 201, made.text
    one, two = "a" * 22, "b" * 22

    # The guest on two devices, as two people sharing it are: neither ends the other.
    _sign_in_fresh(client, "fennick", one)
    _sign_in_fresh(client, "fennick", two)
    # The admin on the guest's first device id: another user, so the guest keeps theirs.
    _sign_in_fresh(client, "wren", one)
    # And a sign-in kept from before devices were, with none, is never matched.
    _sign_in_fresh(client, "fennick", None)
    _write(client, "UPDATE sessions SET device_id = NULL WHERE device_id NOT IN (?, ?)", (one, two))
    before = _sessions(client)
    assert sorted(str(row["device"]) for row in before if row["who"] == "fennick") == [
        "None",
        one,
        two,
    ]

    # The guest again on the first device: that device's older sign-in goes, the rest stay.
    _sign_in_fresh(client, "fennick", one)
    after = _sessions(client)
    guest = [row["device"] for row in after if row["who"] == "fennick"]
    assert sorted(str(device) for device in guest) == sorted(["None", one, two])
    assert len([row for row in after if row["who"] == "fennick"]) == 3
    assert [row["device"] for row in after if row["who"] == "wren"].count(one) == 1
    assert {row["name"] for row in after if row["device"] == one} == {"Chrome on Windows"}


def test_a_refused_sign_in_ends_nothing(client: TestClient) -> None:
    _setup(client)
    device = client.cookies.get(DEVICE_COOKIE_NAME)
    client.cookies.clear()
    client.cookies.set(DEVICE_COOKIE_NAME, str(device))
    refused = client.post(
        "/api/auth/login", json={"username": "wren", "password": "not-the-password-at-all"}
    )
    assert refused.status_code == 401
    assert len(_sessions(client)) == 1


def test_expired_sessions_are_cleared_at_the_next_sign_in(client: TestClient) -> None:
    _setup(client)
    _write(client, "UPDATE sessions SET expires_at = 1", ())
    _sign_in_fresh(client, "wren", None)
    (left,) = _read(client, "SELECT expires_at FROM sessions")
    assert int(left["expires_at"]) > 1


@pytest.mark.parametrize(
    ("said", "kind", "name"),
    [
        (CHROME_ON_WINDOWS, "computer", "Chrome on Windows"),
        (CHROME_ON_WINDOWS + " Edg/131.0.0.0", "computer", "Edge on Windows"),
        (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15"
            " (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
            "phone",
            "Safari on iPhone",
        ),
        (
            "Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0",
            "computer",
            "Firefox on Linux",
        ),
        (CHROME_ON_WINDOWS + " Electron/33.0.0", "app", "Sift on Windows"),
        ("node", "app", "Sift"),
        ("python-requests/2.32", "unknown", None),
        (None, "unknown", None),
        ("Mozilla/5.0 (Linux; Android 14)", "phone", "Browser on Android"),
    ],
)
def test_a_device_is_named_from_a_fixed_list_of_words(
    said: str | None, kind: str, name: str | None
) -> None:
    assert device_name(said, kind) == name


async def test_the_sessions_step_adds_the_device_name_once(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await connection.execute("CREATE TABLE users (id TEXT PRIMARY KEY, role TEXT)")
        await connection.execute(
            "CREATE TABLE sessions (id TEXT PRIMARY KEY, user_id TEXT, token_hash TEXT,"
            " created_at INTEGER, last_seen_at INTEGER, expires_at INTEGER, device_id TEXT,"
            " client_kind TEXT, home_only INTEGER, proved_at INTEGER, outside INTEGER)"
        )
        await auth_schema.initialize_sessions(connection, 6)
        await auth_schema.initialize_sessions(connection, 6)
    columns = {
        str(row["name"])
        for row in await temp_db.fetch_all("SELECT name FROM pragma_table_info('sessions')")
    }
    assert "device_name" in columns
