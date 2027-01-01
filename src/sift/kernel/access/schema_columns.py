# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access import default_covers
from sift.kernel.db import Connection
from sift.kernel.migrations import column_exists

_ADD_PEOPLE_KEPT_FROM_SWAPS = (
    "ALTER TABLE people ADD COLUMN keep_from_swaps INTEGER NOT NULL DEFAULT 0"
)
_ADD_SITES_KEPT_FROM_SWAPS = (
    "ALTER TABLE sites ADD COLUMN keep_from_swaps INTEGER NOT NULL DEFAULT 0"
)
_ADD_TAGS_KEPT_FROM_SWAPS = "ALTER TABLE tags ADD COLUMN keep_from_swaps INTEGER NOT NULL DEFAULT 0"
INDEX_PEOPLE_KEPT_FROM_SWAPS = (
    "CREATE INDEX IF NOT EXISTS ix_people_kept_from_swaps ON people(id) WHERE keep_from_swaps = 1"
)
INDEX_SITES_KEPT_FROM_SWAPS = (
    "CREATE INDEX IF NOT EXISTS ix_sites_kept_from_swaps ON sites(id) WHERE keep_from_swaps = 1"
)
INDEX_TAGS_KEPT_FROM_SWAPS = (
    "CREATE INDEX IF NOT EXISTS ix_tags_kept_from_swaps ON tags(id) WHERE keep_from_swaps = 1"
)

FILINGS_BY_A_BOX = ("asset_people", "asset_tags", "asset_usernames")
_ADD_BOX_ID = "ALTER TABLE {table} ADD COLUMN box_id TEXT"

_ADD_FOLDERS_KEPT_LOCAL = "ALTER TABLE folders ADD COLUMN keep_local INTEGER NOT NULL DEFAULT 0"
_ADD_FOLDERS_KEPT_FROM_SWAPS = (
    "ALTER TABLE folders ADD COLUMN keep_from_swaps INTEGER NOT NULL DEFAULT 0"
)
_INDEX_FOLDERS_KEPT_LOCAL = (
    "CREATE INDEX IF NOT EXISTS ix_folders_kept_local ON folders(id) WHERE keep_local = 1"
)
_INDEX_FOLDERS_KEPT_FROM_SWAPS = (
    "CREATE INDEX IF NOT EXISTS ix_folders_kept_from_swaps ON folders(id) WHERE keep_from_swaps = 1"
)


async def keep_from_swaps(connection: Connection) -> None:
    for statement in (
        _ADD_PEOPLE_KEPT_FROM_SWAPS,
        _ADD_SITES_KEPT_FROM_SWAPS,
        _ADD_TAGS_KEPT_FROM_SWAPS,
        INDEX_PEOPLE_KEPT_FROM_SWAPS,
        INDEX_SITES_KEPT_FROM_SWAPS,
        INDEX_TAGS_KEPT_FROM_SWAPS,
    ):
        await connection.execute(statement)


async def name_the_box_on_filings(connection: Connection) -> None:
    for table in FILINGS_BY_A_BOX:
        if not await column_exists(connection, table, "box_id"):
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(_ADD_BOX_ID.format(table=table))


async def mark_folders(connection: Connection) -> None:
    if not await column_exists(connection, "folders", "keep_local"):
        await connection.execute(_ADD_FOLDERS_KEPT_LOCAL)
    if not await column_exists(connection, "folders", "keep_from_swaps"):
        await connection.execute(_ADD_FOLDERS_KEPT_FROM_SWAPS)
    await index_folder_marks(connection)


async def index_folder_marks(connection: Connection) -> None:
    await connection.execute(_INDEX_FOLDERS_KEPT_LOCAL)
    await connection.execute(_INDEX_FOLDERS_KEPT_FROM_SWAPS)


_DROP_COLLECTION_POSITION = "ALTER TABLE collection_items DROP COLUMN position"


async def forget_the_arrangements(connection: Connection) -> None:
    # quirk: SQLite refuses to drop a column that a trigger reads
    if not await column_exists(connection, "collection_items", "position"):
        return
    for statement in default_covers.drop_triggers():
        await connection.execute(statement)
    await connection.execute(_DROP_COLLECTION_POSITION)
    await default_covers.start(connection)
