# SPDX-License-Identifier: AGPL-3.0-or-later
"""The kinds of file a screen holds itself to narrow every read, and are no filter of a person's."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import QueryParams

from sift.kernel.access import AssetFilter, Role, Viewer
from sift.slices.search.filters import MAX_TERMS, FilterCompiler, filters_in, parse
from sift.slices.search.tests.conftest import World, db_path, share, sign_in, write

KINDS = "video|gif"
ROLES = ["admin", "guest"]


def _compiled(**raw: str) -> AssetFilter:
    compiler = FilterCompiler(SimpleNamespace())  # type: ignore[arg-type]
    return asyncio.run(compiler.constrain(Viewer(id="viewer", role=Role.GUEST), raw))


def _signed_in(client: TestClient, role: str) -> None:
    """Somebody who sees the library: a guest once all of it is shared with them."""
    someone = sign_in(client, role)
    if role == "guest":
        share(client, "global", None, someone)


def _tags(count: int) -> str:
    return "|".join(["beach", *(f"t{at}" for at in range(count - 1))])


@pytest.mark.parametrize("role", ROLES)
def test_every_read_is_held_to_the_kinds(client: TestClient, world: World, role: str) -> None:
    _signed_in(client, role)
    held = {"screen_media": "gif"}
    assert client.get("/api/assets").json()["total"] > 0
    assert client.get("/api/assets", params=held).json()["total"] == 0
    assert client.get("/api/assets/random", params=held).status_code == 404
    columns = client.get("/api/assets/facets/columns", params={**held, "facet": ["media"]}).json()
    assert columns["columns"][0]["values"] == []
    write(
        db_path(client),
        [("UPDATE assets SET media_type = 'gif' WHERE id = ?", (world.beach,))],
    )
    for kinds, found in (("gif", 1), ("video", 2), (KINDS, 3)):
        for order in ("newest", "relevance"):
            asked = {"sort": order, "screen_media": kinds}
            chosen = {"sort": order, "media": kinds}
            wall = client.get("/api/assets", params=asked).json()
            assert wall["total"] == found
            assert wall["items"] == client.get("/api/assets", params=chosen).json()["items"]


@pytest.mark.parametrize("role", ROLES)
def test_the_kinds_take_none_of_the_filters_a_search_holds(
    client: TestClient, world: World, role: str
) -> None:
    _signed_in(client, role)
    tagged = client.get("/api/assets", params={"tags": "beach"}).json()["total"]
    for order in ("newest", "relevance", "random"):
        asked = {"screen_media": KINDS, "sort": order, "tags": _tags(MAX_TERMS)}
        full = client.get("/api/assets", params=asked).json()
        assert full["problems"] == []
        assert full["total"] == tagged > 0
        over = client.get("/api/assets", params={**asked, "tags": _tags(MAX_TERMS + 1)}).json()
        assert [one["kind"] for one in over["problems"]] == ["too_many"]


def test_the_kinds_are_written_as_the_media_filter_is() -> None:
    """The one condition the engine is given, whatever the screen names."""
    chosen = _compiled(media=KINDS, rating="3").predicate()
    held = _compiled(screen_media=KINDS, rating="3").predicate()
    assert held[0].count("a.media_type") == chosen[0].count("a.media_type") == 1
    assert filters_in(parse({"screen_media": "video|gif|image"})) == 0


@pytest.mark.parametrize(
    "raw",
    ["screen_media=sound", "screen_media=video|", "screen_media=video&screen_media=gif"],
)
def test_kinds_that_cannot_be_read_match_nothing(raw: str) -> None:
    assert parse(QueryParams(raw)).where == parse(QueryParams("depth=none")).where
    assert parse(QueryParams(raw)).screen_media == ()


def test_kinds_left_blank_ask_for_nothing() -> None:
    assert parse(QueryParams("screen_media=")) == parse(QueryParams(""))
