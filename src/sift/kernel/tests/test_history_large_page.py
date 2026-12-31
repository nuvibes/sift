# SPDX-License-Identifier: AGPL-3.0-or-later
"""App History answers its largest page however many things its lines name: more than one statement
can bind."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.http import SESSION_COOKIE_NAME
from sift.kernel.jobs.worker_pool import WorkerPool
from sift.main import create_app
from sift.testing.auth import establish_session
from sift.testing.library import write_rows

pytestmark = pytest.mark.integration

LINES = 200
#: The files of the one press on many, and of each other line; together over the 32,766 SQLite binds.
MANY, EACH = 7_000, 140


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()

    async def _no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", _no_workers)
    with TestClient(create_app()) as running:
        yield running
    get_settings.cache_clear()


@pytest.mark.parametrize("named", [True, False], ids=["named then", "named now"])
def test_the_largest_page_is_answered_with_more_files_than_a_statement_binds(
    client: TestClient, named: bool
) -> None:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    user, token, _csrf = establish_session(
        db_path, role="admin", username="keeper", password="Pier-Test-Passw0rd!"
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    write_rows(
        db_path,
        [
            ("DELETE FROM workbench_decisions", ()),
            # Each line is of its own tag and an hour from the next, so none folds with another.
            (
                "WITH RECURSIVE n(i) AS (SELECT 0 UNION ALL SELECT i + 1 FROM n WHERE i + 1 < ?)"
                " INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, actor_kind, object_kind, object_id)"
                " SELECT printf('01HX%022d', i), 'ledger', '', '', '{}', 1000000 + i * 3600,"
                " 'linked', 'user', 'tag', printf('t%d', i)"
                " FROM n",
                (LINES,),
            ),
            (
                "WITH RECURSIVE n(i) AS (SELECT 0 UNION ALL SELECT i + 1 FROM n WHERE i + 1 < ?)"
                " INSERT INTO assets (id, identity, media_type, title, added_at)"
                " SELECT printf('a%05d', i), printf('digest-%d', i), 'image',"
                " printf('Pier %d', i), 0 FROM n",
                (MANY,),
            ),
            # Each is in a place: one in none is told of as a file that went.
            ("DELETE FROM placeless_assets", ()),
            (
                "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed)"
                " SELECT ?, id, 0 FROM assets",
                (user,),
            ),
            (
                "WITH RECURSIVE n(i) AS (SELECT 0 UNION ALL SELECT i + 1 FROM n WHERE i + 1 < ?)"
                " INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
                " SELECT printf('01HX%022d', CASE WHEN i < ? THEN 0 ELSE 1 + (i - ?) / ? END),"
                " 'asset', printf('a%05d', i), CASE WHEN ? THEN printf('Pier %d', i) END"
                " FROM n",
                (MANY + (LINES - 1) * EACH, MANY, MANY, EACH, named),
            ),
        ],
    )

    answer = client.get(f"/api/ledger?limit={LINES}")

    assert answer.status_code == 200, answer.text
    items = answer.json()["items"]
    assert len(items) == LINES
    # The oldest line's files are still there, so each is linked by its name.
    said = [one for one in items[-1]["pieces"] if one["kind"] == "asset"]
    said += [rest for one in items[-1]["pieces"] for rest in one["rest"]]
    assert said[0]["text"].startswith("Pier ")
    assert said[0]["href"] and not said[0]["gone"]
