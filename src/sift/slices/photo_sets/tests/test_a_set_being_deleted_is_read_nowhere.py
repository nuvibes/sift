# SPDX-License-Identifier: AGPL-3.0-or-later
"""A set whose pictures are being let go, a page per write, is offered nowhere from the first page
to the last, to an admin or a guest."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.kernel.wiring import part_of_app
from sift.slices.photo_sets import SERVICE, service_deleting
from sift.slices.photo_sets.tests.conftest import (
    PASSWORD,
    Shoot,
    db_path,
    edit_items,
    make_set,
    read,
    share,
    sign_in,
    write,
)
from sift.testing.auth import establish_session

PICTURES = 24
PAGE = 8


class _APage(Exception):
    """The delete, stopped between two pages."""


def _pictures(client: TestClient, shoot: Shoot) -> list[str]:
    ids = [new_id() for _ in range(PICTURES)]
    statements: list[tuple[str, tuple[object, ...]]] = []
    for at, asset in enumerate(ids):
        statements += [
            (
                "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename,"
                " added_at) VALUES (?, ?, 'image', 1, ?, 0)",
                (asset, f"let-go-{at}", f"{at}.jpg"),
            ),
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                (new_id(), asset, shoot.root, shoot.folder, f"shoot/{at}.jpg", f"{at}.jpg"),
            ),
        ]
    write(db_path(client), statements)
    return ids


def _one_page(client: TestClient, monkeypatch: pytest.MonkeyPatch, set_id: str, user: str) -> bool:
    """Take the delete one page on; whether it is still under way."""
    app = client.app
    assert isinstance(app, FastAPI)

    async def stopped(_seconds: float) -> None:
        raise _APage

    async def run() -> bool:
        try:
            await part_of_app(app, SERVICE).delete(set_id, actor=Actor.user(user))
        except _APage:
            return True
        return False

    with monkeypatch.context() as held:
        held.setattr(service_deleting, "asyncio", SimpleNamespace(sleep=stopped))
        return bool(client.portal.call(run))  # type: ignore[union-attr]


def _get(client: TestClient, path: str, **params: object) -> Any:
    answer = client.get(path, params=params)
    assert answer.status_code == 200, answer.text
    return answer.json()


def _answers(client: TestClient, picture: str, set_id: str) -> dict[str, object]:
    """What the screens say of Photo Sets, by names and numbers."""
    wall = _get(client, "/api/photo-sets")
    on_file = _get(client, "/api/photo-sets", asset=picture)
    offered = _get(client, "/api/search/suggest", field="photo_sets", prefix="")
    return {
        "the wall": sorted(one["name"] for one in wall["items"]),
        "its total": wall["total"],
        "a file's own sets": sorted(one["name"] for one in on_file["items"]),
        "offered as typed": sorted(one["value"] for one in offered["matches"]),
        "the files under it": _get(client, "/api/assets", photo_sets=set_id)["total"],
        "its page": client.get(f"/api/photo-sets/{set_id}").status_code,
    }


def test_every_page_of_a_delete_reads_as_though_the_set_were_gone(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_deleting, "DELETE_FIRST_PAGE", PAGE)
    monkeypatch.setattr(service_deleting, "PRESS_MOST_PAGE", PAGE)
    admin = sign_in(client, "admin")
    as_admin = (client.cookies[SESSION_COOKIE_NAME], client.headers[CSRF_HEADER_NAME])
    ids = _pictures(client, shoot)
    kept, going = make_set(client, "harbour"), make_set(client, "pier")
    assert edit_items(client, kept, ids[:2]).status_code < 300
    assert edit_items(client, going, ids).status_code < 300
    guest, token, csrf = establish_session(
        db_path(client), role="guest", username="sets-guest-reads", password=PASSWORD
    )
    # Every picture, so the guest is shown the set until its delete begins.
    for asset in ids:
        share(client, asset, guest)

    def both() -> list[dict[str, object]]:
        said = []
        for cookie, header in (as_admin, (token, csrf)):
            client.cookies.set(SESSION_COOKIE_NAME, cookie)
            client.headers[CSRF_HEADER_NAME] = header
            said.append(_answers(client, ids[0], going))
        return said

    for one in both():
        assert (one["the wall"], one["its total"]) == (["harbour", "pier"], 2)
        assert one["a file's own sets"] == ["harbour", "pier"], one
        assert one["offered as typed"] == ["harbour", "pier"], one
        assert (one["the files under it"], one["its page"]) == (PICTURES, 200)

    left: list[object] = []
    while _one_page(client, monkeypatch, going, admin):
        rows = read(
            db_path(client),
            "SELECT COUNT(*) AS n FROM photo_set_items WHERE photo_set_id = ?",
            (going,),
        )
        left.append(rows[0]["n"])
        for one in both():
            assert one == {
                "the wall": ["harbour"],
                "its total": 1,
                "a file's own sets": ["harbour"],
                "offered as typed": ["harbour"],
                "the files under it": 0,
                "its page": 404,
            }, left
    assert left == [16, 8, 0]
    assert read(db_path(client), "SELECT id FROM photo_sets") == [{"id": kept}]
