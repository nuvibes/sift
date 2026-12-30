# SPDX-License-Identifier: AGPL-3.0-or-later
"""A search holds so many filters; one with more is refused by name on every read that takes it.

An empty page without the reason would read as a library that holds no such file.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.datastructures import QueryParams

from sift.kernel import wiring
from sift.kernel.access import Role, Viewer
from sift.slices import search
from sift.slices.search.filter_fields import Problem
from sift.slices.search.filters import (
    MAX_TERMS,
    MAX_VALUE,
    FilterCompiler,
    Query,
    filters_in,
    parse,
    problems_in,
)
from sift.slices.search.tests.conftest import World, sign_in

FILED = "01HX00000000000000000000{:02}~manual~2026-01-01"

REASON = (
    f"This search has more than {MAX_TERMS} filters, the most a search can hold,"
    " so remove some filters to search again."
)


def _some(count: int) -> list[str]:
    return [f"t{at}" for at in range(count)]


def _problems(asked: Query) -> list[Problem]:
    return problems_in(asked, now=0)


def _over(count: int) -> dict[str, dict[str, object]]:
    names = _some(count)
    half = count // 2
    return {
        "any of one column": {"tags": "|".join(names)},
        "all of one column": {"tags": ",".join(names)},
        "none of one column": {"tags": "-" + "|".join(names)},
        "one column many times": {"people": names},
        "across columns": {"tags": "|".join(names[:half]), "people": "|".join(names[half:])},
        "typed": {"q": " ".join(f"tags:{one}" for one in names)},
        "typed any of": {"q": "tags:" + "|".join(names)},
        "typed and chosen": {
            "q": "sunset " + " ".join(f"tags:{one}" for one in names[:half]),
            "sites": "|".join(names[half:]),
        },
        "a file's Similarity and the rest": {
            "like": "01HX0000000000000000000001",
            "tags": "|".join(names[1:]),
        },
    }


KINDS = list(_over(2))
ROLES = ["admin", "guest"]


def _named(problems: list[dict[str, str]]) -> None:
    assert problems == [{"field": "", "value": "", "reason": REASON, "kind": "too_many"}]


@pytest.mark.parametrize("role", ROLES)
def test_every_read_names_a_search_past_the_most(
    client: TestClient, world: World, role: str
) -> None:
    sign_in(client, "admin")
    made = client.post("/api/collections", json={"name": "Harbour"}).json()["id"]
    sign_in(client, role)
    for kind, params in _over(MAX_TERMS + 1).items():
        wall = client.get("/api/assets", params=params).json()
        assert (wall["total"], wall["items"]) == (0, []), kind
        _named(wall["problems"])
        closest = client.get("/api/assets", params={**params, "sort": "relevance"}).json()
        _named(closest["problems"])
        one = client.get("/api/assets/facets", params={**params, "facet": "media"}).json()
        _named(one["problems"])
        columns = client.get(
            "/api/assets/facets/columns", params={**params, "facet": ["media", "rating"]}
        ).json()
        assert columns["most_filters"] == MAX_TERMS
        for column in columns["columns"]:
            _named(column["problems"])
        _named(client.get("/api/loops", params=params).json()["problems"])
        if role == "admin":
            _named(client.get(f"/api/collections/{made}/items", params=params).json()["problems"])
        drawn = client.get("/api/assets/random", params=params)
        assert (drawn.status_code, drawn.json()["detail"]) == (422, REASON), kind


#: What each page of files is, as the filter it asks its own files with.
PAGES: dict[str, Callable[[World], dict[str, str]]] = {
    "Favorites": lambda world: {"fav": "yes"},
    "Loops": lambda world: {"loops": "any"},
    "a person": lambda world: {"people": world.person},
    "a Site": lambda world: {"sites": world.site},
    "a tag": lambda world: {"tags": world.tag_beach},
    "a Photo Set": lambda world: {"photo_sets": world.photo_set, "photo_set": world.photo_set},
}


@pytest.mark.parametrize("page", PAGES)
def test_a_pages_own_filter_is_beside_the_most_a_person_may_choose(
    client: TestClient, world: World, page: str
) -> None:
    sign_in(client, "admin")
    its = PAGES[page](world)
    name = next(iter(its))
    own = {**its, "own": name}
    typed = name if name in ("people", "sites") else "tags"
    # One column filled, and typed words, of the page's own field where that takes a name.
    for chosen in (
        {"in": "|".join(_some(MAX_TERMS))},
        {"q": " ".join(f"{typed}:{one}" for one in _some(MAX_TERMS))},
    ):
        [column] = chosen
        params = {**own, **chosen}
        assert client.get("/api/assets", params=params).json()["problems"] == [], column
        columns = client.get("/api/assets/facets/columns", params={**params, "facet": ["media"]})
        assert columns.json()["most_filters"] == MAX_TERMS
        assert columns.json()["columns"][0]["problems"] == []
        more = {**params, "songs": "x"}
        _named(client.get("/api/assets", params=more).json()["problems"])
        _named(
            client.get("/api/assets/facets", params={**more, "facet": "media"}).json()["problems"]
        )
        # Unsaid, the page's own is one of them.
        _named(client.get("/api/assets", params={**its, **chosen}).json()["problems"])


@pytest.mark.parametrize(
    ("asked", "counted"),
    [
        ("tags=a&own=tags", 0),
        ("tags=a&tags=b&own=tags", 1),
        ("tags=a|b&own=tags", 2),
        ("tags=a&own=people", 1),
        ("tags=a&own=beach", 1),
        ("q=tags:a&own=tags", 1),
        ("tags=a&people=b&own=tags&own=people", 1),
    ],
)
def test_one_filter_at_the_most_is_a_pages_own(asked: str, counted: int) -> None:
    assert filters_in(parse(QueryParams(asked))) == counted


@pytest.mark.parametrize("role", ROLES)
def test_a_search_that_holds_the_most_is_run(client: TestClient, world: World, role: str) -> None:
    sign_in(client, role)
    for kind, params in _over(MAX_TERMS).items():
        wall = client.get("/api/assets", params=params)
        assert wall.status_code == 200, kind
        assert [one["kind"] for one in wall.json()["problems"] if one["kind"] == "too_many"] == []
    held = {"tags": "|".join(["beach", *_some(MAX_TERMS - 1)]), "q": "clip"}
    assert client.get("/api/assets", params=held).json()["problems"] == []
    sign_in(client, "admin")
    assert client.get("/api/assets", params={"tags": held["tags"]}).json()["total"] > 0


@pytest.mark.parametrize("kind", KINDS)
def test_the_count_stops_at_the_most_whichever_way_it_is_asked(kind: str) -> None:
    held = parse(QueryParams(_flat(_over(MAX_TERMS)[kind])))
    past = parse(QueryParams(_flat(_over(MAX_TERMS + 1)[kind])))
    assert (filters_in(held), _problems(held)) == (MAX_TERMS, [])
    assert filters_in(past) == MAX_TERMS + 1
    assert [(one.reason, one.kind) for one in _problems(past)] == [(REASON, "too_many")]


def _flat(params: dict[str, object]) -> list[tuple[str, str]]:
    return [
        (name, str(one))
        for name, value in params.items()
        for one in (value if isinstance(value, list) else [value])
    ]


def test_history_lines_count_once_each_and_are_refused_past_the_most() -> None:
    lines = [("filed", FILED.format(at)) for at in range(MAX_TERMS + 1)]
    assert filters_in(parse(QueryParams(lines))) == MAX_TERMS + 1
    assert _problems(parse(QueryParams(lines)))[0].kind == "too_many"


def test_an_over_long_choice_beside_another_is_never_dropped() -> None:
    """Read without it, the search would answer for a filter the person did not type."""
    asked = parse(QueryParams({"q": "media:video OR tags:" + "|".join(_some(MAX_TERMS + 1))}))
    assert asked.cut_off
    assert _problems(asked)[0].kind == "too_many"


def test_a_value_too_long_to_read_is_named() -> None:
    problems = _problems(parse(QueryParams({"tags": "a" * 201})))
    assert [(one.field, one.kind) for one in problems] == [("tags", "value")]
    assert problems[0].reason == "the value is longer than 200 characters"


@pytest.mark.parametrize("role", ROLES)
def test_reading_the_typed_words_counts_their_filters(
    client: TestClient, world: World, role: str
) -> None:
    sign_in(client, role)
    few = client.get("/api/search/parse", params={"q": "sunset tags:beach|city"}).json()
    assert (few["filters"], few["text"]) == (2, "sunset")
    typed = str(_over(MAX_TERMS + 1)["typed"]["q"])
    many = client.get("/api/search/parse", params={"q": typed}).json()
    assert (many["filters"], many["clauses"], many["text"]) == (MAX_TERMS + 1, [], typed)
    _named(many["problems"])


def _kept_before_the_limit(client: TestClient, viewer: Viewer, name: str, query: str) -> None:
    """A saved filter as a release with no limit left it."""
    service = wiring.part_of_app(cast(FastAPI, client.app), search.SERVICE)
    client.portal.call(service.save_search, viewer, name, query)  # type: ignore[union-attr]


def test_a_filter_past_the_most_is_refused_where_it_is_saved(
    client: TestClient, world: World
) -> None:
    sign_in(client, "admin")

    def saved(name: str, tags: str) -> tuple[int, str]:
        kept = {"name": name, "kind": "asset", "query": f"tags={tags}"}
        answer = client.post("/api/search/saved", json=kept)
        return answer.status_code, answer.text

    assert saved("Few", "|".join(_some(MAX_TERMS)))[0] == 204
    code, said = saved("Many", "|".join(_some(MAX_TERMS + 1)))
    assert (code, f"at most {MAX_TERMS} filters" in said) == (422, True)
    code, said = saved("Long", "a" * (MAX_VALUE + 1))
    assert (code, f"at most {MAX_VALUE} characters" in said) == (422, True)
    assert [one["name"] for one in client.get("/api/search/saved").json()["items"]] == ["Few"]


def test_a_saved_filter_past_the_most_is_kept_when_a_thing_it_names_goes(
    client: TestClient, world: World
) -> None:
    admin = Viewer(id=sign_in(client, "admin"), role=Role.ADMIN)
    _kept_before_the_limit(client, admin, "Many", "tags=" + "|".join(["beach", *_some(MAX_TERMS)]))
    assert client.delete(f"/api/tags/{world.tag_beach}").status_code == 204
    assert [one["name"] for one in client.get("/api/search/saved").json()["items"]] == ["Many"]


def test_no_model_ranks_a_search_that_is_refused() -> None:
    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("a refused search was ranked")

    engine = SimpleNamespace(lookalikes=refuse, search=refuse)
    compiler = FilterCompiler(SimpleNamespace(), semantic=engine)  # type: ignore[arg-type]
    params = QueryParams(_flat(_over(MAX_TERMS + 1)["a file's Similarity and the rest"]))
    narrowed = asyncio.run(
        compiler.narrow(Viewer(id="viewer", role=Role.GUEST), params, by_meaning=True, need=10)
    )
    assert [tuple(one) for one in narrowed.problems] == [("", "", REASON, "too_many")]


def test_a_saved_search_past_the_most_is_named_to_its_user_alone(
    client: TestClient, world: World
) -> None:
    admin = Viewer(id=sign_in(client, "admin"), role=Role.ADMIN)
    for name, query in (
        ("Many", "tags=" + "|".join(_some(MAX_TERMS + 1))),
        ("Few", "tags=" + "|".join(_some(MAX_TERMS))),
        ("Long", "tags=" + "a" * (MAX_VALUE + 1)),
    ):
        _kept_before_the_limit(client, admin, name, query)
    ids = {one["name"]: one["id"] for one in client.get("/api/search/saved").json()["items"]}
    service = wiring.part_of_app(cast(FastAPI, client.app), search.SERVICE)

    def asked(viewer: Viewer, saved_id: str) -> tuple[str, str, int] | None:
        return client.portal.call(service.past_the_most, viewer, saved_id)  # type: ignore[union-attr]

    assert asked(admin, ids["Many"]) == ("Many", "filters", MAX_TERMS)
    assert asked(admin, ids["Long"]) == ("Long", "value", MAX_VALUE)
    assert asked(admin, ids["Few"]) is None
    # Another user with one past the most of their own is not answered for this one.
    guest = Viewer(id=sign_in(client, "guest"), role=Role.GUEST)
    _kept_before_the_limit(client, guest, "Theirs", "tags=" + "|".join(_some(MAX_TERMS + 1)))
    assert asked(guest, ids["Many"]) is None
