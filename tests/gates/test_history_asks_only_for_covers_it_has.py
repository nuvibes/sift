# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every History a route sends carries its "Show each" covers (`CoveredEvent`), so a chip asks for
a picture only where there is one. A route that sends the bare `HistoryEvent` has chips that ask
blind, and a person or tag with no cover answers each of them with a 404."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from pydantic import TypeAdapter

from sift.testing.authz import booted
from tests.gates.test_authz_matrix import _leaf_routes

pytestmark = [pytest.mark.gate, pytest.mark.unit]


def _sends(route: APIRoute) -> set[str]:
    """The names of every model the route's answer is made of."""
    if route.response_model is None:
        return set()
    schema = TypeAdapter(route.response_model).json_schema(mode="serialization")
    return set(schema.get("$defs", {})) | {str(schema.get("title", ""))}


def test_no_route_sends_a_history_without_its_covers(tmp_path: Path) -> None:
    with booted(tmp_path) as client:
        routes = [
            one for _path, one in _leaf_routes(client.app.routes) if isinstance(one, APIRoute)
        ]
    bare = sorted(one.path for one in routes if "HistoryEvent" in _sends(one))
    covered = [one.path for one in routes if "CoveredEvent" in _sends(one)]
    assert bare == []
    # A person's, a tag's, a Site's, a collection's, a Photo Set's, a song's and a file's.
    assert len(covered) >= 7
