# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI

from sift.kernel.config import get_settings
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.main import create_app

pytestmark = [pytest.mark.gate]

NOT_A_PAGE: dict[tuple[str, str], str] = {
    ("GET", "/api/ledger/{event_id}/files"): (
        "the screen does not size this page: a line's 'Show each' sends only an offset, and the "
        "page is the server's fixed `PRESS_FILES_PAGE`, the same one the three page histories' "
        "`/history/{event_id}/files` use with no `limit` at all. `limit` here may only ask for "
        "fewer, and no client request carries it"
    ),
}


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


def _limit_ceilings(app: FastAPI) -> dict[tuple[str, str], int | None]:
    found: dict[tuple[str, str], int | None] = {}
    for path, operations in app.openapi()["paths"].items():
        for method, operation in operations.items():
            for parameter in operation.get("parameters", []):
                if parameter.get("name") != "limit" or parameter.get("in") != "query":
                    continue
                schema = parameter.get("schema", {})
                branches = schema.get("anyOf", [schema])
                ceiling = next(
                    (branch.get("maximum") for branch in branches if "maximum" in branch), None
                )
                found[(method.upper(), path)] = ceiling
    return found


def test_every_paged_route_accepts_the_page_the_client_asks_for(app: FastAPI) -> None:
    wrong = {
        route: ceiling
        for route, ceiling in _limit_ceilings(app).items()
        if route not in NOT_A_PAGE and ceiling != MAX_PAGE_SIZE
    }

    assert not wrong, (
        "These routes cap `limit` somewhere other than MAX_PAGE_SIZE, so a screen big enough to\n"
        "want a larger page has every one of its requests refused as malformed, and the screen\n"
        "reports that as the thing being missing. Raise the ceiling, or name the route in\n"
        "NOT_A_PAGE with the reason its limit is not a page:\n"
        + "\n".join(
            f"  {method} {path}: {ceiling if ceiling is not None else 'NO CEILING AT ALL'}"
            for (method, path), ceiling in sorted(wrong.items())
        )
    )


def test_nothing_is_excused_that_is_not_there(app: FastAPI) -> None:
    stale = sorted(set(NOT_A_PAGE) - set(_limit_ceilings(app)))

    assert not stale, (
        "These are excused in NOT_A_PAGE and no longer take a `limit` query parameter. Remove\n"
        "them, or the list becomes a description of a server that no longer exists:\n"
        + "\n".join(f"  {method} {path}" for method, path in stale)
    )
