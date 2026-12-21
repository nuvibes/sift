# SPDX-License-Identifier: AGPL-3.0-or-later
"""What waits is replaced a paced page a turn, and is one whole list to every reader."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import db_writer
from sift.kernel.db import Database
from sift.slices.stash_migration import schema, waiting
from sift.slices.stash_migration.waiting import Waiting, WaitingFile, WaitingStore

pytestmark = pytest.mark.unit


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[WaitingStore]:
    database = Database(tmp_path / "library.sqlite3", readers=1)
    await database.connect()
    async with database.write() as connection:
        await connection.execute("CREATE TABLE users (id TEXT PRIMARY KEY)")
        await schema.initialize(connection, 0)
    try:
        yield WaitingStore(database)
    finally:
        await database.close()


def _rows(run: str, many: int) -> list[Waiting]:
    return [
        Waiting(
            id=f"{run}-{n}",
            kind="scene",
            stash_id=n,
            read_at=0,
            user_id=None,
            label=f"clip {n:03}.mp4",
            package={"fields": {}},
            files=(WaitingFile(path=f"/clips/{n}.mp4"),),
        )
        for n in range(many)
    ]


async def _listed(store: WaitingStore) -> list[str]:
    total, page = await store.page(0, 1000)
    assert total == len(page)
    return [one.id for one in page]


async def test_a_second_run_takes_the_place_of_the_first_whole(store: WaitingStore) -> None:
    await store.replace(_rows("first", 7), {("tag", "old"): {"name": "old"}})
    await store.replace(_rows("second", 5), {("tag", "new"): {"name": "new"}})

    assert await _listed(store) == [f"second-{n}" for n in range(5)]
    assert len(await store.keys()) == 5
    assert await store.entity("tag", "old") is None
    assert await store.entity("tag", "new") == {"name": "new"}
    # Nothing of the first run is kept anywhere.
    left = await store._db.fetch_all("SELECT COUNT(*) AS n FROM stash_waiting")
    files = await store._db.fetch_all("SELECT COUNT(*) AS n FROM stash_waiting_files")
    records = await store._db.fetch_all("SELECT COUNT(*) AS n FROM stash_waiting_entities")
    assert [left[0]["n"], files[0]["n"], records[0]["n"]] == [5, 5, 1]


async def test_a_run_stopped_part_way_leaves_the_list_before_it_whole(
    store: WaitingStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await store.replace(_rows("first", 7), {("tag", "old"): {"name": "old"}})
    monkeypatch.setattr(waiting, "PRESS_FIRST_PAGE", 2)
    real = store._write_rows
    pages: list[int] = []

    async def stops_on_the_second(run: int, page: Any, pacer: Any) -> None:
        if pages:
            raise RuntimeError("stopped")
        pages.append(len(page))
        await real(run, page, pacer)

    monkeypatch.setattr(store, "_write_rows", stops_on_the_second)
    with pytest.raises(RuntimeError):
        await store.replace(_rows("second", 5), {})

    # One page landed, and it was not the run whole.
    assert len(pages) == 1 and pages[0] < 5
    assert await _listed(store) == [f"first-{n}" for n in range(7)]
    assert await store.entity("tag", "old") == {"name": "old"}
    assert await store.rows(["second-0"]) == []
    # The page's own read, before its rows are read whole, holds none of the stopped run.
    assert len(await store._db.fetch_all(waiting._PAGE, (1000, 0))) == 7
    # The next run drops what the stopped one left and is the list alone.
    monkeypatch.setattr(store, "_write_rows", real)
    await store.replace(_rows("third", 3), {})
    assert await _listed(store) == [f"third-{n}" for n in range(3)]
    left = await store._db.fetch_all("SELECT COUNT(*) AS n FROM stash_waiting")
    assert left[0]["n"] == 3


async def test_a_run_is_written_a_page_a_turn_sized_by_the_turn_before(
    store: WaitingStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[Any] = []
    slept: list[float] = []

    class Pacer:
        def __init__(self, first: int, *, most: int) -> None:
            self.size, self.pause = 3, 0.5
            self.told: list[Any] = [(first, most)]
            made.append(self)

        def held(self, held_ms: float) -> None:
            self.told.append(held_ms)

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(waiting, "PagePacer", Pacer)
    monkeypatch.setattr(waiting, "sleep", sleep)
    real = store._write_rows
    pages: list[int] = []

    async def counted(run: int, page: Any, pacer: Any) -> None:
        pages.append(len(page))
        await real(run, page, pacer)

    monkeypatch.setattr(store, "_write_rows", counted)

    await store.replace(_rows("first", 7), {})

    (pacer,) = made
    assert pacer.told[0] == (db_writer.PRESS_FIRST_PAGE, waiting.WAITING_PER_WRITE)
    assert pages == [3, 3, 1]
    # A turn that drops what another run left before, three of rows, one that drops after.
    assert len(pacer.told) == 1 + 1 + 3 + 1 and all(held > 0 for held in pacer.told[1:])
    assert slept == [0.5] * 5
