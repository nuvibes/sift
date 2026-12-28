# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who made a file (`created`) asks the swaps' own decisions once, not every decision of every
file, and lists the files Sift made rather than testing every file: a library whose files carry four
times the decisions costs the column almost nothing more, and one with more files nothing."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, cast

import pytest

import sift.slices.download.schema
import sift.slices.media_edit.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access.constraints import NO_FILTER, AssetFilter, Where
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_access_marked_columns import _library
from sift.testing.fixtures import Actors, plain_files
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

_DECISION = (
    "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
    " actor_kind, actor_id) VALUES (?, 'ledger', '', '', '{}', 0, ?, 'sift', ?)"
)
_SUBJECT = (
    "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id) VALUES (?, 'asset', ?)"
)


async def _decide(temp_db: Database, files: list[str], each: int, *, swapped: str = "") -> None:
    """`each` decisions on every file that are not a swap's; one swap on `swapped`."""
    async with temp_db.write() as c:
        for asset_id in files:
            for _ in range(each):
                decision = new_id()
                await c.execute(_DECISION, (decision, "tagged", "tagger"))
                await c.execute(_SUBJECT, (decision, asset_id))
        if swapped:
            decision = new_id()
            await c.execute(_DECISION, (decision, "added", "swap"))
            await c.execute(_SUBJECT, (decision, swapped))


#: A library's statistics where most files carry decisions and few were a swap's: the skew under
#: which a correlated probe reads every decision of every file.
_SKEW = (
    ("workbench_decision_subjects", "ix_workbench_subject", "691361 267 3"),
    (
        "workbench_decision_subjects",
        "sqlite_autoindex_workbench_decision_subjects_1",
        "691361 1 1 1",
    ),
    ("workbench_decisions", "ix_workbench_actor_verb", "1022991 401 201 2"),
    ("workbench_decisions", "sqlite_autoindex_workbench_decisions_1", "1022991 1"),
)


async def _skewed(temp_db: Database) -> None:
    async with temp_db.write() as c:
        await c.execute("ANALYZE sqlite_schema")
        for table, index, stat in _SKEW:
            await c.execute("DELETE FROM sqlite_stat1 WHERE tbl = ? AND idx = ?", (table, index))
            await c.execute(
                "INSERT INTO sqlite_stat1 (tbl, idx, stat) VALUES (?, ?, ?)", (table, index, stat)
            )


def _steps(path: Path, actors: Actors) -> tuple[int, Any]:
    stepped = Counted(path)
    try:
        answer = asyncio.run(
            FileReads(cast(Any, stepped), cast(Any, None)).facet_columns(
                actors.admin, ["created"], asset_filter=NO_FILTER, limit=50
            )
        )
        return stepped.steps, answer
    finally:
        stepped.connection.close()


async def test_who_made_a_file_costs_the_swaps_not_every_decision(
    actors: Actors, temp_db: Database, tmp_path: Path
) -> None:
    ids = await _library(temp_db, actors, plain=200)
    files = [value for key, value in ids.items() if key.startswith("file")]
    await _decide(temp_db, files, 1, swapped=files[0])
    await _skewed(temp_db)
    path = tmp_path / "test.sqlite3"
    few, answer = await asyncio.to_thread(_steps, path, actors)
    assert {one.value: one.count for one in answer["created"]} == {
        "swap": 1,
        "library": len(files) - 1,
    }
    await _decide(temp_db, files, 3)
    many, again = await asyncio.to_thread(_steps, path, actors)
    assert again == answer
    assert many < 1.01 * few, f"{few} steps with one decision a file, {many} with four"
    await plain_files(temp_db, ids["f1"], 400)
    larger, grown = await asyncio.to_thread(_steps, path, actors)
    assert {one.value: one.count for one in grown["created"]}["library"] == len(files) + 399
    assert larger == many, f"flat: {many} steps with {len(files)} files, {larger} with 400 more"


async def test_the_wall_filtered_by_who_made_a_file_costs_the_swaps_not_every_decision(
    actors: Actors, temp_db: Database, tmp_path: Path
) -> None:
    ids = await _library(temp_db, actors, plain=200)
    files = [value for key, value in ids.items() if key.startswith("file")]
    await _decide(temp_db, files, 1, swapped=files[0])
    await _skewed(temp_db)
    asked = AssetFilter(where=Where("created", ("library",)))

    def wall() -> tuple[int, int]:
        stepped = Counted(tmp_path / "test.sqlite3")
        try:
            reads = FileReads(cast(Any, stepped), cast(Any, None))
            page = asyncio.run(reads.visible_assets(actors.admin, limit=50, asset_filter=asked))
            return stepped.steps, page.total
        finally:
            stepped.connection.close()

    few, total = await asyncio.to_thread(wall)
    assert total == len(files) - 1
    await _decide(temp_db, files, 3)
    many, again = await asyncio.to_thread(wall)
    assert again == total
    assert many < 1.01 * few, f"{few} steps with one decision a file, {many} with four"
