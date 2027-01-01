# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.access import index_assets
from sift.kernel.config import get_settings
from sift.kernel.db import Database
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.ids import new_id
from sift.kernel.jobs import WorkerPool
from sift.main import create_app
from sift.testing.auth import establish_session
from sift.testing.library import hide_for

PASSWORD = "A-Search-Test-Passw0rd!"

EPOCH = 1_782_864_000

_INSERT_ASSET = """
INSERT INTO assets
    (id, identity, media_type, duration_ms, size_bytes, original_filename, added_at)
VALUES (?, ?, ?, ?, 1024, ?, ?)
"""

_INSERT_LOCATION = """
INSERT INTO asset_locations
    (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
"""

_GRANT = """
INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)
VALUES (?, ?, ?, ?, ?, 0)
ON CONFLICT DO NOTHING
"""


@dataclass(frozen=True, slots=True)
class World:
    root: str
    clips: str
    holiday: str

    beach: str
    walk: str
    private: str
    vaulted: str

    tag_beach: str
    tag_city: str
    person: str
    username: str
    site: str
    collection: str
    photo_set: str

    names: dict[str, str] = field(default_factory=dict)

    @property
    def visible_to_guest(self) -> str:
        return self.beach


def write(db_path: Path, statements: list[tuple[str, tuple[object, ...]]]) -> None:

    async def run() -> None:
        database = Database(db_path, readers=1)
        await database.connect()
        try:
            async with database.write() as connection:
                for sql, params in statements:
                    await connection.execute(sql, params)
        finally:
            await database.close()

    asyncio.run(run())


def put_song(db_path: Path, asset_id: str, name: str) -> str:
    song_id = new_id()
    write(
        db_path,
        [
            (
                "INSERT INTO songs (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
                (song_id, name, name.lower()),
            ),
            (
                "INSERT INTO song_files (asset_id, song_id, added_at) VALUES (?, ?, 0)",
                (asset_id, song_id),
            ),
        ],
    )
    return song_id


def read(db_path: Path, sql: str, params: tuple[object, ...] = ()) -> list[dict[str, object]]:

    async def run() -> list[dict[str, object]]:
        database = Database(db_path, readers=1)
        await database.connect()
        try:
            rows = await database.fetch_all(sql, params)
            return [dict(row) for row in rows]
        finally:
            await database.close()

    return asyncio.run(run())


def reindex(
    db_path: Path, *, asset_id: str | None = None, asset_ids: list[str] | None = None
) -> int:

    async def run() -> int:
        database = Database(db_path, readers=1)
        await database.connect()
        try:
            if asset_ids is not None:
                return await index_assets(database, asset_ids=asset_ids)
            return await index_assets(database, asset_id=asset_id, rebuild=asset_id is None)
        finally:
            await database.close()

    return asyncio.run(run())


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))

    async def _no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", _no_workers)
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as running:
        yield running


def db_path(client: TestClient) -> Path:
    return client.app.state.database.path  # type: ignore[attr-defined,no-any-return]


def sign_in(client: TestClient, role: str = "admin", *, who: str = "one") -> str:
    user_id, token, csrf = establish_session(
        db_path(client), role=role, username=f"search-{role}-{who}", password=PASSWORD
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


@pytest.fixture
def world(client: TestClient, tmp_path: Path) -> World:
    media = tmp_path / "media"
    (media / "clips" / "holiday").mkdir(parents=True, exist_ok=True)

    root, clips, holiday = new_id(), new_id(), new_id()
    beach, walk, private, vaulted = new_id(), new_id(), new_id(), new_id()
    tag_beach, tag_city = new_id(), new_id()
    person, username, site, collection = new_id(), new_id(), new_id(), new_id()
    photo_set = new_id()

    statements: list[tuple[str, tuple[object, ...]]] = [
        (
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
            (root, "library", str(media), EPOCH),
        ),
        (
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
            (clips, root, None, "clips", "clips"),
        ),
        (
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
            (holiday, root, clips, "clips/holiday", "holiday"),
        ),
        ("INSERT INTO tags (id, name, created_at) VALUES (?, ?, ?)", (tag_beach, "beach", EPOCH)),
        ("INSERT INTO tags (id, name, created_at) VALUES (?, ?, ?)", (tag_city, "city", EPOCH)),
        (
            "INSERT INTO people (id, name, created_at) VALUES (?, ?, ?)",
            (person, "Jane Doe", EPOCH),
        ),
        (
            "INSERT INTO people_aliases (id, person_id, alias) VALUES (?, ?, ?)",
            (new_id(), person, "JD"),
        ),
        ("INSERT INTO sites (id, name, kind) VALUES (?, ?, ?)", (site, "TikTok", "video")),
        (
            "INSERT INTO usernames (id, site_id, name, person_id, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (username, site, "janed", person, EPOCH),
        ),
        (
            "INSERT INTO collections (id, name, created_at) VALUES (?, ?, ?)",
            (collection, "Best of", EPOCH),
        ),
        (
            "INSERT INTO photo_sets (id, name, origin, created_at) VALUES (?, ?, ?, ?)",
            (photo_set, "Beach shoot", "manual", EPOCH),
        ),
    ]

    files = {
        "beach_sunset_2024.mp4": (beach, holiday, "video", 4_000, EPOCH),
        "sunsetwalk.mp4": (walk, clips, "video", 600_000, EPOCH + 86_400),
        "private_notes.mp4": (private, clips, "video", 1_000, EPOCH + 172_800),
        "vaulted_secret.mp4": (vaulted, clips, "image", None, EPOCH + 259_200),
    }
    for filename, (asset_id, folder, media_type, duration, added) in files.items():
        rel = "clips/holiday" if folder == holiday else "clips"
        (media / rel / filename).write_bytes(b"bytes of " + filename.encode())
        statements.append(
            (
                _INSERT_ASSET,
                (asset_id, f"digest-{filename}", media_type, duration, filename, added),
            )
        )
        statements.append(
            (
                _INSERT_LOCATION,
                (new_id(), asset_id, root, folder, f"{rel}/{filename}", filename, EPOCH, EPOCH),
            )
        )

    statements.extend(
        [
            ("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (beach, tag_beach)),
            ("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (walk, tag_city)),
            ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (beach, person)),
            (
                "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
                (beach, username),
            ),
            (
                "INSERT INTO collection_items (collection_id, asset_id) VALUES (?, ?)",
                (collection, beach),
            ),
            (
                "INSERT INTO photo_set_items (photo_set_id, asset_id, position) VALUES (?, ?, ?)",
                (photo_set, beach, 0),
            ),
        ]
    )

    write(db_path(client), statements)
    hide_for(db_path(client), "asset", vaulted, sign_in(client, "admin"))
    reindex(db_path(client))

    return World(
        root=root,
        clips=clips,
        holiday=holiday,
        beach=beach,
        walk=walk,
        private=private,
        vaulted=vaulted,
        tag_beach=tag_beach,
        tag_city=tag_city,
        person=person,
        username=username,
        site=site,
        collection=collection,
        photo_set=photo_set,
        names={value[0]: name for name, value in files.items()},
    )


def share(client: TestClient, object_type: str, object_id: str | None, user_id: str) -> None:
    write(db_path(client), [(_GRANT, (new_id(), object_type, object_id, user_id, "share"))])


def restrict(client: TestClient, object_type: str, object_id: str | None, user_id: str) -> None:
    write(db_path(client), [(_GRANT, (new_id(), object_type, object_id, user_id, "restrict"))])


def submit(client: TestClient, query: str) -> None:
    response = client.post(
        "/api/search/history", json={"kind": "query", "subject": query, "label": query}
    )
    assert response.status_code == 204, response.text


def found(client: TestClient, **params: object) -> tuple[list[str], int]:
    response = client.get("/api/assets", params=params)
    assert response.status_code == 200, response.text
    body = response.json()
    return [item["id"] for item in body["items"]], int(body["total"])
