# SPDX-License-Identifier: AGPL-3.0-or-later
"""At every start a library's triggers are held to this build's. A set some build wrote (its digest
kept when made) is rewritten and no stored answer is rebuilt; a set no build wrote rebuilds them."""

from __future__ import annotations

import pytest

from sift.kernel.access import visibility, visibility_made
from sift.kernel.db import Connection, Database

# A trigger's text as an earlier build could have written it: the same step with one more statement.
_EARLIER = (
    "CREATE TRIGGER vis_recompute_refill INSTEAD OF INSERT ON visibility_step_refill BEGIN"
    " SELECT 1; END"
)


async def _rebuilds(database: Database, monkeypatch: pytest.MonkeyPatch, *, recorded: bool) -> int:
    calls: list[int] = []
    rebuild = visibility.refresh_everything

    async def counted(connection: Connection) -> None:
        calls.append(1)
        await rebuild(connection)

    await database.initialize_schema()
    async with database.write() as connection:
        await connection.execute("DROP TRIGGER vis_recompute_refill")
        await connection.execute(_EARLIER)
        if recorded:
            await visibility_made.record(connection)
    monkeypatch.setattr(visibility, "refresh_everything", counted)
    async with database.write() as connection:
        await visibility.keep_true(connection)
        assert await visibility.differences(connection) == []
        present = {
            str(row[0]): visibility._body_of(str(row[1]))
            for row in await connection.execute_fetchall(
                "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'vis_%'"
            )
        }
    wanted = {name: visibility._body_of(ddl) for name, _table, ddl in visibility.triggers()}
    assert {name: present.get(name) for name in wanted} == wanted
    return len(calls)


async def test_triggers_an_earlier_build_wrote_are_rewritten_without_a_rebuild(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert await _rebuilds(temp_db, monkeypatch, recorded=True) == 0


async def test_a_trigger_changed_by_hand_rebuilds_every_answer(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert await _rebuilds(temp_db, monkeypatch, recorded=False) == 1
