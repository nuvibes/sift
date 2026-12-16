# SPDX-License-Identifier: AGPL-3.0-or-later
"""A User who is not an admin is shown their own Loops, the machine's and an admin's, never another
User's: on the wall, one at a time, by position, in every card count and in the Loops facet. An
admin is shown every Loop."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.gates.authz.seeds import (
    A_COLLECTION,
    A_FOLDER,
    A_PERSON,
    A_SITE,
    A_SONG,
    A_TAG,
    AN_ASSET,
)
from tests.gates.test_authz_matrix import seed_the_library

from sift.kernel import wiring
from sift.kernel.changes import COALESCE_SECONDS
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.slices.backup import recycle
from sift.testing.auth import establish_session
from sift.testing.authz import booted
from sift.testing.library import seed_loop, seed_tag, share_folder, write_rows

pytestmark = pytest.mark.integration

ADMINS = "01HX00000000000000000LC001"
#: A tag no file carries, put on Loops in their own right.
LOOSE_TAG = "01HX00000000000000000LT001"
_TAG_LOOP = "INSERT INTO loop_tags (loop_id, tag_id, added_at) VALUES (?, ?, 0)"
#: The seeded Loop, which says no maker: the machine's.
MACHINES = "01HX0000000000000000000022"
_FORGET = "DELETE FROM loops WHERE id = ?"
_CARDS = (
    ("person", A_PERSON),
    ("tag", A_TAG),
    ("collection", A_COLLECTION),
    ("song", A_SONG),
    ("site", A_SITE),
)


def _as(client: TestClient, token: str, csrf: str) -> None:
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf


def _made(client: TestClient, name: str) -> str:
    body = {"asset_id": AN_ASSET, "start_ms": 100, "end_ms": 900, "name": name}
    answer = client.post("/api/loops", json=body)
    assert answer.status_code == 201, answer.text
    return str(answer.json()["id"])


def _loops(client: TestClient, query: str = "") -> set[str]:
    return {one["id"] for one in client.get(f"/api/loops{query}").json()["items"]}


def _cell(client: TestClient, kind: str, entity: str) -> Any:
    return client.get(f"/api/related/{kind}/{entity}").json()["loops"]


def _position(client: TestClient, user_id: str, loop_id: str) -> int | None:
    access = wiring.part_of_app(client.app, wiring.ACCESS)  # type: ignore[arg-type]

    async def ask() -> int | None:
        viewer = await access.load_viewer(user_id)
        assert viewer is not None
        return await access.position_of_loop(viewer, loop_id)

    return client.portal.call(ask)  # type: ignore[union-attr]


def _facet(client: TestClient) -> dict[str, int]:
    rows = client.get("/api/assets/facets?facet=loops").json()
    items = rows["values"]
    return {one["value"]: one["count"] for one in items}


def test_a_user_is_shown_their_own_the_machines_and_an_admins_loops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(recycle, "has_recycle_bin", lambda _place: False)
    with booted(tmp_path, seed_the_library) as client:
        db = client.app.state.database.path  # type: ignore[attr-defined]
        a_id, a_token, a_csrf = establish_session(
            db, role="guest", username="guest-a", password="Pw-guest-a-1!"
        )
        b_id, b_token, b_csrf = establish_session(
            db, role="guest", username="guest-b", password="Pw-guest-b-1!"
        )
        admin_id, admin_token, admin_csrf = establish_session(
            db, role="admin", username="the-admin", password="Pw-the-admin-1!"
        )
        share_folder(db, A_FOLDER, a_id, grant_id=f"01HX{a_id[4:]}")
        share_folder(db, A_FOLDER, b_id, grant_id=f"01HX{b_id[4:]}")
        write_rows(db, [(_FORGET, (MACHINES,))])
        _as(client, a_token, a_csrf)
        before = {kind: _cell(client, kind, entity) for kind, entity in _CARDS}
        assert "any" not in _facet(client)

        # Another User's Loop alone, made as they make one (it announces): nothing moves for A.
        _as(client, b_token, b_csrf)
        others = _made(client, "b own")
        _as(client, a_token, a_csrf)
        assert "any" not in _facet(client)
        assert {kind: _cell(client, kind, entity) for kind, entity in _CARDS} == before
        assert _loops(client) == set()

        seed_loop(db, ADMINS, AN_ASSET, created_by=admin_id, name="the admin's")
        seed_loop(db, MACHINES, AN_ASSET)
        own = _made(client, "a own")
        assert _facet(client).get("any") == 1
        seed_tag(db, LOOSE_TAG, "loose")
        write_rows(db, [(_TAG_LOOP, (own, LOOSE_TAG)), (_TAG_LOOP, (others, LOOSE_TAG))])

        shown = {own, ADMINS, MACHINES}
        assert _loops(client) == shown
        assert client.get(f"/api/loops/{others}").status_code == 404
        assert client.get(f"/api/loops/{others}/thumb").status_code == 404
        assert client.get(f"/api/loops/{own}").status_code == 200
        assert _loops(client, f"?tag={LOOSE_TAG}") == {own}
        assert _loops(client, "?called=b%20own") == set()
        assert _position(client, a_id, others) is None
        assert _position(client, a_id, own) is not None
        for kind, entity in _CARDS:
            # Three more: A's own, the admin's and the machine's; B's adds nothing.
            assert _cell(client, kind, entity) == before[kind] + 3, kind
        assert _cell(client, "tag", LOOSE_TAG) == 1

        _as(client, admin_token, admin_csrf)
        assert _loops(client) == shown | {others}
        assert _loops(client, f"?tag={LOOSE_TAG}") == {own, others}
        assert _cell(client, "person", A_PERSON) == before["person"] + 4
        assert _cell(client, "tag", LOOSE_TAG) == 2
        assert _position(client, admin_id, others) is not None


def test_a_users_loop_moves_no_other_users_screen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Making, renaming, tagging and forgetting a guest's Loop is told to that guest and the admins,
    never to another guest the file is shared with; the machine's Loop is told to everyone."""
    monkeypatch.setattr(recycle, "has_recycle_bin", lambda _place: False)
    with booted(tmp_path, seed_the_library) as client:
        db = client.app.state.database.path  # type: ignore[attr-defined]
        made = {
            name: establish_session(db, role=role, username=name, password="Pw-whose-told-1!")
            for name, role in (("told-a", "guest"), ("told-b", "guest"), ("told-x", "admin"))
        }
        for name in ("told-a", "told-b"):
            share_folder(db, A_FOLDER, made[name][0], grant_id=f"01HX{made[name][0][4:]}")
        bus = wiring.part_of_app(client.app, wiring.CHANGES)  # type: ignore[arg-type]

        def marks() -> tuple[str, str]:
            """Both marks once whatever was held for either is due."""
            later = time.monotonic() + COALESCE_SECONDS
            return (
                bus.mark_for(made["told-b"][0], admin=False, now=later),
                bus.mark_for(made["told-x"][0], admin=True, now=later),
            )

        _as(client, *made["told-a"][1:])
        before = marks()
        mine = _made(client, "a's own")
        assert client.put(f"/api/loops/{mine}", json={"name": "renamed"}).status_code < 300
        assert client.post("/api/loops/forget", json={"loop_ids": [mine]}).status_code < 300
        after = marks()
        assert after[0] == before[0], "another guest was told of a guest's own Loop"
        assert after[1] != before[1], "no admin was told"

        _as(client, *made["told-x"][1:])
        tagged = client.post(f"/api/loops/{MACHINES}/tags", json={"tag_id": A_TAG, "add": True})
        assert tagged.status_code < 300
        assert marks()[0] != after[0], "the machine's Loop is everyone's to be told of"


def test_a_deleted_guests_loops_go_with_them_and_the_filter_says_nothing_of_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(recycle, "has_recycle_bin", lambda _place: False)
    with booted(tmp_path, seed_the_library) as client:
        db = client.app.state.database.path  # type: ignore[attr-defined]
        made = {
            name: establish_session(db, role=role, username=name, password="Pw-gone-with-1!")
            for name, role in (("gone-a", "guest"), ("stays-b", "guest"), ("gone-x", "admin"))
        }
        for name in ("gone-a", "stays-b"):
            share_folder(db, A_FOLDER, made[name][0], grant_id=f"01HX{made[name][0][4:]}")
        write_rows(db, [(_FORGET, (MACHINES,))])

        def with_loops() -> int:
            answer = client.get("/api/assets", params={"loops": "any"})
            assert answer.status_code == 200, answer.text
            return len(answer.json()["items"])

        _as(client, *made["gone-a"][1:])
        _made(client, "a's own")
        assert with_loops() == 1
        _as(client, *made["stays-b"][1:])
        assert with_loops() == 0

        _as(client, *made["gone-x"][1:])
        assert with_loops() == 1
        assert client.delete(f"/api/auth/users/{made['gone-a'][0]}").status_code < 300
        assert _loops(client) == set()
        _as(client, *made["stays-b"][1:])
        assert _loops(client) == set()
