# SPDX-License-Identifier: AGPL-3.0-or-later
"""The file wall's PMV creator column: a file is `yes` when somebody on it makes PMVs, every other
file `no`, each row selecting exactly what `pmv:` returns; a guest counts only their own files."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.kernel.ids import new_id
from sift.slices.browse.tests.conftest import Library, db_path, share, sign_in, write

pytestmark = pytest.mark.integration


def _column(client: TestClient) -> dict[str, int]:
    answer = client.get("/api/assets/facets", params={"facet": "pmv"})
    assert answer.status_code == 200, answer.text
    return {row["value"]: row["count"] for row in answer.json()["values"]}


def _reachable(client: TestClient, q: str) -> int:
    answer = client.get("/api/assets", params={"limit": "200", "q": q})
    assert answer.status_code == 200, answer.text
    return int(answer.json()["total"])


def _on(client: TestClient, asset_id: str, name: str, *, creator: bool) -> None:
    person = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO people (id, name, created_at, pmv_creator) VALUES (?, ?, 0, ?)",
                (person, name, int(creator)),
            ),
            ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (asset_id, person)),
        ],
    )


def test_pmv_creator_counts_what_the_filter_returns(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    _on(client, library.private, "Marlo Venn", creator=True)
    _on(client, library.shared, "Ivy Sarn", creator=False)

    assert _column(client) == {"yes": 1, "no": 1}
    assert _reachable(client, "pmv:yes") == 1
    assert _reachable(client, "pmv:no") == 1

    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    share(client, library.shared, guest)
    sign_in(client, "guest")
    # The creator is only on a file this guest may not open: neither counted nor found.
    assert _column(client) == {"no": 1}
    assert _reachable(client, "pmv:yes") == 0
