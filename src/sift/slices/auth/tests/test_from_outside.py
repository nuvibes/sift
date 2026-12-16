# SPDX-License-Identifier: AGPL-3.0-or-later
"""Signing in from the internet, over real HTTP: codes, invites, devices, and what a session taken
from somebody can and cannot do."""

from __future__ import annotations

import asyncio
import base64
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Role, Viewer
from sift.kernel.client import Client
from sift.kernel.db import Database
from sift.kernel.front_door import HOME_ONLY
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.slices.auth import AuthService, codes
from sift.slices.auth.crypto import derive_csrf_token
from sift.slices.auth.errors import CodeAlreadyOn, InvalidCredentials, NoSuchInvite
from sift.testing.authz import booted
from sift.testing.outside import from_outside, open_to_outside

pytestmark = [pytest.mark.integration]

ADMIN = "Corr3ct-Horse!staple9"
GUEST = "An0ther-Secur3!keyword"
CHOSEN = "Ch0sen-by-the-guest!7"

#: Held still, so no code runs out while a test is between two requests.
NOW = int(time.time())


@dataclass
class Person:
    """One browser: its session, at home or away."""

    browser: TestClient
    token: str = ""

    def ask(self, method: str, path: str, *, away: bool = False, body: Any = None) -> Any:
        headers = from_outside() if away else {}
        if self.token:
            headers["cookie"] = f"{SESSION_COOKIE_NAME}={self.token}"
            headers[CSRF_HEADER_NAME] = derive_csrf_token(self.token)
        # One client, so one event loop; nothing is kept between two people but what they hold.
        self.browser.cookies.clear()
        answer = self.browser.request(method, f"/api{path}", headers=headers, json=body)
        given = answer.cookies.get(SESSION_COOKIE_NAME) or _cookie(answer)
        if given:
            self.token = given
        return answer

    def sign_in(
        self, name: str, password: str, *, away: bool = False, code: str | None = None
    ) -> Any:
        body = {"username": name, "password": password, "code": code}
        return self.ask("POST", "/auth/login", away=away, body=body)


def _cookie(answer: Any) -> str:
    """The session off the raw header: a Secure cookie is not kept by a client on plain http."""
    for said in answer.headers.get_list("set-cookie"):
        name, _, rest = said.partition("=")
        if name == SESSION_COOKIE_NAME:
            return str(rest.split(";", 1)[0])
    return ""


@pytest.fixture
def app(tmp_path: Path) -> Iterator[TestClient]:
    with booted(tmp_path) as client:
        open_to_outside(client.app)
        client.app.state.auth._clock = lambda: NOW  # type: ignore[attr-defined]
        yield client


@pytest.fixture
def admin(app: TestClient) -> Person:
    person = Person(app)
    made = person.ask("POST", "/auth/setup", body={"username": "kate", "password": ADMIN})
    assert made.status_code == 201, made.text
    return person


@pytest.fixture
def guest_id(admin: Person) -> str:
    made = admin.ask("POST", "/auth/users", body={"username": "visitor", "password": GUEST})
    return str(made.json()["id"])


def secret_of(offer: Any) -> bytes:
    typed = offer.json()["typed"]
    return base64.b32decode(typed + "=" * (-len(typed) % 8))


def code_for(secret: bytes, steps: int = 0) -> str:
    return codes.code_at(secret, NOW // codes.STEP_SECONDS + steps)


def turn_on(person: Person, password: str, *, away: bool = False) -> tuple[bytes, list[str]]:
    offer = person.ask("POST", "/auth/codes/offer", away=away, body={"password": password})
    assert offer.status_code == 200, offer.text
    secret = secret_of(offer)
    on = person.ask(
        "POST", "/auth/codes", away=away, body={"password": password, "code": code_for(secret, -1)}
    )
    assert on.status_code == 200, on.text
    return secret, on.json()["codes"]


# --- an admin --------------------------------------------------------------------------------


def test_with_no_code_set_up_an_admin_is_refused_as_a_wrong_password_is(
    app: TestClient, admin: Person
) -> None:
    right = Person(app).sign_in("kate", ADMIN, away=True)
    wrong = Person(app).sign_in("kate", "Wr0ng-entirely!pass", away=True)
    assert right.status_code == wrong.status_code == 401
    assert right.json() == wrong.json()
    assert "sift-code" not in right.headers
    assert not right.headers.get_list("set-cookie")


def test_an_admin_needs_the_code_from_outside_and_not_at_home(
    app: TestClient, admin: Person
) -> None:
    secret, _backup = turn_on(admin, ADMIN)
    away = Person(app)

    asked = away.sign_in("kate", ADMIN, away=True)
    assert (asked.status_code, asked.headers["sift-code"]) == (401, "asked")
    assert not away.token
    assert away.sign_in("kate", ADMIN, away=True, code="000000").status_code == 401
    assert "sift-code" not in away.sign_in("kate", GUEST, away=True, code="000000").headers

    assert away.sign_in("kate", ADMIN, away=True, code=code_for(secret)).status_code == 200
    assert away.ask("GET", "/auth/me", away=True).json()["outside"] is True
    assert Person(app).sign_in("kate", ADMIN).status_code == 200


def test_a_code_signs_in_once(app: TestClient, admin: Person) -> None:
    secret, _backup = turn_on(admin, ADMIN)
    code = code_for(secret)
    assert Person(app).sign_in("kate", ADMIN, away=True, code=code).status_code == 200
    assert Person(app).sign_in("kate", ADMIN, away=True, code=code).status_code == 401


def test_a_backup_code_signs_in_once_and_is_counted(app: TestClient, admin: Person) -> None:
    _secret, backup = turn_on(admin, ADMIN)
    assert len(backup) == codes.BACKUP_CODES
    assert Person(app).sign_in("kate", ADMIN, away=True, code=backup[0]).status_code == 200
    assert Person(app).sign_in("kate", ADMIN, away=True, code=backup[0]).status_code == 401
    assert admin.ask("GET", "/auth/codes").json() == {
        "on": True,
        "backup_codes_left": codes.BACKUP_CODES - 1,
    }


def test_wrong_codes_shut_the_code_for_a_while_even_to_the_right_one(
    app: TestClient, admin: Person
) -> None:
    secret, _backup = turn_on(admin, ADMIN)
    thief = Person(app)
    answers = [thief.sign_in("kate", ADMIN, away=True, code="000000").status_code for _ in range(6)]
    assert answers == [401] * 5 + [429]
    assert thief.sign_in("kate", ADMIN, away=True, code=code_for(secret)).status_code == 429
    # At home nothing is asked, so a thief cannot keep the admin out.
    assert Person(app).sign_in("kate", ADMIN).status_code == 200


def test_a_session_begun_at_home_opens_nothing_outside(app: TestClient, admin: Person) -> None:
    turn_on(admin, ADMIN)
    assert admin.ask("GET", "/auth/me").status_code == 200
    assert admin.ask("GET", "/auth/me", away=True).status_code == 401
    assert admin.ask("GET", "/auth/users", away=True).status_code == 401


def test_a_session_taken_from_an_admin_away_lets_nobody_in_and_deletes_nothing(
    app: TestClient, admin: Person, guest_id: str
) -> None:
    secret, _backup = turn_on(admin, ADMIN)
    away = Person(app)
    away.sign_in("kate", ADMIN, away=True, code=code_for(secret))
    service = app.app.state.auth  # type: ignore[attr-defined]
    service._clock = lambda: NOW + 3600

    risky = [
        ("POST", "/auth/users", {"username": "x", "password": GUEST}),
        ("POST", f"/auth/users/{guest_id}/invite", None),
        ("POST", f"/auth/users/{guest_id}/password", {"new_password": CHOSEN}),
        ("POST", "/assets/delete", {"asset_ids": ["x"]}),
        ("PUT", "/settings", {"values": {"guests.can_save_to_device": True}}),
    ]
    for method, path, body in risky:
        refused = away.ask(method, path, away=True, body=body)
        assert (refused.status_code, refused.headers.get("sift-asks")) == (403, "password"), path
        assert "sift-asks" not in admin.ask(method, path, body=body).headers

    assert away.ask("POST", "/auth/again", away=True, body={"password": GUEST}).status_code == 401
    assert away.ask("POST", "/auth/again", away=True, body={"password": ADMIN}).status_code == 204
    let = away.ask("PUT", "/settings", away=True, body=risky[-1][2])
    assert let.status_code == 204


def test_an_admin_away_cannot_reach_the_computer(app: TestClient, admin: Person) -> None:
    secret, _backup = turn_on(admin, ADMIN)
    away = Person(app)
    away.sign_in("kate", ADMIN, away=True, code=code_for(secret))
    for method, path, body in [
        ("GET", "/library/browse", None),
        ("POST", "/backup/restore", {}),
        ("POST", "/auth/codes/off", {"password": ADMIN}),
        ("PUT", "/settings", {"values": {"network.public_address": "other.example.net"}}),
        ("PUT", "/settings", {"values": {"no.such.setting": 1}}),
    ]:
        refused = away.ask(method, path, away=True, body=body)
        assert (refused.status_code, refused.json()["detail"]) == (403, HOME_ONLY), path


def test_the_first_admin_is_made_only_at_home(tmp_path: Path) -> None:
    with booted(tmp_path) as client:
        open_to_outside(client.app)
        person = Person(client)
        body = {"username": "thief", "password": ADMIN}
        assert person.ask("POST", "/auth/setup", away=True, body=body).status_code == 403
        assert person.ask("GET", "/auth/status").json()["needs_setup"] is True


def test_a_new_password_keeps_the_code_and_turning_it_off_shuts_the_outside(
    app: TestClient, admin: Person
) -> None:
    secret, backup = turn_on(admin, ADMIN)
    changed = admin.ask(
        "POST", "/auth/password", body={"old_password": ADMIN, "new_password": CHOSEN}
    )
    assert changed.status_code == 204
    assert Person(app).sign_in("kate", CHOSEN, away=True, code=code_for(secret)).status_code == 200

    assert admin.ask("POST", "/auth/codes/off", body={"password": ADMIN}).status_code == 401
    assert admin.ask("POST", "/auth/codes/off", body={"password": CHOSEN}).status_code == 204
    shut = Person(app).sign_in("kate", CHOSEN, away=True, code=backup[1])
    assert (shut.status_code, "sift-code" in shut.headers) == (401, False)


def test_a_code_not_given_back_is_asked_of_nobody(app: TestClient, admin: Person) -> None:
    offer = admin.ask("POST", "/auth/codes/offer", body={"password": ADMIN})
    assert offer.headers["cache-control"] == "no-store"
    wrong = admin.ask("POST", "/auth/codes", body={"password": ADMIN, "code": "000000"})
    assert wrong.status_code == 422
    assert admin.ask("GET", "/auth/codes").json()["on"] is False
    turn_on(admin, ADMIN)
    again = admin.ask("POST", "/auth/codes/offer", body={"password": ADMIN})
    assert again.status_code == 409


# --- guests ----------------------------------------------------------------------------------


def test_a_guest_signs_in_from_outside_with_a_password_alone(
    app: TestClient, admin: Person, guest_id: str
) -> None:
    guest = Person(app)
    assert guest.sign_in("visitor", GUEST, away=True).status_code == 200
    assert guest.ask("GET", "/auth/me", away=True).json()["id"] == guest_id


def test_a_guest_who_turns_codes_on_is_asked_and_their_other_devices_stay_home(
    app: TestClient, admin: Person, guest_id: str
) -> None:
    first, second = Person(app), Person(app)
    first.sign_in("visitor", GUEST, away=True)
    second.sign_in("visitor", GUEST, away=True)
    secret, _backup = turn_on(first, GUEST, away=True)
    assert first.ask("GET", "/auth/me", away=True).status_code == 200
    assert second.ask("GET", "/auth/me", away=True).status_code == 401
    assert Person(app).sign_in("visitor", GUEST, away=True).headers["sift-code"] == "asked"
    assert (
        Person(app).sign_in("visitor", GUEST, away=True, code=code_for(secret)).status_code == 200
    )


def test_nobody_sharing_a_guest_can_shut_out_the_rest(
    app: TestClient, admin: Person, guest_id: str
) -> None:
    admin.ask("PUT", "/settings", body={"values": {"guests.can_change_sign_in": False}})
    one = Person(app)
    one.sign_in("visitor", GUEST, away=True)
    assert one.ask("GET", "/auth/me", away=True).json()["may_change_sign_in"] is False
    for method, path, body in [
        ("POST", "/auth/password", {"old_password": GUEST, "new_password": CHOSEN}),
        ("PUT", "/auth/pin", {"pin": "135790", "current_password": GUEST}),
        ("POST", f"/auth/users/{guest_id}/username", {"username": "mine"}),
        ("POST", "/auth/codes/offer", {"password": GUEST}),
        ("POST", "/auth/codes", {"password": GUEST, "code": "000000"}),
        ("POST", "/auth/codes/off", {"password": GUEST}),
        ("GET", "/auth/sessions", None),
        ("DELETE", "/auth/sessions/x", None),
    ]:
        assert one.ask(method, path, away=True, body=body).status_code == 403, path
    # An admin's own is always theirs.
    assert admin.ask("GET", "/auth/sessions").status_code == 200


# --- invites ---------------------------------------------------------------------------------


def test_an_invite_sets_a_password_once(app: TestClient, admin: Person, guest_id: str) -> None:
    held = Person(app)
    held.sign_in("visitor", GUEST, away=True)
    link = admin.ask("POST", f"/auth/users/{guest_id}/invite").json()["token"]

    visitor = Person(app)
    look = visitor.ask("POST", "/auth/invite/look", away=True, body={"token": link})
    assert look.json() == {"username": "visitor"}
    weak = visitor.ask("POST", "/auth/invite", away=True, body={"token": link, "password": "short"})
    assert weak.status_code == 422
    body = {"token": link, "password": CHOSEN}
    assert visitor.ask("POST", "/auth/invite", away=True, body=body).status_code == 200
    assert visitor.ask("GET", "/auth/me", away=True).json()["username"] == "visitor"

    again = Person(app).ask("POST", "/auth/invite", away=True, body=body)
    unknown = Person(app).ask("POST", "/auth/invite/look", away=True, body={"token": "x"})
    assert (again.status_code, again.json()) == (unknown.status_code, unknown.json())
    # What was signed in on the old password is out, and the old password with it.
    assert held.ask("GET", "/auth/me", away=True).status_code == 401
    assert Person(app).sign_in("visitor", GUEST, away=True).status_code == 401


def test_an_invite_ends_when_replaced_when_the_guest_is_off_and_after_a_week(
    app: TestClient, admin: Person, guest_id: str
) -> None:
    def works(link: str) -> bool:
        asked = Person(app).ask("POST", "/auth/invite/look", body={"token": link})
        return bool(asked.status_code == 200)

    def make() -> str:
        return str(admin.ask("POST", f"/auth/users/{guest_id}/invite").json()["token"])

    first, second = make(), make()
    assert (works(first), works(second)) == (False, True)
    admin.ask("PUT", f"/auth/users/{guest_id}/disabled", body={"disabled": True})
    assert not works(second)
    admin.ask("PUT", f"/auth/users/{guest_id}/disabled", body={"disabled": False})
    assert not works(second)
    third = make()
    admin.ask("POST", f"/auth/users/{guest_id}/password", body={"new_password": CHOSEN})
    assert not works(third)
    fourth = make()
    service = app.app.state.auth  # type: ignore[attr-defined]
    service._clock = lambda: NOW + 7 * 24 * 3600
    assert not works(fourth)


def test_no_invite_is_made_for_an_admin(admin: Person) -> None:
    own = admin.ask("GET", "/auth/me").json()["id"]
    assert admin.ask("POST", f"/auth/users/{own}/invite").status_code == 403
    assert admin.ask("POST", "/auth/users/nobody/invite").status_code == 404
    assert admin.ask("POST", f"/auth/users/{own}/sign-out").status_code == 403
    assert admin.ask("POST", "/auth/users/nobody/sign-out").status_code == 404


# --- devices ---------------------------------------------------------------------------------


def test_a_user_sees_and_ends_only_their_own_devices(
    app: TestClient, admin: Person, guest_id: str
) -> None:
    here, lost = Person(app), Person(app)
    here.sign_in("visitor", GUEST, away=True)
    lost.sign_in("visitor", GUEST, away=True)
    listed = here.ask("GET", "/auth/sessions", away=True).json()
    assert sorted(one["current"] for one in listed) == [False, True]
    other = next(one["id"] for one in listed if not one["current"])

    assert admin.ask("DELETE", f"/auth/sessions/{other}").status_code == 404
    assert here.ask("DELETE", f"/auth/sessions/{other}", away=True).status_code == 204
    assert lost.ask("GET", "/auth/me", away=True).status_code == 401
    assert here.ask("GET", "/auth/me", away=True).status_code == 200


def test_an_admin_signs_a_guest_out_everywhere(
    app: TestClient, admin: Person, guest_id: str
) -> None:
    people = [Person(app) for _ in range(3)]
    for one in people:
        one.sign_in("visitor", GUEST, away=True)
    counted = {u["id"]: u["signed_in"] for u in admin.ask("GET", "/auth/users").json()}
    assert counted[guest_id] == 3
    assert admin.ask("POST", f"/auth/users/{guest_id}/sign-out").status_code == 204
    assert {one.ask("GET", "/auth/me", away=True).status_code for one in people} == {401}
    assert Person(app).sign_in("visitor", GUEST, away=True).status_code == 200


# --- two at once, and a damaged library ----------------------------------------------------------


async def test_two_people_holding_one_link_are_let_in_once(
    make_service: Callable[..., AuthService],
) -> None:
    service = make_service()
    admin = await service.create_first_admin("kate", ADMIN)
    guest = await service.create_guest(Viewer(admin.user_id, Role.ADMIN), "visitor", GUEST)
    link = (await service.invite(guest.id)).token
    both = await asyncio.gather(
        service.accept_invite(link, CHOSEN),
        service.accept_invite(link, GUEST + "x"),
        return_exceptions=True,
    )
    assert sorted(isinstance(one, NoSuchInvite) for one in both) == [False, True]


async def test_one_code_raced_by_several_lets_in_one(
    make_service: Callable[..., AuthService],
) -> None:
    service = make_service(clock=lambda: float(NOW))
    admin = await service.create_first_admin("kate", ADMIN)
    offered = await service.codes.offer(admin.user_id, "kate", ADMIN)
    secret = base64.b32decode(offered.typed)
    assert await service.codes.confirm(admin.user_id, ADMIN, code_for(secret, -1), session="x")
    with pytest.raises(CodeAlreadyOn):
        await service.codes.confirm(admin.user_id, ADMIN, code_for(secret), session="x")
    racing = await asyncio.gather(
        *(
            service.codes.check(admin.user_id, ADMIN, code_for(secret), admin=True)
            for _ in range(4)
        ),
        return_exceptions=True,
    )
    assert sum(one is None for one in racing) == 1


async def test_a_session_kept_in_memory_over_a_damaged_library_stays_at_home(
    make_service: Callable[..., AuthService], auth_db: Database
) -> None:
    now = [float(NOW)]
    service = make_service(clock=lambda: now[0])
    await service.create_first_admin("kate", ADMIN)
    auth_db.damage.found(source="test", detail="torn page")
    held = await service.login("kate", ADMIN)
    found = await service.resolve_session_state(held.session_token)
    assert found is not None and found.home_only
    await service.note_device(held.session_token, Client("app", None))
    now[0] += 60 * 24 * 3600
    assert await service.resolve_session_state(held.session_token) is None
    await service.logout(held.session_token)
    assert await service.resolve_session_state(held.session_token) is None


async def test_guesses_from_outside_never_slow_the_same_name_at_home(
    make_service: Callable[..., AuthService],
) -> None:
    waited: list[float] = []

    async def sleep(seconds: float) -> None:
        waited.append(seconds)

    service = make_service(sleep=sleep)
    await service.create_first_admin("kate", ADMIN)
    for _ in range(8):
        with pytest.raises(InvalidCredentials):
            await service.login("kate", "Wr0ng-entirely!pass", outside=True)
    assert max(waited) > 10
    waited.clear()
    await service.login("kate", ADMIN)
    assert not any(waited)
