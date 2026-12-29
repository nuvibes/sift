# SPDX-License-Identifier: AGPL-3.0-or-later
"""Signing in from the internet, over real HTTP: codes, invites, devices, and what a session taken
from somebody can and cannot do."""

from __future__ import annotations

import asyncio
import base64
import logging
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Role, Viewer
from sift.kernel.client import DEVICE_COOKIE_NAME, Client
from sift.kernel.db import Database
from sift.kernel.front_door import HOME_ONLY
from sift.kernel.http import CSRF_HEADER_NAME, SECURE_SESSION_COOKIE_NAME, SESSION_COOKIE_NAME
from sift.kernel.wiring import DATABASE, part_of_app
from sift.slices.auth import AuthService, codes
from sift.slices.auth.crypto import derive_csrf_token
from sift.slices.auth.errors import CodeAlreadyOn, CodeNeeded, InvalidCredentials, NoSuchInvite
from sift.slices.auth.misses import (
    LATELY,
    STOPPED_SECONDS,
    FailedHour,
    failed_lately,
    note_failed,
)
from sift.slices.auth.schema import initialize_sessions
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
    #: The device cookie this browser sends, if any.
    device: str = ""

    def ask(self, method: str, path: str, *, away: bool = False, body: Any = None) -> Any:
        headers = from_outside() if away else {}
        held = [f"{DEVICE_COOKIE_NAME}={self.device}"] if self.device else []
        if self.token:
            held.append(f"{SESSION_COOKIE_NAME}={self.token}")
            headers[CSRF_HEADER_NAME] = derive_csrf_token(self.token)
        if held:
            headers["cookie"] = "; ".join(held)
        # One client, so one event loop; nothing is kept between two people but what they hold.
        self.browser.cookies.clear()
        answer = self.browser.request(method, f"/api{path}", headers=headers, json=body)
        given = _cookie(answer) or answer.cookies.get(SESSION_COOKIE_NAME)
        if given:
            self.token = given
        return answer

    def sign_in(
        self, name: str, password: str, *, away: bool = False, code: str | None = None
    ) -> Any:
        body = {"username": name, "password": password, "code": code}
        return self.ask("POST", "/auth/login", away=away, body=body)


def _cookie(answer: Any) -> str:
    """The session off the raw header, under either of its names: a Secure cookie is not kept by
    a client on plain http. A name being taken away is not a session."""
    for said in answer.headers.get_list("set-cookie"):
        name, _, rest = said.partition("=")
        value = str(rest.split(";", 1)[0])
        if name in (SESSION_COOKIE_NAME, SECURE_SESSION_COOKIE_NAME) and value.strip('"'):
            return value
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
    admin.ask("PUT", "/settings", body={"values": {"guests.can_change_sign_in": True}})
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


def test_an_admin_is_told_of_refused_sign_ins_and_which_had_the_password(
    app: TestClient, admin: Person, guest_id: str
) -> None:
    none: dict[str, Any] = {
        "tries": 0,
        "outside": 0,
        "password_right": 0,
        "last_at": None,
        "outside_hours": [],
    }
    assert admin.ask("GET", "/auth/failed").json() == none
    thief = Person(app)
    thief.sign_in("kate", "Wr0ng-entirely!pass")
    thief.sign_in("nobody-at-all", "Wr0ng-entirely!pass", away=True)
    thief.sign_in("kate", ADMIN, away=True)  # right, with no code set up to give
    turn_on(admin, ADMIN)
    thief.sign_in("kate", ADMIN, away=True)  # asked for the code, which is no refusal
    thief.sign_in("kate", ADMIN, away=True, code="000000")
    told = admin.ask("GET", "/auth/failed").json()
    assert told == {
        "tries": 4,
        "outside": 3,
        "password_right": 2,
        "last_at": NOW,
        "outside_hours": [{"at": NOW - NOW % 3600, "tries": 3}],
    }
    guest = Person(app)
    guest.sign_in("visitor", GUEST)
    assert guest.ask("GET", "/auth/failed").status_code == 403


async def test_failed_sign_ins_are_a_week_shown_and_a_month_kept(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await initialize_sessions(connection, on_disk=0)
    day = 24 * 3600
    # On the hour, so the two tries a second apart are counted in one row whenever this runs.
    now = NOW - NOW % 3600
    for at in (now - 40 * day, now - 8 * day, now - day, now - day + 1):
        await note_failed(temp_db, outside=True, password_right=False, now=at)
    told = await failed_lately(temp_db, now=now)
    assert (told.tries, told.last_at) == (2, now - day + 1)
    kept = await temp_db.fetch_all("SELECT tries FROM failed_sign_ins ORDER BY hour", ())
    assert [row["tries"] for row in kept] == [1, 2], "one row an hour, and none past a month"


async def test_the_hours_of_sign_ins_from_outside_add_up_to_their_count(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await initialize_sessions(connection, on_disk=0)
    hour = 3600
    now = NOW - NOW % hour
    for at, outside, password_right in (
        (now - 8 * 24 * hour, True, False),
        (now - 5 * hour + 9, True, False),
        (now - 5 * hour + 99, True, True),
        (now - 2 * hour + 1, True, False),
        (now - 2 * hour + 2, False, False),
        (now - hour, False, True),
    ):
        await note_failed(temp_db, outside=outside, password_right=password_right, now=at)
    told = await failed_lately(temp_db, now=now)
    assert told.outside_hours == (
        FailedHour(now - 2 * hour, 1),
        FailedHour(now - 5 * hour, 2),
    ), "newest first, both kinds of refusal in one hour, and no hour only home was refused in"
    assert (told.tries, told.outside, told.password_right) == (5, 3, 2)
    assert told.last_at == now - hour


async def test_the_failed_sign_ins_are_read_by_key_and_sorted_by_it(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await initialize_sessions(connection, on_disk=0)
    plan = await temp_db.fetch_all(
        "EXPLAIN QUERY PLAN " + LATELY,  # nosemgrep: sift-no-string-built-sql
        (0,),
    )
    assert [row["detail"] for row in plan] == ["SEARCH failed_sign_ins USING PRIMARY KEY (hour>?)"]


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


def test_an_admin_away_changes_their_own_preferences_without_the_password_again(
    app: TestClient, admin: Person
) -> None:
    secret, _backup = turn_on(admin, ADMIN)
    away = Person(app)
    away.sign_in("kate", ADMIN, away=True, code=code_for(secret))
    app.app.state.auth._clock = lambda: NOW + 3600  # type: ignore[attr-defined]
    own = {"values": {"appearance.theme_accent": "gold"}}
    assert away.ask("PUT", "/settings", away=True, body=own).status_code == 204
    shown = away.ask("GET", "/settings", away=True).json()["sections"]
    values = {one["key"]: one["value"] for section in shown for one in section["settings"]}
    assert values["appearance.theme_accent"] == "gold"
    guests = {"values": {"guests.can_save_to_device": True}}
    asked = away.ask("PUT", "/settings", away=True, body=guests)
    assert (asked.status_code, asked.headers.get("sift-asks")) == (403, "password")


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


def test_a_guest_asks_for_a_swap_from_outside_and_the_swap_itself_stays_home(
    app: TestClient, admin: Person, guest_id: str
) -> None:
    """The ask is the guest's own and leaves a line for an admin; it is answered by its route,
    not shut at the door. Starting, joining and approving a swap reach the tunnel: home only."""
    guest = Person(app)
    assert guest.sign_in("visitor", GUEST, away=True).status_code == 200

    asked = guest.ask(
        "POST", "/swap/requests", away=True, body={"asset_ids": ["nothing-of-theirs"]}
    )
    assert asked.status_code != 403 and asked.json()["detail"] != HOME_ONLY, asked.text
    taken_back = guest.ask("POST", "/swap/requests/none/withdraw", away=True)
    assert taken_back.status_code != 403, taken_back.text
    assert guest.ask("GET", "/swap/requests/mine", away=True).status_code == 200

    for path in ("/swap/sessions", "/swap/requests/none/approve", "/swap/requests/none/decline"):
        refused = guest.ask("POST", path, away=True, body={})
        assert (refused.status_code, refused.json()["detail"]) == (403, HOME_ONLY), path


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


def test_until_an_admin_allows_it_a_guest_changes_nothing_of_their_sign_in(
    app: TestClient, admin: Person
) -> None:
    """Several people may share one guest, so the careful answer is the one it starts with."""
    admin.ask("POST", "/auth/users", body={"username": "visitor", "password": GUEST})
    guest = Person(app)
    guest.sign_in("visitor", GUEST)
    assert guest.ask("GET", "/auth/me").json()["may_change_sign_in"] is False
    body = {"old_password": GUEST, "new_password": CHOSEN}
    assert guest.ask("POST", "/auth/password", body=body).status_code == 403


def test_nobody_sharing_a_guest_can_shut_out_the_rest(
    app: TestClient, admin: Person, guest_id: str
) -> None:
    admin.ask("PUT", "/settings", body={"values": {"guests.can_change_sign_in": False}})
    one = Person(app)
    one.sign_in("visitor", GUEST, away=True)
    assert one.ask("GET", "/auth/me", away=True).json()["may_change_sign_in"] is False
    for method, path, body in [
        ("POST", "/auth/password", {"old_password": GUEST, "new_password": CHOSEN}),
        ("POST", f"/auth/users/{guest_id}/username", {"username": "mine"}),
        ("POST", "/auth/codes/offer", {"password": GUEST}),
        ("POST", "/auth/codes", {"password": GUEST, "code": "000000"}),
        ("POST", "/auth/codes/off", {"password": GUEST}),
        ("GET", "/auth/sessions", None),
        ("DELETE", "/auth/sessions/x", None),
    ]:
        assert one.ask(method, path, away=True, body=body).status_code == 403, path
    # The PIN is no part of the sign-in: it opens their Hidden, and whoever shares the guest and
    # knows its password sets another, so one of them choosing it shuts nobody out.
    other = Person(app)
    other.sign_in("visitor", GUEST, away=True)
    for person, pin in ((one, "135790"), (other, "246801")):
        chosen = {"pin": pin, "current_password": GUEST}
        assert person.ask("PUT", "/auth/pin", away=True, body=chosen).status_code == 204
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
    begun = visitor.ask("POST", "/auth/invite", away=True, body=body)
    assert begun.status_code == 200
    assert begun.headers["sift-csrf"] == begun.json()["csrf_token"]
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


def test_a_waiting_invite_is_on_the_guests_row_until_it_is_cancelled(
    app: TestClient, admin: Person, guest_id: str
) -> None:
    def ends() -> object:
        rows = admin.ask("GET", "/auth/users").json()
        return next(row["invite_ends_at"] for row in rows if row["id"] == guest_id)

    assert ends() is None
    link = str(admin.ask("POST", f"/auth/users/{guest_id}/invite").json()["token"])
    assert ends() == NOW + 7 * 24 * 3600
    assert admin.ask("DELETE", f"/auth/users/{guest_id}/invite").status_code == 204
    assert ends() is None
    look = Person(app).ask("POST", "/auth/invite/look", body={"token": link})
    assert look.status_code == 404
    own = admin.ask("GET", "/auth/me").json()["id"]
    assert admin.ask("DELETE", f"/auth/users/{own}/invite").status_code == 403
    assert admin.ask("DELETE", "/auth/users/nobody/invite").status_code == 404


def test_a_sign_in_short_of_its_code_ends_no_sign_in_on_its_device(app: TestClient) -> None:
    admin = Person(app, device="d" * 22)
    made = admin.ask("POST", "/auth/setup", body={"username": "kate", "password": ADMIN})
    assert made.status_code == 201, made.text
    secret, _backup = turn_on(admin, ADMIN)
    away = Person(app, device="d" * 22)
    assert away.sign_in("kate", ADMIN, away=True, code=code_for(secret)).status_code == 200
    assert admin.ask("GET", "/auth/me").status_code == 401

    # The password right and the code missing, or wrong: the device's sign-in stands.
    other = Person(app, device="d" * 22)
    assert other.sign_in("kate", ADMIN, away=True).status_code == 401
    assert other.sign_in("kate", ADMIN, away=True, code="000000").status_code == 401
    assert away.ask("GET", "/auth/me", away=True).status_code == 200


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


# --- two together, and a damaged library ---------------------------------------------------------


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
    assert sum(one == "code" for one in racing) == 1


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


def test_a_sign_in_over_a_damaged_library_opens_the_app_at_home(
    app: TestClient, admin: Person
) -> None:
    part_of_app(app.app, DATABASE).damage.found(  # type: ignore[arg-type]
        source="test", detail="torn page"
    )
    person = Person(app)
    signed = person.sign_in("kate", ADMIN)
    assert signed.status_code == 200, signed.text
    # The session is in memory alone, so its user is read by itself.
    me = person.ask("GET", "/auth/me")
    assert (me.status_code, me.json()["username"], me.json()["role"]) == (200, "kate", "admin")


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


# --- a copied cookie -------------------------------------------------------------------------------


def test_giving_the_password_again_ends_every_copy_of_the_cookie(
    app: TestClient, admin: Person
) -> None:
    copy = Person(app, admin.token)
    moved = admin.ask("POST", "/auth/again", body={"password": ADMIN})
    assert moved.status_code == 204
    assert moved.headers["sift-csrf"] == derive_csrf_token(admin.token)
    assert copy.token != admin.token
    assert copy.ask("GET", "/auth/me").status_code == 401
    assert admin.ask("GET", "/auth/me").status_code == 200


def test_a_page_that_missed_the_move_is_signed_out_cleanly_not_refused(
    app: TestClient, admin: Person
) -> None:
    stale = derive_csrf_token(admin.token)
    admin.ask("POST", "/auth/again", body={"password": ADMIN})
    app.cookies.clear()
    headers = {"cookie": f"{SESSION_COOKIE_NAME}={admin.token}", CSRF_HEADER_NAME: stale}
    missed = app.post("/api/auth/lock", headers=headers)
    assert (missed.status_code, missed.headers["www-authenticate"]) == (401, "Session")
    forged = app.post("/api/auth/lock", headers={**headers, CSRF_HEADER_NAME: "made-up"})
    assert forged.status_code == 403


def test_a_wrong_code_keeps_the_session_where_it_was(app: TestClient, admin: Person) -> None:
    before = admin.token
    admin.ask("POST", "/auth/codes/offer", body={"password": ADMIN})
    offered = admin.token
    assert offered != before
    wrong = admin.ask("POST", "/auth/codes", body={"password": ADMIN, "code": "000000"})
    assert wrong.status_code == 422
    assert admin.token == offered
    assert admin.ask("GET", "/auth/me").status_code == 200


def test_signing_in_or_taking_a_link_ends_the_session_the_browser_came_with(
    app: TestClient, admin: Person, guest_id: str
) -> None:
    guest = Person(app)
    guest.sign_in("visitor", GUEST)
    first = guest.token
    guest.sign_in("visitor", GUEST)
    assert guest.token != first
    assert Person(app, first).ask("GET", "/auth/me").status_code == 401

    # A link opened in a browser somebody else is signed in on.
    link = admin.ask("POST", f"/auth/users/{guest_id}/invite").json()["token"]
    before = admin.token
    taken = admin.ask("POST", "/auth/invite", body={"token": link, "password": CHOSEN})
    assert taken.status_code == 200, taken.text
    assert Person(app, before).ask("GET", "/auth/me").status_code == 401


def test_signing_everyone_out_leaves_the_admin_alone_signed_in(
    app: TestClient, admin: Person, guest_id: str
) -> None:
    guest = Person(app)
    guest.sign_in("visitor", GUEST)
    elsewhere = Person(app)
    elsewhere.sign_in("kate", ADMIN)
    link = admin.ask("POST", f"/auth/users/{guest_id}/invite").json()["token"]
    assert guest.ask("POST", "/auth/sign-out-everyone").status_code == 403
    assert admin.ask("POST", "/auth/sign-out-everyone").status_code == 204
    assert guest.ask("GET", "/auth/me").status_code == 401
    assert elsewhere.ask("GET", "/auth/me").status_code == 401
    assert admin.ask("GET", "/auth/me").status_code == 200
    assert Person(app).ask("POST", "/auth/invite/look", body={"token": link}).status_code == 404


def test_the_devices_say_which_began_from_outside(app: TestClient, admin: Person) -> None:
    secret, _backup = turn_on(admin, ADMIN)
    Person(app).sign_in("kate", ADMIN, away=True, code=code_for(secret))
    listed = admin.ask("GET", "/auth/sessions").json()
    assert sorted((one["current"], one["outside"]) for one in listed) == [
        (False, True),
        (True, False),
    ]


def test_an_admin_turning_the_code_off_keeps_every_session_at_home(
    app: TestClient, admin: Person
) -> None:
    secret, _backup = turn_on(admin, ADMIN)
    away = Person(app)
    away.sign_in("kate", ADMIN, away=True, code=code_for(secret))
    assert away.ask("GET", "/auth/me", away=True).status_code == 200
    assert admin.ask("POST", "/auth/codes/off", body={"password": ADMIN}).status_code == 204
    assert away.ask("GET", "/auth/me", away=True).status_code == 401
    assert admin.ask("GET", "/auth/me").status_code == 200


def test_turning_codes_on_twice_is_refused_and_keeps_the_session(
    app: TestClient, admin: Person
) -> None:
    secret, _backup = turn_on(admin, ADMIN)
    before = admin.token
    twice = admin.ask("POST", "/auth/codes", body={"password": ADMIN, "code": code_for(secret)})
    assert twice.status_code == 409
    assert admin.token == before


def test_a_session_ended_while_the_password_was_given_is_not_moved(
    app: TestClient, admin: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    service: AuthService = app.app.state.auth  # type: ignore[attr-defined]

    async def ended(_token: str) -> Any:
        raise InvalidCredentials("the session has ended")

    monkeypatch.setattr(service, "move", ended)
    assert admin.ask("POST", "/auth/again", body={"password": ADMIN}).status_code == 401


def test_the_log_says_a_sign_in_came_from_outside_with_a_code_and_the_password_given_again(
    app: TestClient, admin: Person, caplog: pytest.LogCaptureFixture
) -> None:
    secret, backup = turn_on(admin, ADMIN)
    with caplog.at_level(logging.DEBUG, logger="sift"):
        Person(app).sign_in("kate", ADMIN, away=True, code=code_for(secret))
        Person(app).sign_in("kate", ADMIN, away=True, code=backup[0])
        admin.ask("POST", "/auth/again", body={"password": ADMIN})
    written = [r.getMessage() for r in caplog.records if r.name.startswith("sift")]
    signed_in = [line for line in written if "'auth.login'" in line]
    assert len(signed_in) == 2
    assert all("'outside': True" in line for line in signed_in)
    assert "'code': 'code'" in signed_in[0] and "'code': 'backup code'" in signed_in[1]
    assert any("password_again.ok" in line for line in written)


# --- when the password was given again ------------------------------------------------------------


def test_the_session_says_when_its_password_was_given_again(app: TestClient, admin: Person) -> None:
    """The desktop app's question before turning SMB signing off: by the server's clock, so a
    proof is told apart from an older one, and never kept by anything between."""
    auth = app.app.state.auth  # type: ignore[attr-defined]
    auth._clock = lambda: NOW + 500
    assert admin.ask("POST", "/auth/again", body={"password": ADMIN}).status_code == 204
    auth._clock = lambda: NOW + 530
    answer = admin.ask("GET", "/auth/again")
    assert answer.status_code == 200
    assert answer.json() == {"admin": True, "proved_at": NOW + 500, "seconds_ago": 30}
    assert answer.headers["cache-control"] == "no-store"

    assert Person(app).ask("GET", "/auth/again").status_code == 401


def test_a_session_signed_out_while_its_question_was_under_way_is_not_signed_in(
    app: TestClient, admin: Person
) -> None:
    service = app.app.state.auth  # type: ignore[attr-defined]
    resolve = service.resolve_session_state
    asked: list[str] = []

    async def signed_out_after_the_first_look(token: str) -> Any:
        found = await resolve(token)
        if not asked:
            asked.append(token)
            await service.logout(token)
        return found

    service.resolve_session_state = signed_out_after_the_first_look
    answer = admin.ask("GET", "/auth/again")
    assert answer.status_code == 401
    assert asked == [admin.token]


def test_a_guest_away_is_never_asked_for_the_password_again(
    app: TestClient, admin: Person, guest_id: str
) -> None:
    """Giving the password again guards what an admin's taken session could do; a guest's
    session, however long since its password, is judged by the route as it always is."""
    guest = Person(app)
    assert guest.sign_in("visitor", GUEST, away=True).status_code == 200
    app.app.state.auth._clock = lambda: NOW + 3600  # type: ignore[attr-defined]
    answer = guest.ask("POST", "/assets/delete", away=True, body={"asset_ids": ["x"]})
    assert "sift-asks" not in answer.headers
    assert answer.status_code != 403 or answer.json()["detail"] != "Enter your password to do this."


# --- a sign-in that stops where the code is asked ------------------------------------------------


async def _with_a_code(service: AuthService) -> tuple[str, bytes]:
    admin = await service.create_first_admin("kate", ADMIN)
    offered = await service.codes.offer(admin.user_id, "kate", ADMIN)
    secret = base64.b32decode(offered.typed)
    assert await service.codes.confirm(admin.user_id, ADMIN, code_for(secret, -1), session="x")
    return admin.user_id, secret


async def test_a_right_password_that_never_gives_the_code_is_counted_after_ten_minutes(
    make_service: Callable[..., AuthService],
) -> None:
    """The attack: somebody holding the password tries it from outside and stops at the code."""
    now = [float(NOW)]
    service = make_service(clock=lambda: now[0])
    await _with_a_code(service)

    for _ in range(2):
        with pytest.raises(CodeNeeded):
            await service.login("kate", ADMIN, outside=True)
        now[0] += 60
    # Not yet: an honest sign-in is at this same place until its code is typed.
    assert (await service.failed_lately()).tries == 0

    now[0] = NOW + 60 + STOPPED_SECONDS + 1
    counted = await service.failed_lately()
    assert (counted.tries, counted.outside, counted.password_right) == (2, 2, 2)
    assert counted.last_at == NOW + 60
    # Once, however often it is read.
    assert (await service.failed_lately()).tries == 2


async def test_stops_at_the_code_are_not_counted_once_the_library_is_damaged(
    make_service: Callable[..., AuthService], auth_db: Database
) -> None:
    """Two users stopped: with nothing to be written, both are let go and sign-in goes on."""
    now = [float(NOW)]
    service = make_service(clock=lambda: now[0])
    admin_id, _secret = await _with_a_code(service)
    await service.create_guest(Viewer(id=admin_id, role=Role.ADMIN), "visitor", GUEST)
    guest = await service.login("visitor", GUEST)
    offered = await service.codes.offer(guest.user_id, "visitor", GUEST)
    code = code_for(base64.b32decode(offered.typed), -1)
    assert await service.codes.confirm(guest.user_id, GUEST, code, session="x")
    for name, password in (("kate", ADMIN), ("visitor", GUEST)):
        with pytest.raises(CodeNeeded):
            await service.login(name, password, outside=True)

    auth_db.damage.found(source="test", detail="torn page")
    now[0] += STOPPED_SECONDS + 1

    assert (await service.login("kate", ADMIN)).user_id == admin_id
    assert (await service.failed_lately()).tries == 0


async def test_an_honest_sign_in_that_goes_on_to_give_its_code_is_never_counted(
    make_service: Callable[..., AuthService],
) -> None:
    now = [float(NOW)]
    service = make_service(clock=lambda: now[0])
    _user, secret = await _with_a_code(service)

    with pytest.raises(CodeNeeded):
        await service.login("kate", ADMIN, outside=True)
    now[0] += 30
    code = codes.code_at(secret, int(now[0]) // codes.STEP_SECONDS)
    await service.login("kate", ADMIN, outside=True, code=code)

    now[0] += STOPPED_SECONDS + 1
    assert (await service.failed_lately()).tries == 0


async def test_a_sign_in_at_home_does_not_clear_a_stop_from_outside(
    make_service: Callable[..., AuthService],
) -> None:
    """The person whose password it is signs in at home while somebody else is stopped outside."""
    now = [float(NOW)]
    service = make_service(clock=lambda: now[0])
    await _with_a_code(service)

    with pytest.raises(CodeNeeded):
        await service.login("kate", ADMIN, outside=True)
    await service.login("kate", ADMIN)

    now[0] += STOPPED_SECONDS + 1
    # Read by the next sign-in too, with nobody looking at the figure.
    await service.login("kate", ADMIN)
    assert (await failed_lately(service._db, now=int(now[0]))).tries == 1
