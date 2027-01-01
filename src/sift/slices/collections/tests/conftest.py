# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.db import Database
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.ids import new_id
from sift.main import create_app
from sift.testing.auth import establish_session, give_pin, hide_for_caller

_EPOCH = 1_700_000_000

PASSWORD = "A-Collections-Test-Passw0rd!"

NEVER_EXISTED = "01HX0000000000000000000099"

NAMES = ("first", "second", "third")

_INSERT_ASSET = """
INSERT INTO assets
    (id, identity, media_type, width, height, duration_ms, size_bytes, original_filename, added_at)
VALUES (?, ?, 'video', 1920, 1080, 4000, ?, ?, ?)
"""

_INSERT_LOCATION = """
INSERT INTO asset_locations
    (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
"""

_SHARE_ITEM = """
INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)
VALUES (?, 'item', ?, ?, 'share', 0)
ON CONFLICT DO NOTHING
"""

_GRANT_ON_COLLECTION = """
INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)
VALUES (?, 'collection', ?, ?, ?, 0)
ON CONFLICT DO NOTHING
"""


@dataclass(frozen=True, slots=True)
class Library:
    root: str
    folder: str
    first: str
    second: str
    third: str
    media: Path

    @property
    def all_ids(self) -> list[str]:
        return [self.first, self.second, self.third]

    def path_of(self, name: str) -> Path:
        return self.media / "clips" / f"{name}.mp4"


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


def db_path(client: TestClient) -> Path:
    return client.app.state.database.path  # type: ignore[attr-defined,no-any-return]


def sign_in(client: TestClient, role: str = "admin", *, who: str = "one") -> str:
    user_id, token, csrf = establish_session(
        db_path(client), role=role, username=f"collections-{role}-{who}", password=PASSWORD
    )
    give_pin(db_path(client), user_id)
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


@pytest.fixture
def library(client: TestClient, tmp_path: Path) -> Library:
    media = tmp_path / "media" / "clips"
    media.mkdir(parents=True, exist_ok=True)

    root, folder = new_id(), new_id()
    statements: list[tuple[str, tuple[object, ...]]] = [
        (
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
            (root, "library", str(tmp_path / "media"), _EPOCH),
        ),
        (
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
            (folder, root, None, "clips", "clips"),
        ),
    ]

    ids: list[str] = []
    for offset, name in enumerate(NAMES):
        asset_id = new_id()
        ids.append(asset_id)
        payload = f"bytes of {name}".encode()
        (media / f"{name}.mp4").write_bytes(payload)
        statements.append(
            (
                _INSERT_ASSET,
                (asset_id, f"digest-{name}", len(payload), f"{name}.mp4", _EPOCH + offset),
            )
        )
        statements.append(
            (
                _INSERT_LOCATION,
                (
                    new_id(),
                    asset_id,
                    root,
                    folder,
                    f"clips/{name}.mp4",
                    f"{name}.mp4",
                    _EPOCH,
                    _EPOCH,
                ),
            )
        )

    write(db_path(client), statements)
    return Library(
        root=root,
        folder=folder,
        first=ids[0],
        second=ids[1],
        third=ids[2],
        media=tmp_path / "media",
    )


def share(client: TestClient, asset_id: str, user_id: str) -> None:
    write(db_path(client), [(_SHARE_ITEM, (new_id(), asset_id, user_id))])


def grant_on_collection(
    client: TestClient, collection_id: str, user_id: str, effect: str = "share"
) -> None:
    write(db_path(client), [(_GRANT_ON_COLLECTION, (new_id(), collection_id, user_id, effect))])


def grants_naming(client: TestClient, collection_id: str) -> list[dict[str, object]]:
    return read(
        db_path(client),
        "SELECT * FROM acl_grants WHERE object_type = 'collection' AND object_id = ?",
        (collection_id,),
    )


def vault_asset(client: TestClient, asset_id: str) -> None:
    hide_for_caller(client, "asset", asset_id)


def make_collection(client: TestClient, name: str) -> str:
    response = client.post("/api/collections", json={"name": name})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def set_vault(client: TestClient, collection_id: str, vault: bool):  # type: ignore[no-untyped-def]
    return client.put(f"/api/collections/{collection_id}/vault", json={"vault": vault})


def edit_items(client: TestClient, collection_id: str, asset_ids: list[str], action: str = "add"):  # type: ignore[no-untyped-def]
    return client.post(
        f"/api/collections/{collection_id}/items",
        json={"asset_ids": asset_ids, "action": action},
    )


def item_ids(client: TestClient, collection_id: str) -> list[str]:
    response = client.get(f"/api/collections/{collection_id}/items")
    assert response.status_code == 200, response.text
    return [str(item["id"]) for item in response.json()["items"]]
