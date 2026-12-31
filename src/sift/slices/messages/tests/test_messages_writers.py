# SPDX-License-Identifier: AGPL-3.0-or-later
"""The writes that leave a message, each through the real act: an invite used, a sign-in from
outside, and the list kept small."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import sift.main  # noqa: F401 (every component registers its tables on import)
import sift.slices.messages as feature
import sift.slices.messages.jobs as feature_jobs
from sift.kernel import messages
from sift.kernel.access import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.kernel.messages import Kind, Reader, Thing
from sift.slices.auth import AuthService, Hasher, MasterKeyStore
from sift.slices.auth.crypto import resolve_argon2_params
from sift.slices.auth.tests.test_from_outside import NOW, Person, code_for, turn_on
from sift.testing.authz import booted
from sift.testing.fixtures import create_user
from sift.testing.outside import open_to_outside

pytestmark = [pytest.mark.integration]

ADMIN = "Corr3ct-Horse!staple9"
GUEST = "An0ther-Secur3!keyword"


def _reader(user_id: str, *, admin: bool) -> Reader:
    return Reader(user_id=user_id, is_admin=admin, hidden_open=False)


async def test_an_invite_used_tells_every_admin_who_can_sign_in(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    service = AuthService(
        temp_db,
        hasher=Hasher(resolve_argon2_params(None)),
        master_keys=MasterKeyStore(),
        queue=None,
        session_ttl_seconds=3600,
    )
    admin = await service.create_first_admin("kate", ADMIN)
    away = await create_user(temp_db, Role.ADMIN, disabled=True)
    guest = await service.create_guest(Viewer(admin.user_id, Role.ADMIN), "visitor", GUEST)
    link = (await service.invite(guest.id)).token

    await service.accept_invite(link, "Ch0sen-by-the-guest!7")

    told = await messages.shown(temp_db, _reader(admin.user_id, admin=True), limit=5)
    assert [(one.kind, one.about) for one in told.messages] == [
        (Kind.INVITE_USED, Thing("login", guest.id))
    ]
    assert (await messages.shown(temp_db, _reader(away.id, admin=True), limit=5)).total == 0
    assert (await messages.shown(temp_db, _reader(guest.id, admin=False), limit=5)).total == 0


async def test_a_guest_is_never_shown_a_message_about_a_user(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    guest = await create_user(temp_db, Role.GUEST)
    await messages.tell(temp_db, guest.id, Kind.INVITE_USED, Thing("login", guest.id))
    assert (await messages.shown(temp_db, _reader(guest.id, admin=False), limit=5)).total == 0


@pytest.fixture
def app(tmp_path: Path) -> Iterator[TestClient]:
    with booted(tmp_path) as client:
        open_to_outside(client.app)
        client.app.state.auth._clock = lambda: NOW  # type: ignore[attr-defined]
        yield client


def test_signing_in_from_outside_tells_that_admin(app: TestClient) -> None:
    """With the code an admin needs away, as the sign-in tests set it up."""
    admin = Person(app)
    assert admin.ask("POST", "/auth/setup", body={"username": "kate", "password": ADMIN}).is_success
    secret, _backup = turn_on(admin, ADMIN)
    away = Person(app)
    app.headers["user-agent"] = "Mozilla/5.0 (Linux; Android 14) Chrome/131.0"
    assert away.sign_in("kate", ADMIN, away=True, code=code_for(secret)).status_code == 200

    told = away.ask("GET", "/messages", away=True).json()
    assert [one["what"] for one in told["messages"]] == [
        "You signed in from outside your network, from Chrome on Android."
        " If that wasn't you, change your password."
    ]
    assert admin.ask("GET", "/messages/unread").json() == {"unread": 1}


# --- keeping the list small ----------------------------------------------------------------------


async def test_writing_the_same_again_and_reading_twice_change_nothing(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    admin = await create_user(temp_db, Role.ADMIN)
    reader = _reader(admin.id, admin=True)
    await messages.tell(temp_db, admin.id, Kind.OUTSIDE_SIGN_IN)
    one = (await messages.shown(temp_db, reader, limit=1)).messages[0]
    assert await messages.mark_read(temp_db, reader, one.id) == one
    # Read again: found, and nothing written or told.
    assert await messages.mark_read(temp_db, reader, one.id) is not None
    assert await messages.mark_all_read(temp_db, reader) == 0
    assert await messages.prune(temp_db) == 0


async def test_the_prune_runs_as_a_job(
    temp_db: Database, job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.initialize_schema()
    admin = await create_user(temp_db, Role.ADMIN)
    await temp_db.execute(
        "INSERT INTO messages (id, user_id, kind, at, read_at) VALUES ('old', ?, 'shared', 0, 0)",
        (admin.id,),
    )
    claimed: dict[str, Any] = {}
    monkeypatch.setattr(
        feature_jobs, "register_handler", lambda job, run, **_: claimed.setdefault(job, run)
    )
    feature.register_handlers(database=temp_db, queue=job_queue)
    notes: list[str] = []

    class Context:
        async def set_note(self, note: str) -> None:
            notes.append(note)

    await claimed[feature.MESSAGES_PRUNE](Context())
    assert notes == ["Deleted 1 message"]


async def test_a_table_already_there_is_left_as_it_is(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await messages._initialize(connection, messages.VERSION)
    assert await temp_db.fetch_all("SELECT id FROM messages") == []


@pytest.mark.parametrize(("kind", "things"), [("asset", []), ("nothing", ["a"])])
async def test_a_share_of_nothing_or_of_no_known_kind_writes_no_message(
    kind: str, things: list[str]
) -> None:
    nowhere: Any = None
    with pytest.raises(ValueError, match="shared together"):
        await messages.post_shared(nowhere, "u1", kind, things)
