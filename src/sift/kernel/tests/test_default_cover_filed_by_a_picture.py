# SPDX-License-Identifier: AGPL-3.0-or-later
"""A filing asks for a default cover only when the file filed is a present picture: an entity with
room holds no picture the rule could pick, so filing a video under it reads the file's own row and
stops, where the pick would walk every filing the entity has. Step 99 brings the triggers to it."""

from __future__ import annotations

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository, default_covers
from sift.kernel.access.viewer import Role
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.collections.service import CollectionService
from sift.testing.fixtures import create_user
from sift.testing.writes import some_files

pytestmark = [pytest.mark.integration]

_FILED = "default_cover_collection_filed"


def _normal(ddl: str) -> str:
    return " ".join(ddl.replace("IF NOT EXISTS ", "").split())


async def _trigger_sql(database: Database, name: str) -> str:
    row = await database.fetch_one("SELECT sql FROM sqlite_master WHERE name = ?", (name,))
    assert row is not None
    return _normal(str(row["sql"]))


async def test_every_filed_trigger_asks_for_a_picture_first(access: Repository) -> None:
    for name, ddl in default_covers.triggers().items():
        if name.endswith("_filed"):
            when = ddl.split(" WHEN ", 1)[1].split(" BEGIN ", 1)[0]
            assert "a.media_type = 'image'" in when, name
            assert "NEW.asset_id" in when, name


async def test_step_99_makes_the_guarded_trigger_again(
    temp_db: Database, access: Repository
) -> None:
    async with temp_db.write() as connection:
        await connection.execute("DROP TRIGGER default_cover_collection_filed")
    assert (
        await temp_db.fetch_one(
            "SELECT sql FROM sqlite_master WHERE name = 'default_cover_collection_filed'", ()
        )
        is None
    )

    async with temp_db.write() as connection:
        await default_covers.filed_by_a_picture(connection)

    assert await _trigger_sql(temp_db, _FILED) == _normal(default_covers.triggers()[_FILED])


async def test_videos_filed_leave_the_room_and_add_no_pick(
    temp_db: Database, access: Repository
) -> None:
    owner = await create_user(temp_db, Role.ADMIN)
    actor = Actor.user(owner.id)
    service = CollectionService(temp_db, access)
    made = await service.create("Reels", owner_id=owner.id, actor=actor)
    files = await some_files(temp_db, 5)
    await temp_db.execute("UPDATE assets SET media_type = 'video'", ())

    assert await service.add(made.id, files, actor=actor) == 5

    row = await temp_db.fetch_one("SELECT cover_asset_id FROM collections WHERE id = ?", (made.id,))
    assert row is not None and row["cover_asset_id"] is None
