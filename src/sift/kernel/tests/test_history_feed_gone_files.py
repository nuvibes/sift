# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folded line walked from its acts names no file that was in an admin's Hidden as it left."""

from __future__ import annotations

from dataclasses import replace

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.db import Database
from sift.kernel.ledger import Actor, Object, record_press
from sift.testing.fixtures import create_user
from sift.testing.writes import some_files

pytestmark = pytest.mark.anyio


async def test_a_walked_line_of_counted_presses_leaves_out_a_gone_file_that_was_in_hidden(
    temp_db: Database, access: Repository
) -> None:
    admin: Viewer = await create_user(temp_db, Role.ADMIN)
    await temp_db.execute("UPDATE users SET pin_hash = 'x' WHERE id = ?", (admin.id,))
    held, shown = await some_files(temp_db, 2)
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, ?)",
            [(admin.id, held, 1), (admin.id, shown, 0)],
        )
        for _ in range(2):
            await record_press(
                connection,
                actor=Actor.user(admin.id),
                verb="linked",
                files=[held, shown],
                object=Object(kind="tag", id="t", name="Dusk"),
            )
    async with temp_db.write() as connection:
        await connection.execute("DELETE FROM assets WHERE id = ?", (held,))

    async def files() -> tuple[int, set[str], int | None]:
        (line,), _total = await presses_recent(temp_db, admin_now)
        return line.folded, {one.id for one in line.subjects}, line.subject_counts.get("asset")

    # From the stored totals, then with the press not summed yet, which is walked.
    for whole in (1, 0):
        await temp_db.execute("UPDATE workbench_press_totals SET whole = ?", (whole,))
        admin_now = admin
        assert await files() == (2, {shown}, 1)
        admin_now = replace(admin, show_hidden=True)
        assert await files() == (2, {held, shown}, 2)
