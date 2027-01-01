# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.db import Database
from sift.kernel.db_hooks import BeforeCommit

pytestmark = pytest.mark.integration

FIRST = "SELECT 1 FROM first_owed"
SECOND = "SELECT 1 FROM second_owed WHERE ready = 1"


class Done:
    def __init__(self) -> None:
        self.worked: list[str] = []
        self.let_go: list[str] = []

    def last(self, name: str, waits: str) -> BeforeCommit:
        async def work(_connection: Any) -> None:
            self.worked.append(name)

        return BeforeCommit(work, waits, lambda: self.let_go.append(name))


@pytest.fixture
def done() -> Done:
    return Done()


@pytest.fixture
async def database(
    tmp_path: Path, done: Done, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Database]:
    monkeypatch.setattr("sift.kernel.db._BEFORE_COMMIT", [])
    made = Database(tmp_path / "asks.sqlite3", readers=1)
    await made.connect()
    await made.execute("CREATE TABLE first_owed (id INTEGER)")
    await made.execute("CREATE TABLE second_owed (ready INTEGER)")
    await made.execute("CREATE TABLE notes (body TEXT)")
    lasts = [done.last("first", FIRST), done.last("second", SECOND)]
    monkeypatch.setattr("sift.kernel.db._BEFORE_COMMIT", lasts)
    yield made
    await made.close()


async def test_a_write_that_leaves_nothing_waiting_asks_one_question(
    database: Database, done: Done
) -> None:
    async with database.write() as connection:
        asked: list[str] = []
        await connection.set_trace_callback(asked.append)
        await connection.execute("INSERT INTO notes VALUES ('one')")
    await database._require_writer().set_trace_callback(None)  # type: ignore[arg-type]

    assert done.worked == []
    assert done.let_go == ["first", "second"]
    assert [one for one in asked if "_owed" in one] == [
        f"SELECT 1 WHERE EXISTS ({FIRST}) OR EXISTS ({SECOND})"
    ]


@pytest.mark.parametrize(
    "leaves", ["INSERT INTO first_owed VALUES (1)", "INSERT INTO second_owed VALUES (1)"]
)
async def test_a_write_that_leaves_something_waiting_does_all_of_the_work_in_turn(
    database: Database, done: Done, leaves: str
) -> None:
    await database.execute(leaves)

    assert done.worked == ["first", "second"]
    assert done.let_go == []


async def test_a_database_without_one_of_the_tables_does_all_of_the_work(
    database: Database, done: Done
) -> None:
    await database.execute("DROP TABLE second_owed")

    assert done.worked == ["first", "second"]
    assert await database.fetch_all("SELECT 1 FROM first_owed") == []


async def test_a_write_with_no_work_registered_asks_nothing(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sift.kernel.db._BEFORE_COMMIT", [])
    await database.execute("DROP TABLE first_owed")
    await database.execute("INSERT INTO notes VALUES ('two')")

    assert len(await database.fetch_all("SELECT body FROM notes")) == 1
