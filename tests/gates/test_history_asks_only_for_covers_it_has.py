# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from pydantic import TypeAdapter

from sift.testing.authz import booted
from sift.testing.routes import leaf_routes

pytestmark = [pytest.mark.gate, pytest.mark.unit]


def _sends(route: APIRoute) -> set[str]:
    if route.response_model is None:
        return set()
    schema = TypeAdapter(route.response_model).json_schema(mode="serialization")
    return set(schema.get("$defs", {})) | {str(schema.get("title", ""))}


def test_no_route_sends_a_history_without_its_covers(tmp_path: Path) -> None:
    with booted(tmp_path) as client:
        routes = [one for _path, one in leaf_routes(client.app.routes) if isinstance(one, APIRoute)]
    bare = sorted(one.path for one in routes if "HistoryEvent" in _sends(one))
    covered = [one.path for one in routes if "CoveredEvent" in _sends(one)]
    assert bare == []
    assert len(covered) >= 7
