# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every route allowed a body past the JSON cap is one that reads a form, and every route that reads
a form is listed with the most it takes, so a large body is never let in by a header's say-so."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi import params as fastapi_params
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from sift.kernel import body_cap
from sift.kernel.config import get_settings
from sift.kernel.covers import COVER_PICTURE_MAX_BYTES
from sift.kernel.jobs import WorkerPool
from sift.main import create_app
from sift.slices.auth import require_admin
from sift.slices.faces import folder_import
from sift.slices.insights import video
from tests.gates.test_authz_matrix import _leaf_routes

pytestmark = pytest.mark.unit

#: Every route allowed more than `MAX_BODY_BYTES`, and the most each takes. A change here is a
#: change to what a signed-in caller may make Sift read.
ALLOWED_MORE = {
    ("POST", "/api/backup/restore"): body_cap.LARGE_FILE,
    ("POST", "/api/libraries/import"): body_cap.LARGE_FILE,
    ("POST", "/api/capture/import/file"): body_cap.LARGE_FILE,
    ("POST", "/api/capture/import/clipboard"): body_cap.LARGE_FILE,
    ("POST", "/api/faces/packs/import"): body_cap.FACE_PACK,
    ("POST", "/api/faces/references/folder"): body_cap.FACE_FOLDER,
    ("POST", "/api/insights/recaps/{recap_id}/video"): body_cap.RECAP_FRAMES,
    ("POST", "/api/collections/{collection_id}/cover-picture"): body_cap.COVER,
    ("POST", "/api/people/{person_id}/cover-picture"): body_cap.COVER,
    ("POST", "/api/sites/{site_id}/cover-picture"): body_cap.COVER,
    ("POST", "/api/photo-sets/{photo_set_id}/cover-picture"): body_cap.COVER,
    ("POST", "/api/songs/{song_id}/cover-picture"): body_cap.COVER,
    ("POST", "/api/tags/{tag_id}/cover-picture"): body_cap.COVER,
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


def _reads_a_form(route: APIRoute) -> bool:
    declared = any(
        isinstance(one.field_info, fastapi_params.Form) for one in route.dependant.body_params
    )
    described = (route.openapi_extra or {}).get("requestBody", {}).get("content", {})
    return declared or "multipart/form-data" in described


def _form_routes(app: FastAPI) -> set[tuple[str, str]]:
    return {
        (method, path)
        for path, route in _leaf_routes(app.routes)
        if isinstance(route, APIRoute) and _reads_a_form(route)
        for method in route.methods or ()
    }


def test_the_routes_allowed_a_large_body_are_these() -> None:
    assert {(one.method, one.path): one.most for one in body_cap.UPLOADS} == ALLOWED_MORE


def test_every_route_allowed_a_large_body_reads_a_form_and_every_form_is_allowed_one(
    app: FastAPI,
) -> None:
    assert _form_routes(app) == set(ALLOWED_MORE)


def test_a_large_body_is_a_guests_only_where_the_route_is(app: FastAPI) -> None:
    """The body is on disk before a route refuses its caller, so the cap has to know who it is for."""

    def admins_only(dependant: Dependant) -> bool:
        return dependant.call is require_admin or any(map(admins_only, dependant.dependencies))

    open_to_guests = {
        path
        for path, route in _leaf_routes(app.routes)
        if isinstance(route, APIRoute) and _reads_a_form(route) and not admins_only(route.dependant)
    }
    assert {one.path for one in body_cap.UPLOADS if one.guests} == open_to_guests


def test_each_cap_is_what_its_feature_reads() -> None:
    assert body_cap.COVER == COVER_PICTURE_MAX_BYTES + body_cap.FORM_ROOM
    assert body_cap.RECAP_FRAMES == video.MOST_BYTES + body_cap.FORM_ROOM
    assert body_cap.FACE_FOLDER >= folder_import.MAX_FOLDER_BYTES + (
        folder_import.MAX_FOLDER_FILES * 1024
    )
