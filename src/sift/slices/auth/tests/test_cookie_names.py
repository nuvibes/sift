# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.http import (
    CSRF_HEADER_NAME,
    SECURE_SESSION_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    session_token_in,
)
from sift.slices.auth.crypto import derive_csrf_token
from sift.testing.authz import booted
from sift.testing.outside import from_outside, open_to_outside

ADMIN = "C0rrect-horse-battery!"
GUEST = "An0ther-long-passw0rd!"


@pytest.fixture
def app(tmp_path: Path) -> Iterator[TestClient]:
    with booted(tmp_path) as client:
        open_to_outside(client.app)
        yield client


def _ask(
    app: TestClient,
    method: str,
    path: str,
    *,
    https: bool,
    cookies: dict[str, str] | None = None,
    body: Any = None,
) -> Any:
    headers = from_outside() if https else {}
    if cookies:
        headers["cookie"] = "; ".join(f"{name}={value}" for name, value in cookies.items())
        token = session_token_in(cookies)
        if token:
            headers[CSRF_HEADER_NAME] = derive_csrf_token(token)
    app.cookies.clear()
    return app.request(method, f"/api{path}", headers=headers, json=body)


def _set(answer: Any) -> dict[str, str]:
    return {
        said.partition("=")[0]: said.partition("=")[2].lower()
        for said in answer.headers.get_list("set-cookie")
    }


def _value(answer: Any, name: str) -> str:
    for said in answer.headers.get_list("set-cookie"):
        if said.startswith(f"{name}="):
            return str(said.partition("=")[2].split(";", 1)[0])
    return ""


@pytest.fixture
def admin_at_home(app: TestClient) -> str:
    made = _ask(
        app, "POST", "/auth/setup", https=False, body={"username": "kate", "password": ADMIN}
    )
    assert made.status_code == 201, made.text
    return _value(made, SESSION_COOKIE_NAME)


@pytest.fixture
def guest_outside(app: TestClient, admin_at_home: str) -> str:
    home = {SESSION_COOKIE_NAME: admin_at_home}
    body = {"username": "visitor", "password": GUEST}
    assert _ask(app, "POST", "/auth/users", https=False, cookies=home, body=body).status_code == 201
    signed = _ask(app, "POST", "/auth/login", https=True, body=body)
    assert signed.status_code == 200, signed.text
    return _value(signed, SECURE_SESSION_COOKIE_NAME)


def test_at_home_the_cookie_keeps_its_plain_name(app: TestClient, admin_at_home: str) -> None:
    signed = _ask(
        app, "POST", "/auth/login", https=False, body={"username": "kate", "password": ADMIN}
    )
    assert set(_set(signed)) >= {SESSION_COOKIE_NAME}
    assert SECURE_SESSION_COOKIE_NAME not in _set(signed)
    assert "secure" not in _set(signed)[SESSION_COOKIE_NAME]


def test_over_https_the_cookie_is_one_no_other_host_can_set(
    app: TestClient, guest_outside: str
) -> None:
    signed = _ask(
        app, "POST", "/auth/login", https=True, body={"username": "visitor", "password": GUEST}
    )
    given = _set(signed)[SECURE_SESSION_COOKIE_NAME]
    assert "secure" in given and "path=/" in given and "domain" not in given
    assert "httponly" in given and "samesite=lax" in given
    assert "max-age=0" in _set(signed)[SESSION_COOKIE_NAME]
    me = _ask(
        app, "GET", "/auth/me", https=True, cookies={SECURE_SESSION_COOKIE_NAME: guest_outside}
    )
    assert (me.status_code, me.json()["username"]) == (200, "visitor")


def test_a_cookie_planted_under_the_plain_name_does_not_replace_the_session(
    app: TestClient, admin_at_home: str, guest_outside: str
) -> None:
    again = _ask(
        app, "POST", "/auth/login", https=True, body={"username": "visitor", "password": GUEST}
    )
    planted = _value(again, SECURE_SESSION_COOKIE_NAME)
    assert planted and planted != guest_outside
    victim = {SESSION_COOKIE_NAME: planted, SECURE_SESSION_COOKIE_NAME: guest_outside}

    assert _ask(app, "POST", "/auth/logout", https=True, cookies=victim).status_code == 204

    own = _ask(
        app, "GET", "/auth/me", https=True, cookies={SECURE_SESSION_COOKIE_NAME: guest_outside}
    )
    other = _ask(app, "GET", "/auth/me", https=True, cookies={SECURE_SESSION_COOKIE_NAME: planted})
    assert (own.status_code, other.status_code) == (401, 200)


def test_a_session_begun_under_the_plain_name_is_kept_and_moved_over_https(
    app: TestClient, admin_at_home: str, guest_outside: str
) -> None:
    kept = {SESSION_COOKIE_NAME: guest_outside}

    me = _ask(app, "GET", "/auth/me", https=True, cookies=kept)

    assert (me.status_code, me.json()["username"]) == (200, "visitor")
    assert _value(me, SECURE_SESSION_COOKIE_NAME) == guest_outside
    assert "max-age=0" in _set(me)[SESSION_COOKIE_NAME]
    home = _ask(app, "GET", "/auth/me", https=False, cookies={SESSION_COOKIE_NAME: admin_at_home})
    assert home.status_code == 200 and not _set(home).get(SECURE_SESSION_COOKIE_NAME)
    held = _ask(
        app, "GET", "/auth/me", https=True, cookies={SECURE_SESSION_COOKIE_NAME: guest_outside}
    )
    assert held.status_code == 200 and SECURE_SESSION_COOKIE_NAME not in _set(held)


def test_signing_out_takes_both_names_away(app: TestClient, guest_outside: str) -> None:
    out = _ask(
        app, "POST", "/auth/logout", https=True, cookies={SECURE_SESSION_COOKIE_NAME: guest_outside}
    )
    assert out.status_code == 204
    assert "max-age=0" in _set(out)[SESSION_COOKIE_NAME]
    assert "max-age=0" in _set(out)[SECURE_SESSION_COOKIE_NAME]


@pytest.mark.parametrize(
    ("setting", "https", "name", "taken_away"),
    [
        ("true", False, SECURE_SESSION_COOKIE_NAME, SESSION_COOKIE_NAME),
        ("false", True, SESSION_COOKIE_NAME, SECURE_SESSION_COOKIE_NAME),
    ],
)
def test_the_operators_word_on_https_outranks_how_the_request_came(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    setting: str,
    https: bool,
    name: str,
    taken_away: str,
) -> None:
    monkeypatch.setenv("SIFT_COOKIE_SECURE", setting)
    guest = {"username": "visitor", "password": GUEST}
    with booted(tmp_path) as app:
        open_to_outside(app.app)
        body = {"username": "kate", "password": ADMIN}
        made = _ask(app, "POST", "/auth/setup", https=False, body=body)
        held = {name: _value(made, name)}
        added = _ask(app, "POST", "/auth/users", https=False, cookies=held, body=guest)
        assert added.status_code == 201, added.text
        signed = _ask(app, "POST", "/auth/login", https=https, body=guest)

    assert signed.status_code == 200, signed.text
    assert _value(signed, name)
    assert ("secure" in _set(signed)[name]) is (setting == "true")
    assert not _value(signed, taken_away).strip('"')
