# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute

from sift.kernel.config import get_settings
from sift.kernel.jobs import WorkerPool
from sift.main import create_app
from sift.testing.routes import leaf_routes


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))

    async def _no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", _no_workers)
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


ANSWERS_WITH_NOTHING: dict[tuple[str, str], str] = {}

_WRITES = {"PUT", "POST", "PATCH"}


def _cover_writers(app: FastAPI) -> list[tuple[str, str, APIRoute]]:
    found: list[tuple[str, str, APIRoute]] = []
    for path, route in leaf_routes(app.routes):
        if not isinstance(route, APIRoute):
            continue
        if not (path.endswith("/cover") or path.endswith("/cover-picture")):
            continue
        for method in sorted((route.methods or set()) & _WRITES):
            found.append((method, path, route))
    return found


COVERED = (
    "/api/collections/{collection_id}",
    "/api/people/{person_id}",
    "/api/photo-sets/{photo_set_id}",
    "/api/sites/{site_id}",
    "/api/songs/{song_id}",
    "/api/tags/{tag_id}",
)


def test_the_family_is_all_here(app: FastAPI) -> None:
    found = sorted((method, path) for method, path, _ in _cover_writers(app))
    expected = sorted(
        [("PUT", stem + "/cover") for stem in COVERED]
        + [("POST", stem + "/cover-picture") for stem in COVERED]
    )
    assert found == expected, (
        f"the cover writers are not the family in COVERED, a pick and an upload each: {found}"
    )


def test_every_cover_write_answers_with_the_row(app: FastAPI) -> None:
    silent = [
        (method, path)
        for method, path, route in _cover_writers(app)
        if route.response_model is None and (method, path) not in ANSWERS_WITH_NOTHING
    ]
    assert not silent, (
        f"these routes change a cover and answer with no body: {sorted(silent)}. "
        "Their clients read the new cover off the reply, so a null body is a TypeError in the "
        "browser that reads as 'that could not be used as the cover' over a write that landed. "
        "Declare the entity's own view as the return type, or say here why this one is different."
    )


@pytest.mark.parametrize("suffix", ["/cover", "/cover-picture"])
def test_the_two_ways_in_answer_alike(app: FastAPI, suffix: str) -> None:
    by_entity = {
        path.removesuffix(suffix): route.response_model
        for _method, path, route in _cover_writers(app)
        if path.endswith(suffix)
    }
    other = "/cover-picture" if suffix == "/cover" else "/cover"
    theirs = {
        path.removesuffix(other): route.response_model
        for _method, path, route in _cover_writers(app)
        if path.endswith(other)
    }
    differing = {stem for stem, model in by_entity.items() if theirs.get(stem) is not model}
    assert not differing, (
        f"the two ways to set a cover answer with different shapes for: {sorted(differing)}. "
        "One sheet offers both, and the screen replaces its row with whichever answered."
    )
