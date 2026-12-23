# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tables permission resolution reads: if the resolver joins a table, the kernel owns it."""

from __future__ import annotations

import json

from sift.kernel.access import (
    creator_studios,
    default_covers,
    edited,
    groups,
    merging,
    photo_sets_deleting,
)
from sift.kernel.access.schema_indexes import (
    _ACCESS_INDEXES,
    _CATALOG_82_INDEXES,
    _CATALOG_INDEXES,
    _INDEX_TAG_PARENT,
    _SONG_INDEXES,
)
from sift.kernel.access.schema_tables import (
    _CATALOG_TABLES,
    _CREATE_ACL_GRANTS,
    _CREATE_SECRETS,
    _CREATE_USERS,
)
from sift.kernel.content import songs
from sift.kernel.db import Connection, register_schema_initializer, register_schema_invariant
from sift.kernel.migrations import check_allows, table_exists, widen_a_check

IDENTITY_COMPONENT = "identity"
IDENTITY_VERSION = 4

CATALOG_COMPONENT = "catalog"
CATALOG_VERSION = 100

ACCESS_COMPONENT = "access"
ACCESS_VERSION = 6


#: Access version 5: the fragment of the stored CHECK widened so a grant can name a song.
_GRANT_KINDS_WAS = "'photo_set')"
_GRANT_KINDS_NOW = "'photo_set','song')"


#: Names ordered by a stored `sort_key`, as `(table, name column, key column)`: NOCASE folds ASCII
#: only. Read by `tests/gates/test_one_ordering.py`.
SORT_KEYS: tuple[tuple[str, str, str], ...] = (
    ("people", "name", "name_sort"),
    ("tags", "name", "name_sort"),
    ("collections", "name", "name_sort"),
    ("photo_sets", "name", "name_sort"),
    ("songs", "name", "name_sort"),
    ("artists", "name", "name_sort"),
    ("sites", "name", "name_sort"),
    ("usernames", "name", "name_sort"),
    ("people_aliases", "alias", "alias_sort"),
    ("site_aliases", "alias", "alias_sort"),
    ("tag_aliases", "alias", "alias_sort"),
)

#: When a membership arrived or a site was made, as `(table, column)`; NULL is before this was
#: recorded. Read by `tests/gates/test_a_membership_says_when.py`.
_ADDED_AT_COLUMNS: tuple[tuple[str, str], ...] = (
    ("sites", "created_at"),
    ("collection_items", "added_at"),
    ("photo_set_items", "added_at"),
    ("song_files", "added_at"),
    ("song_artists", "added_at"),
    ("person_tags", "added_at"),
    ("site_tags", "added_at"),
    ("collection_tags", "added_at"),
    ("photo_set_tags", "added_at"),
    ("loop_tags", "added_at"),
    ("people_aliases", "added_at"),
    ("site_aliases", "added_at"),
    ("tag_aliases", "added_at"),
)


#: A tag's one parent, so the tags form a tree.
_ADD_TAG_PARENT = (
    "ALTER TABLE tags ADD COLUMN parent_id TEXT REFERENCES tags(id) ON DELETE SET NULL"
)

#: The default cover's columns on the five tables that carry a cover. `{table}` is this module's own
#: word.
_COVER_TABLES = ("people", "sites", "tags", "collections", "photo_sets")


#: A folded filename index for the one read in `catalog` that learns a username's number. An
#: invariant, not a step: `asset_locations` is another component's table, and a rebuild there drops
#: it.
_FILENAME_FOLDED_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_loc_filename_folded ON asset_locations(lower(filename))"
)

_SEED_SEARCH_UNINDEXED = """
INSERT OR REPLACE INTO search_unindexed (id, n)
SELECT 1, COUNT(*) FROM assets a
 WHERE NOT EXISTS (SELECT 1 FROM assets_fts_rows m WHERE m.asset_id = a.id)
"""

_SEARCH_UNINDEXED_TRIGGERS = (
    """
    CREATE TRIGGER IF NOT EXISTS search_unindexed_asset_in AFTER INSERT ON assets
    WHEN NOT EXISTS (SELECT 1 FROM assets_fts_rows m WHERE m.asset_id = NEW.id)
    BEGIN UPDATE search_unindexed SET n = n + 1 WHERE id = 1; END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS search_unindexed_asset_out AFTER DELETE ON assets
    WHEN NOT EXISTS (SELECT 1 FROM assets_fts_rows m WHERE m.asset_id = OLD.id)
    BEGIN UPDATE search_unindexed SET n = n - 1 WHERE id = 1; END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS search_unindexed_row_in AFTER INSERT ON assets_fts_rows
    WHEN EXISTS (SELECT 1 FROM assets a WHERE a.id = NEW.asset_id)
    BEGIN UPDATE search_unindexed SET n = n - 1 WHERE id = 1; END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS search_unindexed_row_out AFTER DELETE ON assets_fts_rows
    WHEN EXISTS (SELECT 1 FROM assets a WHERE a.id = OLD.asset_id)
    BEGIN UPDATE search_unindexed SET n = n + 1 WHERE id = 1; END
    """,
)


async def _keep_the_filename_index(connection: Connection) -> None:
    """Put the folded-filename index back, whatever any other component did to its table."""
    if await table_exists(connection, "asset_locations"):
        await connection.execute(_FILENAME_FOLDED_INDEX)


register_schema_invariant("catalog_filename_index", _keep_the_filename_index)


_SEARCH_UNINDEXED_TRIGGER_NAMES = (
    "search_unindexed_asset_in",
    "search_unindexed_asset_out",
    "search_unindexed_row_in",
    "search_unindexed_row_out",
)

_TRIGGERS_PRESENT = (
    "SELECT COUNT(*) AS n FROM sqlite_master WHERE type = 'trigger'"
    " AND name IN (SELECT value FROM json_each(?))"
)


async def _keep_the_unindexed_count(connection: Connection) -> None:
    """Put `search_unindexed`'s triggers back and re-count: a rebuild of `assets` drops them
    silently."""
    for table in ("assets", "assets_fts_rows", "search_unindexed"):
        if not await table_exists(connection, table):
            return
    (row,) = list(
        await connection.execute_fetchall(
            _TRIGGERS_PRESENT, (json.dumps(_SEARCH_UNINDEXED_TRIGGER_NAMES),)
        )
    )
    if int(row[0]) == len(_SEARCH_UNINDEXED_TRIGGER_NAMES):
        return
    for trigger in _SEARCH_UNINDEXED_TRIGGERS:
        await connection.execute(trigger)
    await connection.execute(_SEED_SEARCH_UNINDEXED)


register_schema_invariant("catalog_unindexed_count", _keep_the_unindexed_count)


async def initialize_identity(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_USERS)
        await connection.execute(_CREATE_SECRETS)


async def initialize_access(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_ACL_GRANTS)
        for index in _ACCESS_INDEXES:
            await connection.execute(index)
    # Version 5: only the stored CHECK widens, so no grant moves and no trigger is lost.
    if 0 < on_disk < 5 and not await check_allows(connection, "acl_grants", "song"):
        await widen_a_check(connection, "acl_grants", was=_GRANT_KINDS_WAS, now=_GRANT_KINDS_NOW)
    # Version 6: named groups of guests, and which grants stand only because a group gives them.
    if on_disk < 6:
        for statement in (*groups.TABLES, *groups.INDEXES):
            await connection.execute(statement)


async def file_tags_in_a_tree(connection: Connection) -> None:
    """Step 71: the one parent a tag may be filed under, and its index."""
    await connection.execute(_ADD_TAG_PARENT)
    await connection.execute(_INDEX_TAG_PARENT)


async def initialize_catalog(connection: Connection, on_disk: int) -> None:
    from sift.kernel.access import schema_steps

    if on_disk < 1:
        for statement in (
            *_CATALOG_TABLES,
            *_CATALOG_INDEXES,
            *_SONG_INDEXES,
            *_CATALOG_82_INDEXES,
            *_SEARCH_UNINDEXED_TRIGGERS,
            edited.INDEX_EDITED_AT,
        ):
            await connection.execute(statement)
        await connection.execute(_SEED_SEARCH_UNINDEXED)
        await default_covers.start(connection)
        await connection.execute(creator_studios.CREATE_CREATOR_STUDIOS)
        await songs.start(connection)
        await merging.start(connection)
        await connection.execute(photo_sets_deleting.CREATE_DELETING)
    await schema_steps.from_71(connection, on_disk)
    await schema_steps.from_76(connection, on_disk)
    await schema_steps.from_81(connection, on_disk)
    await schema_steps.from_90(connection, on_disk)


register_schema_initializer(IDENTITY_COMPONENT, IDENTITY_VERSION, initialize_identity, baseline=4)
register_schema_initializer(
    CATALOG_COMPONENT,
    CATALOG_VERSION,
    initialize_catalog,
    depends_on=["content", IDENTITY_COMPONENT],
    baseline=70,
)
register_schema_initializer(
    ACCESS_COMPONENT,
    ACCESS_VERSION,
    initialize_access,
    depends_on=[IDENTITY_COMPONENT],
    baseline=4,
)
