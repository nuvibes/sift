# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every write that can reach the code deleting or moving files on disk asks for the password from
outside, or is refused there, so a session taken away from home cannot empty the library. A route
is found by what it is handed, not by its path, so a new one is held the day it is mounted."""

from __future__ import annotations

import ast
import inspect
import textwrap
import typing
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from sift.kernel.config import get_settings
from sift.kernel.front_door import SAFE_METHODS, Reach, reach_of
from sift.kernel.jobs import WorkerPool
from sift.main import create_app
from sift.slices.dedup import DedupService, ExtraCopies
from sift.slices.delete import Deleter
from sift.slices.organize import Organizer
from tests.gates.test_authz_matrix import _leaf_routes

pytestmark = pytest.mark.unit

#: What deletes or moves a file on disk, as a route is handed it.
REMOVERS = (Deleter, Organizer, DedupService, ExtraCopies)

#: Writes handed one of those that never delete or move a file, and why.
REACHES_NO_FILE: dict[tuple[str, str], str] = {
    ("POST", "/api/assets/delete/check"): "says what a delete would remove; removes nothing",
    ("POST", "/api/organize/rename/preview"): "says what a rename would be; renames nothing",
    ("POST", "/api/dedup/groups/dismiss"): "marks a group as not duplicates",
    ("POST", "/api/dedup/carry/all"): "copies tags and marks between the files of a group",
}


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    """The real application, for its route table only."""
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))

    async def _no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", _no_workers)
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


def _returns(call: object) -> object:
    try:
        return typing.get_type_hints(call).get("return")
    except (NameError, TypeError):
        return None


def _handed(dependant: Dependant) -> Iterator[object]:
    """What a route is handed through its dependencies."""
    for one in dependant.dependencies:
        if one.call is not None:
            yield _returns(one.call)
        yield from _handed(one)


def _fetched(endpoint: Callable[..., object]) -> Iterator[object]:
    """What a route fetches for itself, by calling a function of its own module."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(endpoint)))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            found = endpoint.__globals__.get(node.func.id)
            if inspect.isfunction(found):
                yield _returns(found)


def _removing_writes(app: FastAPI) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for path, route in _leaf_routes(app.routes):
        if not isinstance(route, APIRoute):
            continue
        handed = {*_handed(route.dependant), *_fetched(route.endpoint)}
        if not any(kind in handed for kind in REMOVERS):
            continue
        found |= {(method, path) for method in route.methods or () if method not in SAFE_METHODS}
    return found


def test_every_write_that_can_remove_or_move_a_file_asks_from_outside(app: FastAPI) -> None:
    removing = _removing_writes(app)
    # The walk finds the routes it was written for, so a change in how they are handed their
    # service cannot empty it.
    assert {
        ("DELETE", "/api/assets/{asset_id}"),
        ("DELETE", "/api/folders/{folder_id}"),
        ("POST", "/api/dedup/groups/confirm"),
        ("POST", "/api/assets/{asset_id}/rename"),
        ("POST", "/api/assets/move"),
        ("POST", "/api/reclaim/{asset_id}/release"),
        ("POST", "/api/reclaim/automatic"),
    } <= removing
    open_ = {
        (method, path)
        for method, path in removing - set(REACHES_NO_FILE)
        if reach_of(method, path) not in (Reach.ASKS, Reach.HOME)
    }
    assert open_ == set()


def test_every_write_said_to_reach_no_file_is_still_one_that_could(app: FastAPI) -> None:
    assert set(REACHES_NO_FILE) <= _removing_writes(app)
