# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.main import create_app
from sift.slices import auth
from sift.slices.auth import AuthService, Hasher
from sift.slices.auth.crypto import resolve_argon2_params

pytestmark = [pytest.mark.integration]

PASSWORD = "Corr3ct-Horse!staple9"
GUEST_PASSWORD = "An0ther-Secur3!keyword"
GUEST_PASSWORD_TWO = "Third-Passw0rd!phrase"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    with TestClient(create_app()) as c:
        app = c.app
        app.state.auth = AuthService(  # type: ignore[attr-defined]
            app.state.database,  # type: ignore[attr-defined]
            hasher=Hasher(resolve_argon2_params(None)),
            master_keys=app.state.master_keys,  # type: ignore[attr-defined]
            queue=app.state.queue,  # type: ignore[attr-defined]
            session_ttl_seconds=auth.DEFAULT_SESSION_DAYS * 24 * 60 * 60,
        )
        yield c
    get_settings.cache_clear()


def _csrf(client: TestClient) -> dict[str, str]:
    return {CSRF_HEADER_NAME: client.get("/api/auth/me").json()["csrf_token"]}


def _session_of(client: TestClient) -> str:
    return str(client.cookies.get(SESSION_COOKIE_NAME))


def _become(client: TestClient, session: str) -> None:
    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE_NAME, session)


def _admin(client: TestClient) -> None:
    response = client.post("/api/auth/setup", json={"username": "kate", "password": PASSWORD})
    assert response.status_code == 201, response.text


def _make_guest(client: TestClient, username: str = "sam", password: str = GUEST_PASSWORD) -> str:
    response = client.post(
        "/api/auth/users",
        json={"username": username, "password": password},
        headers=_csrf(client),
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _sign_in(client: TestClient, username: str, password: str) -> int:
    client.cookies.clear()
    return int(
        client.post(
            "/api/auth/login", json={"username": username, "password": password}
        ).status_code
    )


def test_an_admin_creates_a_guest_who_can_then_sign_in(client: TestClient) -> None:
    _admin(client)

    created = client.post(
        "/api/auth/users",
        json={"username": "sam", "password": GUEST_PASSWORD},
        headers=_csrf(client),
    )

    assert created.status_code == 201
    assert created.json()["role"] == "guest"
    assert created.json()["disabled"] is False

    assert _sign_in(client, "sam", GUEST_PASSWORD) == 200
    assert client.get("/api/auth/me").json()["role"] == "guest"


def test_a_guest_changes_the_password_the_admin_chose(client: TestClient) -> None:
    _admin(client)
    _make_guest(client)
    allowed = client.put(
        "/api/settings",
        json={"values": {"guests.can_change_sign_in": True}},
        headers=_csrf(client),
    )
    assert allowed.is_success, allowed.text
    _sign_in(client, "sam", GUEST_PASSWORD)

    changed = client.post(
        "/api/auth/password",
        json={"old_password": GUEST_PASSWORD, "new_password": GUEST_PASSWORD_TWO},
        headers=_csrf(client),
    )

    assert changed.status_code == 204
    assert _sign_in(client, "sam", GUEST_PASSWORD) == 401
    assert _sign_in(client, "sam", GUEST_PASSWORD_TWO) == 200


def test_a_guest_whose_admin_manages_the_sign_in_still_creates_a_pin(client: TestClient) -> None:
    _admin(client)
    _make_guest(client)
    _sign_in(client, "sam", GUEST_PASSWORD)
    assert client.get("/api/auth/me").json()["may_change_sign_in"] is False
    hide = {"json": {"vault": True}, "headers": _csrf(client)}

    assert client.put("/api/people/nobody/vault", **hide).status_code == 409
    wrong = client.put(
        "/api/auth/pin",
        json={"pin": "246810", "current_password": GUEST_PASSWORD_TWO},
        headers=_csrf(client),
    )
    assert wrong.status_code == 401
    made = client.put(
        "/api/auth/pin",
        json={"pin": "246810", "current_password": GUEST_PASSWORD},
        headers=_csrf(client),
    )
    assert made.status_code == 204, made.text
    assert client.put("/api/people/nobody/vault", **hide).status_code == 404
    changed = client.put(
        "/api/auth/pin",
        json={"pin": "135791", "current_password": GUEST_PASSWORD},
        headers=_csrf(client),
    )
    assert changed.status_code == 204

    password = client.post(
        "/api/auth/password",
        json={"old_password": GUEST_PASSWORD, "new_password": GUEST_PASSWORD_TWO},
        headers=_csrf(client),
    )
    codes = client.post(
        "/api/auth/codes/offer", json={"password": GUEST_PASSWORD}, headers=_csrf(client)
    )
    devices = client.get("/api/auth/sessions")
    assert [password.status_code, codes.status_code, devices.status_code] == [403, 403, 403]
    assert _sign_in(client, "sam", GUEST_PASSWORD) == 200


def test_a_name_that_is_already_an_account_is_refused_by_name(client: TestClient) -> None:
    _admin(client)
    _make_guest(client)

    again = client.post(
        "/api/auth/users",
        json={"username": "sam", "password": GUEST_PASSWORD_TWO},
        headers=_csrf(client),
    )

    assert again.status_code == 409


def test_a_name_that_differs_only_in_case_is_the_same_account(client: TestClient) -> None:
    _admin(client)
    _make_guest(client)

    again = client.post(
        "/api/auth/users",
        json={"username": "SAM", "password": GUEST_PASSWORD_TWO},
        headers=_csrf(client),
    )

    assert again.status_code == 409


def test_a_blank_username_is_refused(client: TestClient) -> None:
    _admin(client)

    response = client.post(
        "/api/auth/users",
        json={"username": "   ", "password": GUEST_PASSWORD},
        headers=_csrf(client),
    )

    assert response.status_code == 409


def test_a_guests_first_password_meets_the_same_policy_as_anybody_elses(
    client: TestClient,
) -> None:
    _admin(client)

    response = client.post(
        "/api/auth/users",
        json={"username": "sam", "password": "weak"},
        headers=_csrf(client),
    )

    assert response.status_code == 422


def test_the_account_list_names_everybody_including_the_admin(client: TestClient) -> None:
    _admin(client)
    _make_guest(client)

    listed = client.get("/api/auth/users")

    assert listed.status_code == 200
    assert [(row["username"], row["role"]) for row in listed.json()] == [
        ("kate", "admin"),
        ("sam", "guest"),
    ]


def test_disabling_a_guest_stops_them_signing_in(client: TestClient) -> None:
    _admin(client)
    guest_id = _make_guest(client)

    disabled = client.put(
        f"/api/auth/users/{guest_id}/disabled",
        json={"disabled": True},
        headers=_csrf(client),
    )

    assert disabled.status_code == 200
    assert disabled.json()["disabled"] is True
    assert _sign_in(client, "sam", GUEST_PASSWORD) == 401


def test_disabling_ends_a_session_the_guest_already_had(client: TestClient) -> None:
    _admin(client)
    guest_id = _make_guest(client)
    admin_csrf = _csrf(client)
    admin_session = _session_of(client)

    _sign_in(client, "sam", GUEST_PASSWORD)
    guest_session = _session_of(client)
    assert client.get("/api/auth/me").status_code == 200

    _become(client, admin_session)
    client.put(
        f"/api/auth/users/{guest_id}/disabled",
        json={"disabled": True},
        headers=admin_csrf,
    )

    _become(client, guest_session)
    assert client.get("/api/auth/me").status_code == 401


def test_a_session_disabling_ended_does_not_come_back_when_the_account_does(
    client: TestClient,
) -> None:
    _admin(client)
    guest_id = _make_guest(client)
    admin_csrf = _csrf(client)
    admin_session = _session_of(client)

    _sign_in(client, "sam", GUEST_PASSWORD)
    stale_session = _session_of(client)

    _become(client, admin_session)
    for state in (True, False):
        client.put(
            f"/api/auth/users/{guest_id}/disabled",
            json={"disabled": state},
            headers=admin_csrf,
        )

    _become(client, stale_session)
    assert client.get("/api/auth/me").status_code == 401
    assert _sign_in(client, "sam", GUEST_PASSWORD) == 200


def test_enabling_a_guest_again_lets_them_back_in(client: TestClient) -> None:
    _admin(client)
    guest_id = _make_guest(client)
    client.put(
        f"/api/auth/users/{guest_id}/disabled",
        json={"disabled": True},
        headers=_csrf(client),
    )

    back = client.put(
        f"/api/auth/users/{guest_id}/disabled",
        json={"disabled": False},
        headers=_csrf(client),
    )

    assert back.status_code == 200
    assert back.json()["disabled"] is False
    assert _sign_in(client, "sam", GUEST_PASSWORD) == 200


def test_an_admin_resets_a_forgotten_guest_password(client: TestClient) -> None:
    _admin(client)
    guest_id = _make_guest(client)

    reset = client.post(
        f"/api/auth/users/{guest_id}/password",
        json={"new_password": GUEST_PASSWORD_TWO},
        headers=_csrf(client),
    )

    assert reset.status_code == 204
    assert _sign_in(client, "sam", GUEST_PASSWORD) == 401
    assert _sign_in(client, "sam", GUEST_PASSWORD_TWO) == 200


def test_a_reset_ends_the_sessions_the_old_password_opened(client: TestClient) -> None:
    _admin(client)
    guest_id = _make_guest(client)
    admin_csrf = _csrf(client)
    admin_session = _session_of(client)

    _sign_in(client, "sam", GUEST_PASSWORD)
    guest_session = _session_of(client)

    _become(client, admin_session)
    client.post(
        f"/api/auth/users/{guest_id}/password",
        json={"new_password": GUEST_PASSWORD_TWO},
        headers=admin_csrf,
    )

    _become(client, guest_session)
    assert client.get("/api/auth/me").status_code == 401


def test_a_reset_password_still_has_to_meet_the_policy(client: TestClient) -> None:
    _admin(client)
    guest_id = _make_guest(client)

    response = client.post(
        f"/api/auth/users/{guest_id}/password",
        json={"new_password": "weak"},
        headers=_csrf(client),
    )

    assert response.status_code == 422


def test_deleting_a_guest_removes_the_account(client: TestClient) -> None:
    _admin(client)
    guest_id = _make_guest(client)

    removed = client.delete(f"/api/auth/users/{guest_id}", headers=_csrf(client))

    assert removed.status_code == 204
    assert [row["username"] for row in client.get("/api/auth/users").json()] == ["kate"]
    assert _sign_in(client, "sam", GUEST_PASSWORD) == 401


def test_an_admin_account_cannot_be_disabled_from_here(client: TestClient) -> None:
    _admin(client)
    admin_id = client.get("/api/auth/me").json()["id"]

    response = client.put(
        f"/api/auth/users/{admin_id}/disabled",
        json={"disabled": True},
        headers=_csrf(client),
    )

    assert response.status_code == 403
    assert client.get("/api/auth/me").status_code == 200


def test_an_admin_account_cannot_be_deleted_from_here(client: TestClient) -> None:
    _admin(client)
    admin_id = client.get("/api/auth/me").json()["id"]

    response = client.delete(f"/api/auth/users/{admin_id}", headers=_csrf(client))

    assert response.status_code == 403
    assert client.get("/api/auth/me").status_code == 200


def test_an_admin_password_cannot_be_reset_from_here(client: TestClient) -> None:
    _admin(client)
    admin_id = client.get("/api/auth/me").json()["id"]

    response = client.post(
        f"/api/auth/users/{admin_id}/password",
        json={"new_password": GUEST_PASSWORD_TWO},
        headers=_csrf(client),
    )

    assert response.status_code == 403
    assert _sign_in(client, "kate", PASSWORD) == 200


def test_an_account_that_does_not_exist_is_missing_rather_than_refused(
    client: TestClient,
) -> None:
    _admin(client)
    nowhere = "01HX0000000000000000000404"
    csrf = _csrf(client)

    assert (
        client.put(
            f"/api/auth/users/{nowhere}/disabled", json={"disabled": True}, headers=csrf
        ).status_code
        == 404
    )
    assert client.delete(f"/api/auth/users/{nowhere}", headers=csrf).status_code == 404
    assert (
        client.post(
            f"/api/auth/users/{nowhere}/password",
            json={"new_password": GUEST_PASSWORD_TWO},
            headers=csrf,
        ).status_code
        == 404
    )


def test_a_guest_cannot_reach_any_of_it(client: TestClient) -> None:
    _admin(client)
    guest_id = _make_guest(client)
    _sign_in(client, "sam", GUEST_PASSWORD)
    csrf = _csrf(client)

    assert client.get("/api/auth/users").status_code == 403
    assert (
        client.post(
            "/api/auth/users",
            json={"username": "smuggled", "password": GUEST_PASSWORD_TWO},
            headers=csrf,
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/api/auth/users/{guest_id}/disabled", json={"disabled": False}, headers=csrf
        ).status_code
        == 403
    )
    assert client.delete(f"/api/auth/users/{guest_id}", headers=csrf).status_code == 403
    assert (
        client.post(
            f"/api/auth/users/{guest_id}/password",
            json={"new_password": GUEST_PASSWORD_TWO},
            headers=csrf,
        ).status_code
        == 403
    )


def test_me_names_the_run_of_the_server_to_an_admin_only(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel import lifecycle

    _admin(client)
    first = client.get("/api/auth/me").json()["boot"]
    assert first == lifecycle.BOOT_ID
    assert client.get("/api/auth/me").json()["boot"] == first
    monkeypatch.setattr(lifecycle, "BOOT_ID", "the next run")
    assert client.get("/api/auth/me").json()["boot"] == "the next run"

    _make_guest(client)
    assert _sign_in(client, "sam", GUEST_PASSWORD) == 200
    assert client.get("/api/auth/me").json().get("boot") is None
