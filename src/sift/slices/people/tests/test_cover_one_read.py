# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person's or a Site's cover is named by the row the scoped read answered, with no second read.

The scoped row already carries the cover's file, moment, upload and frame, the file withheld where
this viewer may not see it. The answer it gives is held here against the reads it replaced, kept
below as the oracle: the scoped row for the yes or no, then the cover columns read again off the
table, then the file's own scoped read. Every way a viewer can stand is walked: an admin and a
guest, shared and not, the person or the folder hidden, the cover's file concealed, Hidden shut
and open, a concealed file absent or drawn as a locked tile.
"""

from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Viewer
from sift.kernel.access.viewer import Concealment
from sift.kernel.content import DerivativeKind, derivative_relpath, params_key
from sift.kernel.covers import ChosenCover, chosen_of
from sift.kernel.ids import new_id
from sift.slices.people.tests.conftest import (
    Library,
    db_path,
    make_person,
    make_username,
    read,
    share,
    sign_in,
    write,
)
from sift.testing.library import hidden_row

pytestmark = pytest.mark.integration

NEVER_EXISTED = "01HX0000000000000000000099"

_MOMENT = 1_000


def _still(client: TestClient, asset_id: str, at_ms: int | None = None) -> None:
    """A built still of one file, a row and the bytes in the cache, as the stills job leaves it."""
    params = None if at_ms is None else {"at_ms": at_ms}
    relative = derivative_relpath(asset_id, DerivativeKind.THUMB, extension="jpg", params=params)
    cache = Path(client.app.state.settings.cache_dir)  # type: ignore[attr-defined]
    written = cache / relative
    written.parent.mkdir(parents=True, exist_ok=True)
    written.write_bytes(b"a still")
    write(
        db_path(client),
        [
            (
                "INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, params, size_bytes,"
                " content_hash, created_at) VALUES (?, ?, 'thumb', ?, ?, 7, 'seeded', 0)",
                (new_id(), asset_id, relative, params_key(params)),
            )
        ],
    )


def _upload(client: TestClient) -> str:
    upload_id = new_id()
    cache = Path(client.app.state.settings.cache_dir)  # type: ignore[attr-defined]
    (cache / "covers").mkdir(parents=True, exist_ok=True)
    (cache / "covers" / f"{upload_id}.jpg").write_bytes(b"an upload")
    write(
        db_path(client),
        [
            (
                "INSERT INTO cover_pictures (id, rel_cache_path, size_bytes, created_at)"
                " VALUES (?, ?, 9, 0)",
                (upload_id, f"covers/{upload_id}.jpg"),
            )
        ],
    )
    return upload_id


def _point(
    client: TestClient,
    table: str,
    row_id: str,
    *,
    asset_id: str | None = None,
    at_ms: int | None = None,
    upload_id: str | None = None,
) -> None:
    write(
        db_path(client),
        [
            (
                f"UPDATE {table} SET cover_asset_id = ?, cover_at_ms = ?, cover_upload_id = ?"  # noqa: S608
                " WHERE id = ?",
                (asset_id, at_ms, upload_id, row_id),
            )
        ],
    )


def _on_both(client: TestClient, library: Library, person_id: str) -> None:
    write(
        db_path(client),
        [
            ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (one, person_id))
            for one in (library.shared, library.private)
        ],
    )


def _site(client: TestClient, library: Library) -> str:
    username = make_username(client, "Riverbend Clips", "harbor_lights")
    write(
        db_path(client),
        [
            ("INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)", (one, username))
            for one in (library.shared, library.private)
        ],
    )
    rows = read(db_path(client), "SELECT site_id FROM usernames WHERE id = ?", (username,))
    return str(rows[0]["site_id"])


async def _answer(access: Any, viewer: Viewer, chosen: ChosenCover) -> tuple[object, ...]:
    """What `serve_cover` sends for this cover: the upload, the still, or no picture of a file."""
    if chosen.upload_id is not None:
        return ("upload", chosen.upload_id, chosen.frame)
    if chosen.asset_id is None:
        return ("no file",)
    params = None if chosen.at_ms is None else {"at_ms": chosen.at_ms}
    served = await access.serve_derivative(
        viewer, chosen.asset_id, DerivativeKind.THUMB, params=params
    )
    if served is None:
        return ("no file",)
    return ("still", served.path, served.version, served.concealed, chosen.frame)


async def _visible(access: Any, viewer: Viewer, kind: str, entity_id: str) -> Any:
    if kind == "person":
        return await access.visible_person(viewer, entity_id)
    return await access.visible_site(viewer, entity_id)


async def _oracle(
    people: Any, access: Any, viewer: Viewer, kind: str, entity_id: str
) -> tuple[object, ...] | None:
    """The reads a cover was served from before: the scoped row, the table's cover, the file."""
    if await _visible(access, viewer, kind, entity_id) is None:
        return None
    return await _answer(access, viewer, await people.chosen_cover(kind, entity_id))


async def _now(access: Any, viewer: Viewer, kind: str, entity_id: str) -> tuple[object, ...] | None:
    scoped = await _visible(access, viewer, kind, entity_id)
    if scoped is None:
        return None
    return await _answer(access, viewer, chosen_of(scoped))


def _viewers(user_id: str, role: str) -> list[Viewer]:
    """One user in every standing a session can give them."""
    plain = Viewer(id=user_id, role=role)  # type: ignore[arg-type]
    return [
        dataclasses.replace(plain, show_hidden=shown, concealment=how)
        for shown in (False, True)
        for how in (Concealment.FULLY_GONE, Concealment.PLACEHOLDER)
    ]


@pytest.fixture
def scene(client: TestClient, library: Library) -> Iterator[dict[str, Any]]:
    """Covers of every kind, and users standing every way to them."""
    admin = sign_in(client, "admin")
    names = ("plain", "private", "moment", "upload", "none", "hidden", "concealed")
    people = {name: make_person(client, f"Cover {name}") for name in names}
    for person_id in people.values():
        _on_both(client, library, person_id)
    _still(client, library.shared)
    _still(client, library.private)
    _still(client, library.shared, _MOMENT)
    _point(client, "people", people["plain"], asset_id=library.shared)
    _point(client, "people", people["private"], asset_id=library.private)
    _point(client, "people", people["moment"], asset_id=library.shared, at_ms=_MOMENT)
    _point(client, "people", people["upload"], upload_id=_upload(client))
    _point(client, "people", people["hidden"], asset_id=library.shared)
    _point(client, "people", people["concealed"], asset_id=library.shared)
    site = _site(client, library)
    _point(client, "sites", site, asset_id=library.private)

    shared = sign_in(client, "guest", who="shared")
    stranger = sign_in(client, "guest", who="stranger")
    folder_hider = sign_in(client, "admin", who="folder")
    # Signed in last, so the client's session is this guest's.
    plain = sign_in(client, "guest", who="plain")
    share(client, library.shared, shared)
    share(client, library.shared, plain)
    statements = [
        hidden_row("folder", library.folder, folder_hider),
        hidden_row("person", people["hidden"], plain),
    ]
    for user in (admin, shared):
        statements.append(hidden_row("person", people["hidden"], user))
        statements.append(hidden_row("asset", library.shared, user))
    write(db_path(client), statements)
    yield {
        "entities": [("person", one) for one in people.values()] + [("site", site)],
        "users": [
            (admin, "admin"),
            (shared, "guest"),
            (stranger, "guest"),
            (folder_hider, "admin"),
            (plain, "guest"),
        ],
        "people": people,
        "site": site,
        "admin": admin,
    }


def test_every_viewer_way_gets_the_cover_the_old_reads_gave(
    client: TestClient, scene: dict[str, Any]
) -> None:
    people = client.app.state.people  # type: ignore[attr-defined]
    access = client.app.state.access  # type: ignore[attr-defined]
    portal = client.portal
    assert portal is not None
    walked, refused, stills, concealed, withheld = 0, 0, 0, 0, 0
    for kind, entity_id in scene["entities"]:
        for user_id, role in scene["users"]:
            for viewer in _viewers(user_id, role):
                old = portal.call(_oracle, people, access, viewer, kind, entity_id)
                new = portal.call(_now, access, viewer, kind, entity_id)
                assert new == old, (kind, entity_id, role, user_id, viewer)
                walked += 1
                refused += new is None
                stills += new is not None and new[0] == "still"
                concealed += new is not None and new[0] == "still" and bool(new[3])
                withheld += new == ("no file",)
    # The walk reached every answer: refused, a still, a concealed still, a file withheld.
    assert walked == 8 * 5 * 4
    assert refused and stills and concealed and withheld
    unknown = portal.call(
        _now, access, _viewers(scene["admin"], "admin")[0], "person", NEVER_EXISTED
    )
    assert unknown is None


def test_a_refused_cover_answers_what_an_unknown_one_does(
    client: TestClient, scene: dict[str, Any]
) -> None:
    refused = client.get(f"/api/people/{scene['people']['hidden']}/cover?v=token")
    unknown = client.get(f"/api/people/{NEVER_EXISTED}/cover?v=token")
    assert refused.status_code == unknown.status_code == 404
    assert refused.json() == unknown.json()
    # A file this guest may not see is answered as no cover at all.
    withheld = client.get(f"/api/people/{scene['people']['private']}/cover?v=token")
    none = client.get(f"/api/people/{scene['people']['none']}/cover?v=token")
    assert withheld.status_code == none.status_code == 404
    assert withheld.json() == none.json()
    assert "max-age" not in withheld.headers.get("cache-control", "")


def test_a_cover_is_served_from_three_reads(
    client: TestClient, scene: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The scoped row, the file's scoped row, its still: the cover is not read a second time."""
    database = client.app.state.database  # type: ignore[attr-defined]
    asked: list[tuple[object, str]] = []
    for name in ("fetch_one", "fetch_all"):
        real = getattr(database, name)

        def counted(statement: Any, *args: Any, _real: Any = real, **kwargs: Any) -> Any:
            asked.append((asyncio.current_task(), str(getattr(statement, "sql", statement))))
            return _real(statement, *args, **kwargs)

        monkeypatch.setattr(database, name, counted)
    sign_in(client, "admin", who="reads")
    asked.clear()
    answer = client.get(f"/api/people/{scene['people']['plain']}/cover")
    assert answer.status_code == 200
    # Only the request's own reads: the tasks running beside it read on their own schedule.
    request = next(task for task, one in asked if "FROM sessions" in one)
    own = [one for task, one in asked if task is request]
    # The session and its settings are every route's; the rest are the cover's.
    reads = [one for one in own if not any(each in one for each in _SIGNED_IN)]
    assert len(reads) == 3, [one[:80] for one in reads]


_SIGNED_IN = ("FROM sessions", "FROM user_settings", "FROM users WHERE")
