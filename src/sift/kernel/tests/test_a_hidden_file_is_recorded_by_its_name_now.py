# SPDX-License-Identifier: AGPL-3.0-or-later
"""History names a file put in Hidden the same way whether it went alone or among others."""

from __future__ import annotations

from dataclasses import replace

# The table History is written to: a hide records an event.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository
from sift.kernel.db import Database
from sift.testing.fixtures import Actors, World

_RECORDED = (
    "SELECT s.name AS name FROM workbench_decision_subjects s"
    " JOIN workbench_decisions d ON d.id = s.decision_id"
    " WHERE d.verb = 'hidden' AND s.kind = 'asset' AND s.subject_id = ?"
)
_FOLDER = (
    "SELECT s.name AS name FROM workbench_decision_subjects s"
    " JOIN workbench_decisions d ON d.id = s.decision_id"
    " WHERE d.verb = 'hidden' AND s.kind = 'folder' AND s.subject_id = ?"
)


async def test_a_file_renamed_on_disk_is_recorded_by_its_present_name_alone_or_among_others(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    # No title, imported under one name, called `solo.mp4` on disk since.
    await temp_db.execute(
        "UPDATE assets SET original_filename = 'as imported.mp4' WHERE id = ?", (world.solo,)
    )

    assert await access.set_asset_vault(actors.admin, world.solo, vault=True) is True
    unlocked = replace(actors.admin, show_hidden=True)
    assert await access.set_asset_vault(unlocked, world.solo, vault=False) is True
    among = await access.set_asset_vault_many(actors.admin, [world.solo, world.loose], vault=True)
    assert set(among.allowed) == {world.solo, world.loose}

    names = [row["name"] for row in await temp_db.fetch_all(_RECORDED, (world.solo,))]
    assert names == ["solo.mp4", "solo.mp4"]


async def test_a_folder_with_no_name_is_recorded_without_one(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute("UPDATE folders SET name = '' WHERE id = ?", (world.mid,))

    assert await access.set_folder_vault(actors.admin, world.mid, vault=True) is True

    assert [row["name"] for row in await temp_db.fetch_all(_FOLDER, (world.mid,))] == [None]
