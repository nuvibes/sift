# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from sift.kernel.db import StatementRun, statement_budget
from sift.slices.search.tests.conftest import World, db_path, sign_in, write

pytestmark = [pytest.mark.integration]

_SLACK_STEPS = 60

_TOTALS_STEPS_A_FILE = 50


@pytest.fixture
def hearing() -> Iterator[list[StatementRun]]:
    heard: list[StatementRun] = []
    statement_budget().heard = heard
    try:
        yield heard
    finally:
        statement_budget().heard = None


def _context(run: StatementRun) -> bool:
    return run.name.startswith(("auth.", "settings.")) or "cache_stamp FROM users" in run.sql


def _rename(
    client: TestClient, heard: list[StatementRun], person: str, name: str
) -> list[StatementRun]:
    assert client.put(f"/api/people/{person}", json={"name": f"{name} first"}).status_code == 200
    heard.clear()
    assert client.put(f"/api/people/{person}", json={"name": name}).status_code == 200
    return [run for run in heard if not _context(run)]


def test_a_rename_costs_the_same_on_three_files_as_on_one_and_never_writes_the_index(
    hearing: list[StatementRun], client: TestClient, world: World
) -> None:
    sign_in(client)
    _rename(client, hearing, world.person, "Warm up")
    on_one = _rename(client, hearing, world.person, "Bryn Calloway")
    write(
        db_path(client),
        [
            (
                "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
                (world.walk, world.person),
            ),
            (
                "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
                (world.private, world.person),
            ),
        ],
    )
    on_three = _rename(client, hearing, world.person, "Cassia Lynn")

    for run in on_one + on_three:
        assert "assets_fts" not in run.sql, f"the rename rewrote the search index: {run.name}"
    assert len(on_three) == len(on_one), "the rename's statements grew with its files"
    one, three = sum(run.steps for run in on_one), sum(run.steps for run in on_three)
    allowed = _SLACK_STEPS + 2 * _TOTALS_STEPS_A_FILE
    assert three - one <= allowed, f"the rename's work grew with its files: {one} to {three}"
