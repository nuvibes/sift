# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every path the front door sorts is one a route answers, so a renamed route cannot slip out of
the list that kept it at home, and a write no route takes stops at the door."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from sift.kernel import front_door
from sift.kernel.config import get_settings
from sift.kernel.front_door import FRONT_DOOR, FrontDoor, Guard, Reach, reach_of
from sift.kernel.wiring import provide
from sift.main import create_app
from sift.testing.outside import PUBLIC_HOST, from_outside
from tests.gates.authz.seeds import WEBSOCKET
from tests.gates.test_authz_matrix import MATRIX, mounted_routes

pytestmark = pytest.mark.unit

_WRITES = {(verb, path) for verb, path in MATRIX if verb not in front_door.SAFE_METHODS}
_READS = {path for verb, path in MATRIX if verb == "GET"}


def _answers(root: str, paths: set[str]) -> bool:
    return any(path == root or path.startswith(f"{root}/") for path in paths)


@pytest.mark.parametrize(
    "root", [*front_door._HOME_WRITES, *front_door._OPEN_WRITES, *front_door._ASKS_WRITES]
)
def test_a_listed_write_is_a_route(root: str) -> None:
    assert _answers(root, {path for _verb, path in _WRITES})


#: What a guest does about their own request: the only swap writes answered from outside.
_A_GUESTS_ASKING = {
    ("POST", "/api/swap/requests"),
    ("POST", "/api/swap/requests/{request_id}/withdraw"),
}


def test_a_guests_asking_is_the_only_swap_write_from_outside() -> None:
    swap = {(verb, path) for verb, path in _WRITES if path.startswith("/api/swap/")}
    assert swap >= _A_GUESTS_ASKING, "a renamed route is not left open by its old name"
    assert len(swap) > len(_A_GUESTS_ASKING)
    reached = {one: reach_of(*one) for one in swap}
    assert {one for one, reach in reached.items() if reach is not Reach.HOME} == _A_GUESTS_ASKING
    assert {reached[one] for one in _A_GUESTS_ASKING} == {Reach.OPEN}


@pytest.mark.parametrize("root", front_door._HOME_READS)
def test_a_listed_read_is_a_route(root: str) -> None:
    assert _answers(root, _READS)


@pytest.mark.parametrize(
    ("verb", "path"),
    [
        ("POST", "/api/ledger/{event_id}/undo-all"),
        ("DELETE", "/api/assets/{asset_id}"),
        ("POST", "/api/auth/users"),
        ("POST", "/api/auth/users/{user_id}/invite"),
        ("PUT", "/api/sharing"),
        ("POST", "/api/sharing/revoke"),
        ("POST", "/api/library/grants"),
    ],
)
def test_what_lets_somebody_in_or_removes_asks_for_the_password(verb: str, path: str) -> None:
    assert (verb, path) in _WRITES
    assert reach_of(verb, path) is Reach.ASKS


# --- the whole table, asked from outside -----------------------------------------------------


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    """The real application, for its route table and its door."""
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


#: What the stand-in behind the door answers, so a request it let in is told from its refusals.
LET_IN = 299


async def _behind(scope: Scope, receive: Receive, send: Send) -> None:
    await send({"type": "http.response.start", "status": LET_IN, "headers": []})
    await send({"type": "http.response.body", "body": b"{}"})


async def _ask(
    asked: ASGIApp, app: FastAPI, method: str, path: str, *, away: bool = True
) -> tuple[int, str]:
    """The status and the words of the answer to exactly this path, at an unhurried pace."""
    provide(app, FRONT_DOOR, FrontDoor(host=PUBLIC_HOST))
    headers = from_outside() if away else {"host": "localhost"}
    status, body = 0, b""

    async def nothing() -> Message:
        return {"type": "http.request", "body": b""}

    async def told(message: Message) -> None:
        nonlocal status, body
        status = message.get("status", status)
        body += message.get("body", b"")

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "scheme": "http",
        "query_string": b"",
        "client": ("127.0.0.1", 1),
        "app": app,
        "headers": [(name.encode(), value.encode()) for name, value in headers.items()],
    }
    await asked(scope, nothing, told)
    return status, str(json.loads(body).get("detail", ""))


async def test_every_real_route_reaches_as_far_as_the_lists_say(app: FastAPI) -> None:
    guard = Guard(_behind)
    routes = {one for one in mounted_routes(app) if one[0] != WEBSOCKET}
    assert len(routes) > 500
    wrong = []
    for method, template in sorted(routes):
        path = re.sub(r"\{[^}]+\}", "1", template)
        reach = reach_of(method, template)
        assert reach_of(method, path) is reach, path
        expected = (403, front_door.HOME_ONLY) if reach is Reach.HOME else (LET_IN, "")
        if await _ask(guard, app, method, path) != expected:
            wrong.append((method, path))
        broken = await _ask(guard, app, method, f"{path}\n")
        if broken[0] != 403:
            wrong.append((method, f"{path}\\n"))
    assert wrong == []


@pytest.mark.parametrize(
    "path",
    [
        "/API/swap/start",
        "/api/Swap/start",
        "//api/swap/start",
        "/api//swap/start",
        "/api/no-such-thing",
        "/no-such-thing",
    ],
)
async def test_a_write_no_route_takes_stops_at_the_door(app: FastAPI, path: str) -> None:
    assert await _ask(app, app, "POST", path) == (403, front_door.NOT_OPEN)
    # At home the router answers it, as it did.
    assert await _ask(app, app, "POST", path, away=False) == (405, "Method Not Allowed")
