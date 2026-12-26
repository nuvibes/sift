# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file's own delete takes its answers and counts whole, so the rows the cascade takes after it move
nothing: their triggers ask first whether the file is still there. The stored answers equal fresh
ones after it, and after a row taken off a file that stays."""

from __future__ import annotations

import json
import re

import pytest

from sift.kernel.access import visibility
from sift.kernel.access.visibility_triggers import _FILE_STAYS
from sift.kernel.tests.test_visibility_plain_membership import Library, _exact, _files, library
from sift.testing.writes import count_of

__all__ = ["library"]

#: The rows that go with a file and that a stored answer or count reads.
_GO_WITH_A_FILE = ("asset_locations", "asset_people", "photo_set_items", "asset_usernames")


def test_every_trigger_on_a_row_that_goes_with_a_file_asks_whether_the_file_stays() -> None:
    of_a_row = {
        name: ddl
        for name, _table, ddl in visibility.triggers()
        if re.search(r" DELETE ON (?!assets\b)", ddl)
        and name.startswith("vis_")
        # A pair's AFTER half names no file: it settles what its BEFORE half staged.
        and (
            "OLD.asset_id" in ddl
            or ddl.endswith("visibility_step_rows (user_id) VALUES (NULL);\nEND")
        )
    }

    assert {f"vis_{table}_delete_before" for table in _GO_WITH_A_FILE} <= set(of_a_row)
    assert [name for name, ddl in of_a_row.items() if _FILE_STAYS not in ddl] == []


async def test_files_that_go_with_all_they_carry_leave_every_answer_exact(library: Library) -> None:
    lib, database = library
    going = await _files(database, 60, 0)
    named = "(SELECT value FROM json_each(?))"
    ids = json.dumps(going)
    async with database.write() as connection:
        # Half of them viewed or hidden by themselves by the first guest.
        await connection.executemany(
            "INSERT INTO asset_user_state (asset_id, user_id, hidden, last_viewed_at, updated_at)"
            " VALUES (?, ?, ?, ?, 0)"
            " ON CONFLICT (asset_id, user_id) DO UPDATE SET hidden = excluded.hidden,"
            " last_viewed_at = excluded.last_viewed_at",
            [(one, lib.guests[0], nth % 2, nth % 3 or None) for nth, one in enumerate(going[:30])],
        )
    await _exact(database, "before")

    # nosemgrep: sift-no-string-built-sql
    await database.execute(f"DELETE FROM assets WHERE id IN {named}", (ids,))  # noqa: S608

    await _exact(database, "after the files went")
    for table in ("viewer_assets", *_GO_WITH_A_FILE):
        left = f"SELECT COUNT(*) AS n FROM {table} WHERE asset_id IN {named}"  # noqa: S608
        assert await count_of(database, left, (ids,)) == 0
    waiting = "SELECT COUNT(*) AS n FROM visibility_pending"
    assert await count_of(database, waiting) == 0


@pytest.mark.parametrize("table", _GO_WITH_A_FILE)
async def test_a_row_taken_off_a_file_that_stays_still_moves_its_answers(
    library: Library, table: str
) -> None:
    _, database = library
    named = f"SELECT asset_id FROM {table} ORDER BY asset_id LIMIT 5"  # noqa: S608
    # nosemgrep: sift-no-string-built-sql
    files = [str(row["asset_id"]) for row in await database.fetch_all(named)]
    assert files

    await database.execute(
        # nosemgrep: sift-no-string-built-sql
        f"DELETE FROM {table} WHERE asset_id IN (SELECT value FROM json_each(?))",  # noqa: S608
        (json.dumps(files),),
    )

    await _exact(database, "after the rows went")
