# SPDX-License-Identifier: AGPL-3.0-or-later
"""An admin's sign-in from outside is a line in History, with the device; no other sign-in is."""

from __future__ import annotations

import json
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Role, Viewer
from sift.kernel.access import sentences as say
from sift.kernel.client import Client
from sift.kernel.db import Database
from sift.kernel.wiring import DATABASE, part_of_app
from sift.slices.auth.crypto import hash_token
from sift.slices.auth.outside_sign_ins import VERB
from sift.slices.auth.service import AuthService
from sift.slices.auth.tests.conftest import PASSWORD, PASSWORD_TWO
from sift.slices.auth.tests.test_from_outside import (
    ADMIN,
    Person,
    admin,  # noqa: F401
    app,  # noqa: F401
    code_for,
    turn_on,
)

pytestmark = [pytest.mark.integration]

PHONE = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36"

_LINES = "SELECT user_id, payload FROM workbench_decisions WHERE verb = ? ORDER BY decided_at, id"


async def _lines(db: Database) -> list[tuple[str, dict[str, object]]]:
    return [
        (str(row["user_id"]), json.loads(row["payload"]))
        for row in await db.fetch_all(_LINES, (VERB,))
    ]


async def _begun_outside(db: Database, token: str) -> None:
    await db.execute("UPDATE sessions SET outside = 1 WHERE token_hash = ?", (hash_token(token),))


async def test_an_admin_session_begun_outside_is_a_line_with_its_device(
    service: AuthService, auth_db: Database
) -> None:
    made = await service.create_first_admin("kate", PASSWORD)
    signed_in = await service.login("kate", PASSWORD)
    await _begun_outside(auth_db, signed_in.session_token)

    await service.signed_in_here(signed_in.session_token, Client("computer", None), PHONE)

    assert await _lines(auth_db) == [(made.user_id, {"from": "Chrome on Android", "here": False})]


async def test_a_sign_in_at_home_and_a_guest_from_outside_are_no_line(
    service: AuthService, auth_db: Database
) -> None:
    made = await service.create_first_admin("kate", PASSWORD)
    home = await service.login("kate", PASSWORD)
    await service.signed_in_here(home.session_token, Client("computer", None), PHONE)

    await service.create_guest(Viewer(id=made.user_id, role=Role.ADMIN), "visitor", PASSWORD_TWO)
    guest = await service.login("visitor", PASSWORD_TWO)
    await _begun_outside(auth_db, guest.session_token)
    await service.signed_in_here(guest.session_token, Client("computer", None), PHONE)

    assert await _lines(auth_db) == []


def test_the_line_reads_as_a_sentence_and_is_never_folded_with_another() -> None:
    line = say.machine_line(
        VERB,
        say.YOU,
        say.said(say.thing("computer", "DESK-ONE", "DESK-ONE")),
        {"from": "Chrome on Android", "here": False},
    )
    assert say.text_of(line) == (
        "You signed in to Sift on DESK-ONE from outside your network, from Chrome on Android"
    )


def test_signing_in_from_outside_over_http_writes_the_line(
    app: TestClient,  # noqa: F811
    admin: Person,  # noqa: F811
) -> None:
    secret, _backup = turn_on(admin, ADMIN)
    away = Person(app)
    assert away.sign_in("kate", ADMIN, away=True, code=code_for(secret)).status_code == 200
    again = Person(app)
    assert again.sign_in("kate", ADMIN, away=True, code=code_for(secret, 1)).status_code == 200
    assert Person(app).sign_in("kate", ADMIN).status_code == 200

    path = part_of_app(app.app, DATABASE).path  # type: ignore[arg-type]
    with closing(sqlite3.connect(path)) as reading:
        reading.row_factory = sqlite3.Row
        found = reading.execute(
            "SELECT fold_key, id FROM workbench_decisions WHERE verb = ?", (VERB,)
        ).fetchall()
    # One line each, and each its own in the feed's fold: two within a minute stay two.
    assert len(found) == 2
    assert {str(row["fold_key"]) for row in found} == {str(row["id"]) for row in found}
