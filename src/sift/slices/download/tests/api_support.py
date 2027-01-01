# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import functools
import importlib
from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi.testclient import TestClient

from sift.kernel.db import Database
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.slices.auth.crypto import generate_master_key
from sift.testing.auth import establish_session

download_api = importlib.import_module("sift.slices.download.router_connections")


_ENDPOINTS = [
    ("POST", "/api/downloads", {"url": "https://example.com/x"}),
    ("GET", "/api/downloads", None),
    ("POST", "/api/downloads/01HXsomeid/cancel", None),
    ("POST", "/api/downloads/01HXsomeid/anyway", None),
    ("GET", "/api/site-connections", None),
    ("POST", "/api/site-connections", {"site": "TikTok", "cookie": "c=1"}),
    ("DELETE", "/api/site-connections/01HXsomeid", None),
    ("POST", "/api/site-connections/preview", {"site": "TikTok", "cookie": "c=1"}),
    ("POST", "/api/site-connections/01HXsomeid/check", None),
    ("POST", "/api/downloads/01HXsomeid/remove", None),
    ("POST", "/api/downloads/01HXsomeid/pause", None),
    ("POST", "/api/downloads/01HXsomeid/resume", None),
    ("POST", "/api/downloads/01HXsomeid/restore", None),
    ("POST", "/api/downloads/bulk-preview", {"url": "https://www.youtube.com/playlist?list=P"}),
    ("POST", "/api/downloads/bulk", {"url": "https://www.youtube.com/playlist?list=P"}),
    ("GET", "/api/supported-sites", None),
    ("POST", "/api/downloads/01HXsomeid/retry", None),
    ("POST", "/api/downloads/01HXsomeid/first", None),
    ("GET", "/api/site-options", None),
    ("PUT", "/api/site-options/youtube", {"naming": "{site}"}),
    ("DELETE", "/api/site-options/youtube", None),
    ("POST", "/api/site-options/preview", {"naming": "{site}"}),
    ("GET", "/api/creator-art", None),
    ("GET", "/api/creator-art/someone", None),
    ("GET", "/api/downloads/01HXsomeid/files", None),
    ("GET", "/api/downloads/glance", None),
    ("GET", "/api/downloads/place?row=01M0NOSUCHDOWNLOAD00000000", None),
    ("POST", "/api/downloads/seen", None),
]


def sign_in(client: TestClient, role: str) -> str:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    user_id, token, csrf = establish_session(
        db_path, role=role, username=f"dl-{role}", password="Dl-Test-Passw0rd!"
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


def _call(client: TestClient, method: str, path: str, body: dict[str, str] | None) -> int:
    return int(client.request(method, path, json=body).status_code)


async def _block_the_job_of(database: Database, download_id: str) -> None:
    await database.execute(
        "UPDATE jobs SET state = 'blocked', error = ? WHERE id ="
        " (SELECT job_id FROM downloads WHERE id = ?)",
        ("Waiting for cookies", download_id),
    )


def _on_the_apps_loop(
    client: TestClient, work: Callable[..., Awaitable[None]], *args: object
) -> None:
    # quirk: Starlette's TestClient runs the app on a loop of its own, and asyncio.run would start a second
    portal = client.portal
    assert portal is not None, "the client is not running the application"
    portal.call(functools.partial(work, *args))


async def _fail_the_row(database: Database, download_id: str) -> None:
    from sift.slices.download.service import _SET_FAILED

    await database.execute(_SET_FAILED, ("It failed.", None, None, 1, download_id))


def _a_folder_in(client: TestClient, tmp_path: Path) -> str:
    directory = tmp_path / "library"
    directory.mkdir(parents=True, exist_ok=True)
    made = client.post("/api/library/roots", json={"abs_path": str(directory)})
    assert made.status_code == 201, made.text
    folders = client.get("/api/library/folders", params={"root": made.json()["id"]}).json()
    return str(folders["folders"][0]["id"])


def _paste_choices(client: TestClient) -> list[object]:
    path = client.app.state.database.path  # type: ignore[attr-defined]

    async def run() -> list[object]:
        database = Database(path, readers=1)
        await database.connect()
        try:
            rows = await database.fetch_all("SELECT remember FROM downloads ORDER BY id")
            return [row["remember"] for row in rows]
        finally:
            await database.close()

    return asyncio.run(run())


_A_LINK = "https://www.tiktok.com/@a/video/2"


def _aim_on_the_ledger(client: TestClient) -> tuple[str, str]:
    path = client.app.state.database.path  # type: ignore[attr-defined]

    async def run() -> tuple[str, str]:
        database = Database(path, readers=1)
        await database.connect()
        try:
            row = await database.fetch_one("SELECT aimed_kind, aimed_id, aimed_by FROM downloads")
            assert row is not None, "no download was queued at all"
            assert row["aimed_by"], "nobody was recorded as having dropped it"
            return str(row["aimed_kind"]), str(row["aimed_id"])
        finally:
            await database.close()

    return asyncio.run(run())


def _made(client: TestClient, path: str, body: dict[str, object]) -> str:
    answer = client.post(path, json=body)
    assert answer.status_code == 201, answer.text
    return str(answer.json()["id"])


def _unlock(client: TestClient) -> str:
    user_id = sign_in(client, "admin")
    client.app.state.master_keys.store(user_id, generate_master_key())  # type: ignore[attr-defined]
    return user_id


def _exported(expires: int, *, host: str = ".tiktok.com", name: str = "sessionid") -> str:
    return (
        "# Netscape HTTP Cookie File\n"
        + "\t".join([host, "TRUE", "/", "TRUE", str(expires), name, "kept-secret"])
        + "\n"
    )


class _Direct:
    def route_for(self, _url: str) -> _Direct:
        return self

    async def __aenter__(self) -> str | None:
        return None

    async def __aexit__(self, *_exc: object) -> None:
        return None


def _landed_in(client: TestClient, url: str, folder_id: str) -> str:
    download_id = str(client.post("/api/downloads", json={"url": url}).json()["id"])
    _write_row(
        client,
        "UPDATE downloads SET folder_id = ?, state = 'done' WHERE id = ?",
        (folder_id, download_id),
    )
    return download_id


def _ledger_rows(client: TestClient) -> int:
    path = client.app.state.database.path  # type: ignore[attr-defined]

    async def run() -> int:
        database = Database(path, readers=1)
        await database.connect()
        try:
            row = await database.fetch_one("SELECT COUNT(*) AS how_many FROM downloads")
            return 0 if row is None else int(row["how_many"])
        finally:
            await database.close()

    return asyncio.run(run())


def _write_row(client: TestClient, statement: str, values: tuple[object, ...]) -> None:
    path = client.app.state.database.path  # type: ignore[attr-defined]

    async def run() -> None:
        database = Database(path, readers=1)
        await database.connect()
        try:
            await database.execute(statement, values)
        finally:
            await database.close()

    asyncio.run(run())


async def _finished_from(database: Database, download_id: str, *, site: str, username: str) -> None:
    await database.execute(
        "UPDATE downloads SET state = 'done', site = ?, username = ? WHERE id = ?",
        (site, username, download_id),
    )


async def _named_from(database: Database, download_id: str) -> None:
    await database.execute(
        "UPDATE downloads SET state = 'done', site = 'TikTok', username = 'harlowquin',"
        " finished_at = 1787000000, post_id = '7409999999999999999', title = 'Tide pools',"
        " posted = '2026-09-01', original = 'b7c1e9a2f4d6' WHERE id = ?",
        (download_id,),
    )
