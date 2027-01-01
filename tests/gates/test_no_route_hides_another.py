# SPDX-License-Identifier: AGPL-3.0-or-later
"""A route is never declared after one whose pattern already takes its address.

The first match answers, so `/people/merge` under `/people/{person_id}` is a 404 about a person called "merge".
"""

from __future__ import annotations

from collections.abc import Iterable

import pytest

import sift.main
from sift.testing.routes import leaf_routes

pytestmark = pytest.mark.gate


def takes(earlier: str, later: str) -> bool:
    """Whether every address of the later path is answered by the earlier one."""
    theirs, mine = earlier.split("/"), later.split("/")
    if theirs[-1].endswith(":path}"):
        theirs, mine = theirs[:-1], mine[: len(theirs) - 1]
    return len(theirs) == len(mine) and all(
        word.startswith("{") or word == other for word, other in zip(theirs, mine, strict=True)
    )


def hidden(routes: Iterable[tuple[str, frozenset[str]]]) -> list[str]:
    """Every route an earlier one answers for, with the earlier one's path."""
    found: list[str] = []
    before: list[tuple[str, frozenset[str]]] = []
    for path, methods in routes:
        found += [
            f"{path} is answered by {earlier}"
            for earlier, theirs in before
            if methods & theirs and takes(earlier, path)
        ]
        before.append((path, methods))
    return found


def test_no_route_hides_another() -> None:
    routes = [
        (path, frozenset(getattr(route, "methods", None) or ()))
        for path, route in leaf_routes(sift.main.app.routes)
        if path.startswith("/api")
    ]
    assert len(routes) > 500, "the routes were not read"
    assert hidden(routes) == []


def test_a_word_declared_after_a_parameter_is_found() -> None:
    get, put = frozenset({"GET"}), frozenset({"PUT"})
    assert hidden([("/a/{id}", get), ("/a/all", get)]) == ["/a/all is answered by /a/{id}"]
    assert hidden([("/files/{at:path}", get), ("/files/a/b", get)]) == [
        "/files/a/b is answered by /files/{at:path}"
    ]
    assert hidden([("/a/{id}/b", get), ("/a/all/c", get)]) == []
    assert hidden([("/a/all", get), ("/a/{id}", get)]) == []
    assert hidden([("/a/{id}", put), ("/a/all", get)]) == []
    assert hidden([("/a/{id}", get), ("/a/{other}", get)]) == ["/a/{other} is answered by /a/{id}"]
