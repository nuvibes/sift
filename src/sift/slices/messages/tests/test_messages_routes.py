# SPDX-License-Identifier: AGPL-3.0-or-later
"""The message routes against the app as it ships: each answers for the asker's own list alone.

An id that is somebody else's, or about a thing taken back, answers exactly as one that never was:
the same status, the same body, and the same work done, so no answer tells one from the other.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel import messages
from sift.kernel.audience import Audience
from sift.kernel.changes import About
from sift.kernel.config import get_settings
from sift.kernel.db import Database
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.ids import new_id
from sift.kernel.messages import Kind, Thing
from sift.main import create_app
from sift.slices.messages import ACTIONS, ANSWERS, Action
from sift.slices.messages.tests.test_messages_kinds import OUTSIDE
from sift.testing.auth import establish_session
from sift.testing.steps import Counted

pytestmark = [pytest.mark.integration]

PASSWORD = "A-Messages-Test-Passw0rd!"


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


def _path(client: TestClient) -> Path:
    return client.app.state.database.path  # type: ignore[attr-defined,no-any-return]


def sign_in(client: TestClient, role: str, username: str) -> str:
    user_id, token, csrf = establish_session(
        _path(client), role=role, username=username, password=PASSWORD
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


def post(client: TestClient, to: str, kind: Kind, about: Thing | None = None) -> None:
    """A message written on a connection of this file's own, as the app's loop holds its own."""

    async def run() -> None:
        database = Database(_path(client), readers=1)
        await database.connect()
        try:
            await messages.tell(database, to, kind, about)
        finally:
            await database.close()

    asyncio.run(run())


def page(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/messages")
    assert response.status_code == 200
    return dict(response.json())


def test_a_user_reads_marks_and_removes_their_own(client: TestClient) -> None:
    admin = sign_in(client, "admin", "mira")
    post(client, admin, Kind.OUTSIDE_SIGN_IN)
    post(client, admin, Kind.INVITE_USED, Thing("login", admin))

    first = page(client)
    assert [m["what"] for m in first["messages"]] == [
        "mira used an invite link and signed in",
        OUTSIDE,
    ]
    assert (first["total"], first["unread"]) == (2, 2)
    assert client.get("/api/messages/unread").json() == {"unread": 2}

    newest = first["messages"][0]["id"]
    assert client.post(f"/api/messages/{newest}/read").status_code == 204
    assert client.get("/api/messages/unread").json() == {"unread": 1}
    assert client.post("/api/messages/read").status_code == 204
    assert client.get("/api/messages/unread").json() == {"unread": 0}
    assert client.delete(f"/api/messages/{newest}").status_code == 204
    assert page(client)["total"] == 1


def test_a_page_is_a_few_at_a_time_newest_first(client: TestClient) -> None:
    admin = sign_in(client, "admin", "mira")
    guests = [sign_in(client, "guest", name) for name in ("oren", "ines", "tavi", "lume")]
    sign_in(client, "admin", "mira")
    for guest in guests:
        post(client, admin, Kind.INVITE_USED, Thing("login", guest))
    post(client, admin, Kind.OUTSIDE_SIGN_IN)
    newest = page(client)["messages"][0]
    assert newest["what"] == OUTSIDE
    second = client.get("/api/messages", params={"offset": 5, "limit": 5}).json()
    assert (len(second["messages"]), second["total"], second["offset"]) == (0, 5, 5)
    first = client.get("/api/messages", params={"offset": 3, "limit": 5}).json()
    assert (len(first["messages"]), first["total"]) == (2, 5)


def test_things_that_came_together_are_one_message_that_lists_each(client: TestClient) -> None:
    """About guests, which an admin is shown with no file of theirs in the library."""
    guests = [sign_in(client, "guest", name) for name in ("oren", "ines")]
    admin = sign_in(client, "admin", "mira")
    for guest in guests:
        post(client, admin, Kind.SHARED, Thing("login", guest))
    post(client, admin, Kind.OUTSIDE_SIGN_IN)

    found = page(client)
    assert (found["total"], found["unread"]) == (2, 2)
    alone, together = found["messages"]
    assert alone["things"] == []
    assert together["what"] == "You were given access to 2 guests"
    assert [(one["text"], one["id"]) for one in together["things"]] == [
        ("ines", guests[1]),
        ("oren", guests[0]),
    ]
    assert client.delete(f"/api/messages/{together['id']}").status_code == 204
    assert page(client)["total"] == 1


def _answers(client: TestClient, message_id: str) -> list[tuple[int, str]]:
    """Every route that names one message, as status and body."""
    return [
        (r.status_code, r.text)
        for r in (
            client.post(f"/api/messages/{message_id}/read"),
            client.delete(f"/api/messages/{message_id}"),
            client.post(f"/api/messages/{message_id}/answers/approve"),
        )
    ]


def test_another_users_id_answers_as_a_missing_one(client: TestClient) -> None:
    guest = sign_in(client, "guest", "oren")
    post(client, guest, Kind.OUTSIDE_SIGN_IN)
    theirs = page(client)["messages"][0]["id"]

    sign_in(client, "admin", "mira")
    forged = _answers(client, theirs)
    missing = _answers(client, new_id())
    assert forged == missing
    assert {status for status, _ in forged} == {404}
    assert page(client)["total"] == 0

    sign_in(client, "guest", "oren")
    assert page(client)["unread"] == 1


def test_a_message_about_a_thing_taken_away_answers_as_a_missing_one(client: TestClient) -> None:
    """Written straight into the list, about a tag nobody shared: the read leaves it out."""
    guest = sign_in(client, "guest", "oren")
    post(client, guest, Kind.SHARED, Thing("tag", new_id()))

    assert page(client) == {"messages": [], "total": 0, "unread": 0, "offset": 0}
    assert client.get("/api/messages/unread").json() == {"unread": 0}
    hidden = asyncio.run(_ids(_path(client)))
    assert _answers(client, hidden[0]) == _answers(client, new_id())


async def _ids(path: Path) -> list[str]:
    database = Database(path, readers=1)
    await database.connect()
    try:
        return [str(row["id"]) for row in await database.fetch_all("SELECT id FROM messages")]
    finally:
        await database.close()


def test_a_signed_out_asker_is_refused(client: TestClient) -> None:
    assert client.get("/api/messages").status_code == 401
    assert client.get("/api/messages/unread").status_code == 401


def test_the_steps_for_a_forged_id_are_the_steps_for_a_missing_one(client: TestClient) -> None:
    guest = sign_in(client, "guest", "oren")
    post(client, guest, Kind.OUTSIDE_SIGN_IN)
    theirs = page(client)["messages"][0]["id"]
    admin = sign_in(client, "admin", "mira")
    reader = messages.Reader(user_id=admin, is_admin=True, hidden_open=False)

    async def steps(message_id: str) -> int:
        counted = Counted(_path(client))
        try:
            await counted.fetch_all(
                messages._SHOWN,
                {
                    "viewer": reader.user_id,
                    "only": message_id,
                    "open": 0,
                    "is_admin": 1,
                    "within": messages.TOGETHER_SECONDS,
                    "limit": 1,
                    "offset": 0,
                },
            )
        finally:
            counted.connection.close()
        return counted.steps

    assert asyncio.run(steps(theirs)) == asyncio.run(steps(new_id()))


# --- the live bus tells the one User whose list moved --------------------------------------------


def test_a_message_rings_only_its_users_pages(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    rung: list[tuple[Audience, About]] = []
    monkeypatch.setattr(messages, "announce", lambda who, about: rung.append((who, about)))
    guest = sign_in(client, "guest", "oren")
    post(client, guest, Kind.OUTSIDE_SIGN_IN)
    message_id = page(client)["messages"][0]["id"]
    client.post(f"/api/messages/{message_id}/read")
    client.delete(f"/api/messages/{message_id}")

    assert rung == [(Audience.of_user(guest), About.MESSAGES)] * 3


# --- the place a request lands: a kind's answers on its row ---------------------------------------


def test_a_kind_with_answers_offers_them_and_an_answer_reads_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stand-in for a request: its kind offers Approve, and pressing it runs what was bound."""
    answered: list[str] = []

    async def approve(viewer: Any, message: messages.Stored) -> None:
        answered.append(message.id)

    monkeypatch.setitem(ACTIONS, Kind.OUTSIDE_SIGN_IN, (Action("approve", "Approve"),))
    monkeypatch.setitem(ANSWERS, (Kind.OUTSIDE_SIGN_IN, "approve"), approve)
    admin = sign_in(client, "admin", "mira")
    post(client, admin, Kind.OUTSIDE_SIGN_IN)

    shown = page(client)["messages"][0]
    assert shown["actions"] == [{"id": "approve", "label": "Approve"}]
    assert client.post(f"/api/messages/{shown['id']}/answers/decline").status_code == 404
    assert client.post(f"/api/messages/{shown['id']}/answers/approve").status_code == 204
    assert answered == [shown["id"]]
    assert page(client)["unread"] == 0
