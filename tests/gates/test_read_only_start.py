# SPDX-License-Identifier: AGPL-3.0-or-later
"""A library found damaged starts read-only: every start-up writer sits behind the one damage
switch, sign-in and reads work, a write is refused with the server's sentence, and an admin's one
press repairs the library and gives it back."""

from __future__ import annotations

import ast
import asyncio
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import time
import traceback
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift import client as browser_client
from sift.kernel.config import get_settings
from sift.kernel.db import DATABASE_FILENAME, Database
from sift.kernel.db_damage import REFUSAL, DamageWatch
from sift.kernel.http import CSRF_HEADER_NAME
from sift.main import create_app
from sift.testing.auth import establish_session

pytestmark = pytest.mark.integration

SRC = Path(__file__).resolve().parents[2] / "src" / "sift"

#: Every write a start makes, by the module and the call: each must sit after a reading of
#: `damage.writing_stopped` in its function.
START_UP_WRITERS = {
    "wiring/storage.py": ("recover",),
    "wiring/workers.py": (
        "wiring.part_of_app(app, wiring.LEDGER).start",
        "wiring.part_of_app(app, wiring.LEDGER).close",
        "self._book.settle",
    ),
    "wiring/tasks.py": ("clock.ensure_all", "check_for_an_update_at_start"),
    "wiring/lifespan.py": ("_keep_the_days_added_up", "catch_up", "pool.start"),
}

_PASSWORD = "Read-Only-Start-Passw0rd!"


def test_every_start_up_writer_waits_on_the_damage_switch() -> None:
    for module, writers in START_UP_WRITERS.items():
        source = (SRC / module).read_text(encoding="utf-8")
        tree = ast.parse(source)
        for name in writers:
            calls = [
                node
                for node in ast.walk(tree)
                if isinstance(node, ast.Call) and ast.unparse(node.func) == name
            ]
            assert calls, f"{module} no longer calls {name}: follow it, or drop it from the list"
            for call in calls:
                function = next(
                    node
                    for node in ast.walk(tree)
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.lineno <= call.lineno <= (node.end_lineno or 0)
                    and not any(
                        isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and inner is not node
                        and inner.lineno <= call.lineno <= (inner.end_lineno or 0)
                        for inner in ast.walk(node)
                    )
                )
                before = "\n".join(source.splitlines()[function.lineno - 1 : call.lineno - 1])
                assert "damage.writing_stopped" in before, (
                    f"{module}: {name} at line {call.lineno} writes at start without asking "
                    "whether the library is damaged"
                )


def _current_library(path: Path) -> None:
    """A library with every schema step already taken, as on any day but an upgrade's."""
    path.parent.mkdir(parents=True, exist_ok=True)

    async def build() -> None:
        database = Database(path, readers=1)
        await database.connect()
        try:
            await database.initialize_schema()
        finally:
            await database.close()

    asyncio.run(build())


def test_the_sign_in_screen_is_answered_while_the_check_still_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check reads the whole file, minutes on a large library: nothing the sign-in screen
    asks may wait for it."""

    async def never_done(*_args: object, **_kwargs: object) -> None:
        await asyncio.Event().wait()

    page = tmp_path / "web" / "index.html"
    page.parent.mkdir()
    page.write_text("<!doctype html><title>Sift</title>", encoding="utf-8")
    monkeypatch.setattr(browser_client, "CLIENT_DIR", page.parent)
    monkeypatch.setattr(browser_client, "INDEX", page)
    # A library already current: a start with schema steps due waits for the check by design.
    _current_library(tmp_path / "data" / DATABASE_FILENAME)
    monkeypatch.setattr("sift.kernel.db.check_once", never_done)
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            database = client.app.state.database  # type: ignore[attr-defined]
            assert not database._first_check.is_set(), "the check is still reading"
            assert client.get("/health").status_code == 200
            assert client.get("/api/auth/status").status_code == 200
            assert client.get("/").status_code == 200
    finally:
        get_settings.cache_clear()


def _damage(path: Path) -> None:
    """Scramble the cells of the first index leaf holding a few entries."""
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    roots = connection.execute(
        "SELECT rootpage FROM sqlite_schema WHERE type = 'index' AND rootpage > 0"
    ).fetchall()
    size = connection.execute("PRAGMA page_size").fetchone()[0]
    connection.close()
    with path.open("r+b") as raw:
        for (root,) in roots:
            raw.seek((root - 1) * size)
            page = bytearray(raw.read(size))
            if page[0] == 10 and int.from_bytes(page[3:5], "big") > 3:
                for at in range(int.from_bytes(page[5:7], "big"), size, 7):
                    page[at] ^= 0x5A
                raw.seek((root - 1) * size)
                raw.write(page)
                return
    raise AssertionError("no index leaf to damage")


@pytest.fixture
def damaged_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    data = tmp_path / "data"
    monkeypatch.setenv("SIFT_DATA_DIR", str(data))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    path = data / DATABASE_FILENAME
    _current_library(path)
    establish_session(path, role="admin", username="repairer", password=_PASSWORD)
    _damage(path)
    writes: list[str] = []
    real_refuse = DamageWatch.refuse

    def counted(watch: DamageWatch) -> None:
        # The schema's own start (`initialize_schema`) runs beside the check and stops itself at
        # the first refusal; any other writer must not ask at all.
        if watch.damage is not None and not any(
            frame.name == "initialize_schema" for frame in traceback.extract_stack()
        ):
            writes.append(" <- ".join(frame.name for frame in traceback.extract_stack()[-6:-1]))
        real_refuse(watch)

    monkeypatch.setattr(DamageWatch, "refuse", counted)
    real_connect = Database.connect

    async def checked_first(database: Database, **kwargs: bool) -> None:
        # The check of this small file and the start race; here it answers first, so every
        # start-up writer meets a library already known damaged.
        await real_connect(database, **kwargs)
        await database.checked()

    monkeypatch.setattr(Database, "connect", checked_first)
    with TestClient(create_app()) as client:
        database = client.app.state.database  # type: ignore[attr-defined]
        client.portal.call(database.checked)  # type: ignore[union-attr]
        client.writes = writes
        yield client
    get_settings.cache_clear()


def _sign_in(client: TestClient) -> dict[str, str]:
    answer = client.post("/api/auth/login", json={"username": "repairer", "password": _PASSWORD})
    assert answer.status_code == 200, answer.text
    return {CSRF_HEADER_NAME: answer.json()["csrf_token"]}


def test_a_damaged_library_starts_read_only_and_lets_the_admin_in(
    damaged_app: TestClient,
) -> None:
    client = damaged_app
    assert client.get("/health").json() == {"status": "ok", "writing": "stopped"}
    assert client.writes == [], "a start-up writer ran on a damaged library"
    headers = _sign_in(client)
    assert client.get("/api/auth/me").status_code == 200, "a read, signed in"
    refused = client.post(
        "/api/auth/users", json={"username": "guest-one", "password": _PASSWORD}, headers=headers
    )
    assert refused.status_code == 503
    assert refused.json()["detail"] == REFUSAL


def test_one_press_repairs_the_library_and_gives_it_back(damaged_app: TestClient) -> None:
    client = damaged_app
    headers = _sign_in(client)
    started = client.post("/api/library/repair", headers=headers)
    assert started.status_code == 202, started.text
    again = client.post("/api/library/repair", headers=headers)
    assert again.status_code == 409, "a second press while one runs"
    deadline = time.monotonic() + 60
    while (state := client.get("/api/library/repair").json())["state"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert state["state"] == "done"
    database = client.app.state.database  # type: ignore[attr-defined]
    assert not database.damage.writing_stopped
    client.portal.call(database.execute, "CREATE TABLE after_repair (id INTEGER PRIMARY KEY)")  # type: ignore[union-attr]
    assert "writing" not in client.get("/health").json()
    kept = list((database.path.parent).glob("damaged-*"))
    assert kept and (kept[0] / DATABASE_FILENAME).is_file(), "the damaged file is kept"


def test_a_repair_that_does_not_prove_whole_leaves_everything_in_place(
    damaged_app: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = damaged_app
    database = client.app.state.database  # type: ignore[attr-defined]
    before = database.path.read_bytes()
    monkeypatch.setattr(
        "sift.kernel.db_repair._prove", lambda _copy, _rebuilt: ({}, ["row counts differ in t"])
    )
    headers = _sign_in(client)
    assert client.post("/api/library/repair", headers=headers).status_code == 202
    deadline = time.monotonic() + 60
    while (state := client.get("/api/library/repair").json())["state"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert state["state"] == "failed"
    assert database.damage.writing_stopped, "still refused, immediately"
    assert database.path.read_bytes() == before
    assert not list(database.path.parent.glob("damaged-*"))
