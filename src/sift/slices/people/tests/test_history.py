# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.access.history_line import Actor, Detail, Event, Link
from sift.kernel.db import StatementRun, statement_budget
from sift.kernel.ids import new_id
from sift.slices.people import router_person_page
from sift.slices.people.tests.conftest import (
    NEVER_EXISTED,
    Library,
    assign,
    db_path,
    make_person,
    read,
    share,
    sign_in,
    write,
)

pytestmark = [pytest.mark.integration]


def born(client: TestClient, person: str) -> int:
    rows = read(db_path(client), "SELECT created_at FROM people WHERE id = ?", (person,))
    when = rows[0]["created_at"]
    assert isinstance(when, int)
    return when


def test_somebody_says_they_were_added_even_when_nothing_else_has_happened(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    person = make_person(client, "Neve Alder")

    answer = client.get(f"/api/people/{person}/history")

    assert answer.status_code == 200
    events = answer.json()["items"]
    assert [event["kind"] for event in events] == ["added"]
    assert events[0]["what"] == "You added Neve Alder to the library"
    assert events[0]["actor"] == "you"
    assert events[0]["undo"] is None
    assert events[0]["reversed"] is False


def test_files_named_under_them_arrive_counted_and_dated(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    person = make_person(client, "Harlow Quin")
    named_at = born(client, person) + 60
    write(
        db_path(client),
        [
            (
                "INSERT INTO asset_people (asset_id, person_id, source, decided_at)"
                " VALUES (?, ?, 'folder', ?)",
                (library.shared, person, named_at),
            ),
        ],
    )

    events = client.get(f"/api/people/{person}/history").json()["items"]

    assert [event["kind"] for event in events] == ["added", "named"]
    assert events[1]["what"] == "Sift named Harlow Quin on shared.mp4 from a folder name"
    assert events[1]["at"] == named_at
    assert events[1]["actor"] == "sift"
    assert events[1]["actor_name"] == "Sift"


def test_somebody_this_user_may_not_be_shown_is_a_404_and_not_an_empty_list(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    hidden = make_person(client, "Marlow Vane", vault=True)

    client.cookies.clear()
    sign_in(client, "guest")

    refused = client.get(f"/api/people/{hidden}/history")
    missing = client.get(f"/api/people/{NEVER_EXISTED}/history")

    assert refused.status_code == 404
    assert missing.status_code == 404
    assert refused.json() == missing.json()


def test_a_guest_may_read_a_history_of_somebody_they_can_see(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    person = make_person(client, "Rowan Pike")
    assign(client, [library.shared], [person])

    guest = sign_in(client, "guest", who="two")
    share(client, library.shared, guest)

    answer = client.get(f"/api/people/{person}/history")

    assert answer.status_code == 200
    assert sorted(event["kind"] for event in answer.json()["items"]) == ["added", "named"]


def test_signing_out_is_refused_rather_than_answered(client: TestClient) -> None:
    person_id = new_id()

    assert client.get(f"/api/people/{person_id}/history").status_code == 401


@pytest.mark.parametrize("limit", [0, -1, 501])
def test_a_limit_outside_the_bound_is_refused_rather_than_clamped(
    client: TestClient, limit: int
) -> None:
    sign_in(client, "admin")
    person = make_person(client, "Neve Alder")

    assert client.get(f"/api/people/{person}/history?limit={limit}").status_code == 422


def test_the_limit_keeps_the_newest(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    person = make_person(client, "Neve Alder")
    write(
        db_path(client),
        [
            (
                "INSERT INTO asset_people (asset_id, person_id, source, decided_at)"
                " VALUES (?, ?, NULL, ?)",
                (library.shared, person, born(client, person) + 86400),
            ),
        ],
    )

    page = client.get(f"/api/people/{person}/history?limit=1").json()

    assert [event["kind"] for event in page["items"]] == ["named"]
    assert page["total"] == 2


def test_a_decision_of_a_kind_that_can_never_be_undone_offers_no_button(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    person = make_person(client, "Neve Alder")
    at = born(client, person) + 60
    final, ordinary = new_id(), new_id()
    write(
        db_path(client),
        [
            statement
            for decision, queue in ((final, "copies"), (ordinary, "duplicates"))
            for statement in (
                (
                    "INSERT INTO workbench_decisions"
                    " (id, queue, user_id, title, detail, payload, decided_at, reversed_at)"
                    " VALUES (?, ?, NULL, 'Kept one of a group', 'It did something.', '{}', ?,"
                    " NULL)",
                    (decision, queue, at),
                ),
                (
                    "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
                    " VALUES (?, 'person', ?)",
                    (decision, person),
                ),
            )
        ],
    )

    offered = {
        one["undo"]["id"] if one["undo"] else None
        for one in client.get(f"/api/people/{person}/history").json()["items"]
        if one["kind"] == "decided"
    }

    assert offered == {None, ordinary}


def test_show_each_says_which_people_have_a_picture_in_one_read(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    heard: list[StatementRun] = []
    statement_budget().heard = heard
    try:
        with TestClient(app) as client:
            sign_in(client, "admin")
            person = make_person(client, "Neve Alder")
            framed, bare = make_person(client, "Bryn Calloway"), make_person(client, "Cassia Lynn")
            write(
                db_path(client),
                [("UPDATE people SET cover_upload_id = 'u-1' WHERE id = ?", (framed,))],
            )

            def lines(listed: tuple[str, ...]) -> list[Event]:
                links = tuple(Link(kind="person", id=one, name=one) for one in listed)
                detail = (Detail(kind="person", words="people", links=links),) if links else ()
                return [
                    Event(
                        at=1,
                        actor=Actor.SIFT,
                        actor_name=None,
                        kind="named",
                        pieces=(),
                        detail=detail,
                    )
                ]

            def statements(listed: tuple[str, ...]) -> tuple[int, list[dict[str, Any]]]:
                async def told(*_: object, **__: object) -> list[Event]:
                    return lines(listed)

                monkeypatch.setattr(router_person_page, "history_of_person", told)
                before = len(heard)
                answer = client.get(f"/api/people/{person}/history").json()["items"]
                return len(heard) - before, answer

            alone = min(statements(())[0] for _ in range(3))
            asked, answer = min(
                (statements((framed, bare)) for _ in range(3)), key=lambda one: one[0]
            )
    finally:
        statement_budget().heard = None
    entries = {one["id"]: one for one in answer[0]["detail"][0]["entries"]}
    assert (entries[framed]["pictured"], entries[framed]["cover_upload_id"]) == (True, "u-1")
    assert entries[bare]["pictured"] is False
    assert asked == alone + 1
