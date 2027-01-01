# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an admin wrote in a Details field (a tag's description included) reaches no guest.

A marked word is written into every such column, then every route a guest may GET is called as a
guest and the word is looked for in each answer; a guest's search for it finds nothing. The text
goes through one door (`kernel.wire.AdminNote` and `ReaderRecord`), and the last three cases fail
when a column, a record field or a wire field of that sort appears without going through it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any, get_args

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import BaseModel, PlainSerializer

from sift.kernel.db import Database
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.records import Kind, every_field
from sift.kernel.wire import AdminNote, ReaderRecord
from sift.testing.auth import establish_session
from sift.testing.authz import booted
from sift.testing.library import share_folder, write_rows
from sift.testing.routes import leaf_routes
from tests.gates.authz.seeds import (
    A_FOLDER,
    A_PERSON,
    A_PHOTO_SET,
    A_TAG,
    AN_ASSET,
    WEBSOCKET,
    Policy,
)
from tests.gates.test_authz_matrix import MATRIX, fill, seed_the_library

pytestmark = [pytest.mark.gate, pytest.mark.integration]

#: Found in no seeded name, path or word, so a hit is the notes and nothing else.
MARK = "Qzvxnotemark"

#: Every column holding what an admin wrote about a thing: (table, column).
NOTES_COLUMNS = frozenset(
    {
        ("people", "notes"),
        ("sites", "notes"),
        ("photo_sets", "notes"),
        ("songs", "notes"),
        ("tags", "description"),
        ("assets", "details"),
    }
)

#: Written out, one per column, so no statement is built from a name.
_MARKING = (
    "UPDATE people SET notes = ?",
    "UPDATE sites SET notes = ?",
    "UPDATE photo_sets SET notes = ?",
    "UPDATE songs SET notes = ?",
    "UPDATE tags SET description = ?",
    "UPDATE assets SET details = ?",
)

#: Every column of every table called one of the three names, read off the schema itself.
_NAMED_SO = """
SELECT m.name AS table_name, c.name AS column_name
  FROM sqlite_master m JOIN pragma_table_info(m.name) c
 WHERE m.type = 'table' AND m.name NOT LIKE '%fts%'
   AND c.name IN ('notes', 'details', 'description')
"""


def _seeded_with_notes(db_path: Path, tmp_path: Path) -> None:
    seed_the_library(db_path, tmp_path)
    write_rows(db_path, [(one, (f"Said {MARK} here",)) for one in _MARKING])


@pytest.fixture
def noted(tmp_path: Path) -> Iterator[TestClient]:
    with booted(tmp_path, _seeded_with_notes) as client:
        yield client


def _sign_in(client: TestClient, role: str) -> None:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    user_id, token, csrf = establish_session(
        db_path, role=role, username=f"notes-{role}", password="Notes-Gate-Passw0rd!"
    )
    share_folder(db_path, A_FOLDER, user_id, grant_id=f"01HX{user_id[4:]}")
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf


def test_no_route_a_guest_may_read_carries_an_admins_notes(noted: TestClient) -> None:
    _sign_in(noted, "guest")
    answered = 0
    leaked: list[str] = []
    for (method, path), case in sorted(MATRIX.items()):
        if method != "GET" or method == WEBSOCKET or case.policy is Policy.ADMIN:
            continue
        address = fill(path, case.params, case.query)
        response = noted.get(address)
        if response.status_code == 200:
            answered += 1
        if MARK.encode() in response.content:
            leaked.append(address)
    assert not leaked, f"a guest is sent an admin's notes by {leaked}"
    # Not a walk past refusals: most of what a guest may read answered.
    assert answered > 100


def test_a_guests_search_never_matches_on_notes(noted: TestClient) -> None:
    _sign_in(noted, "guest")
    files = noted.get("/api/assets", params={"q": MARK}).json()
    assert files["items"] == []
    suggested = noted.get("/api/search/suggest", params={"q": MARK})
    assert suggested.status_code == 200
    assert suggested.json()["matches"] == []


def test_a_guest_is_not_told_of_the_fields_only_an_admin_reads(noted: TestClient) -> None:
    """So no page draws an empty Details row for a guest, nor an Add for it."""
    _sign_in(noted, "guest")
    subjects = noted.get("/api/records/fields").json()["subjects"]
    keys = {(subject, one["key"]) for subject, listed in subjects.items() for one in listed}
    assert not keys & {("person", "details"), ("tag", "description"), ("asset", "details")}
    _sign_in(noted, "admin")
    subjects = noted.get("/api/records/fields").json()["subjects"]
    assert "details" in {one["key"] for one in subjects["person"]}


def test_an_admin_is_still_sent_them(noted: TestClient) -> None:
    """The control: the marked word is there to be found, and the door opens for an admin."""
    _sign_in(noted, "admin")
    for address in (
        f"/api/people/{A_PERSON}/notes",
        f"/api/photo-sets/{A_PHOTO_SET}",
        f"/api/tags/{A_TAG}",
        f"/api/assets/{AN_ASSET}",
    ):
        assert MARK in noted.get(address).text, address


def test_every_notes_column_is_one_the_door_covers(noted: TestClient) -> None:
    """A new column called notes, details or description is either covered or said not to be."""
    db_path = noted.app.state.database.path  # type: ignore[attr-defined]

    async def named_so() -> set[tuple[str, str]]:
        database = Database(db_path, readers=1)
        await database.connect()
        try:
            rows = await database.fetch_all(_NAMED_SO)
            return {(str(row["table_name"]), str(row["column_name"])) for row in rows}
        finally:
            await database.close()

    assert asyncio.run(named_so()) == NOTES_COLUMNS
    assert len(_MARKING) == len(NOTES_COLUMNS)


def test_every_paragraph_written_about_a_thing_is_for_admins_only() -> None:
    written = [
        f"{one.subject.value}.{one.key}"
        for one in every_field()
        if one.kind is Kind.PARAGRAPH and one.key in {"details", "description"}
    ]
    assert len(written) == len(NOTES_COLUMNS)
    open_to_all = [
        f"{one.subject.value}.{one.key}"
        for one in every_field()
        if one.kind is Kind.PARAGRAPH and one.key in {"details", "description"}
        if not one.admins_only
    ]
    assert not open_to_all


def _models(annotation: Any) -> Iterator[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield annotation
    for inner in get_args(annotation):
        yield from _models(inner)


def _through_the_door(model: type[BaseModel], name: str) -> bool:
    info = model.model_fields[name]
    door = {id(one) for one in (*get_args(AdminNote)[1:], *get_args(ReaderRecord)[1:])}
    return any(id(one) in door for one in info.metadata if isinstance(one, PlainSerializer))


def test_every_answer_carrying_notes_sends_them_through_the_door(noted: TestClient) -> None:
    """Every response model, nested ones too, with a text called notes or details, or a record."""
    assert isinstance(noted.app, FastAPI)
    seen: set[type[BaseModel]] = set()
    waiting = [
        model
        for _path, route in leaf_routes(noted.app.routes)
        if isinstance(route, APIRoute)
        for model in _models(route.response_model)
    ]
    # Not a walk of nothing: every answer model of the app, nested ones too.
    assert len(waiting) > 300
    open_doors: list[str] = []
    while waiting:
        model = waiting.pop()
        if model in seen:
            continue
        seen.add(model)
        for name, info in model.model_fields.items():
            waiting.extend(_models(info.annotation))
            text = name in {"notes", "details"} and info.annotation in (str, str | None)
            record = name == "record" and str(info.annotation).startswith("dict[str")
            if (text or record) and not _through_the_door(model, name):
                open_doors.append(f"{model.__name__}.{name}")
    assert not open_doors, f"these send an admin's words to anybody: {sorted(open_doors)}"
