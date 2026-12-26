# SPDX-License-Identifier: AGPL-3.0-or-later
"""What this feature records about the library, and what it deliberately does not.

The table here is the resumable half: which files have been described, by which model, and when.
The numbers themselves live somewhere else, in a table type that arrives with an add-on, and the
point of this file is that **boot does not touch that table at all**. An install whose SQLite
cannot load the add-on has to start normally and lose one feature, so nothing at boot may depend on
it being there.

The model revision is stored per file for a reason that does not announce itself: numbers from two
different models are not comparable, and mixing them does not fail. It returns wrong neighbours,
quietly, forever. So a file described by a model that is no longer the configured one is stale, and
this row is how that is known without re-reading anything.
"""

from __future__ import annotations

import pytest

from sift.kernel.db import Database, IntegrityError
from sift.slices.semantic.schema import COMPONENT, VERSION, initialize

pytestmark = pytest.mark.integration


async def test_the_record_of_what_has_been_described_is_made_at_boot(temp_db: Database) -> None:
    await temp_db.initialize_schema()

    assert await temp_db.schema_version(COMPONENT) == VERSION
    assert (
        await temp_db.fetch_one("SELECT name FROM sqlite_master WHERE name = 'semantic_indexed'")
        is not None
    )


async def test_the_vector_table_is_not_made_at_boot(temp_db: Database) -> None:
    """Boot must not depend on an add-on that some machines cannot load."""
    await temp_db.initialize_schema()

    assert (
        await temp_db.fetch_one("SELECT name FROM sqlite_master WHERE name = 'semantic_frames'")
        is None
    )


async def _seed_asset(database: Database, asset_id: str) -> None:
    await database.execute(
        "INSERT INTO assets (id, identity, media_type, size_bytes, added_at) "
        "VALUES (?, ?, 'image', 1, 1700000000)",
        (asset_id, f"digest-{asset_id}"),
    )


async def _mark_described(database: Database, asset_id: str, revision: str = "r1") -> None:
    await database.execute(
        "INSERT INTO semantic_indexed (asset_id, revision, frames, indexed_at) "
        "VALUES (?, ?, 3, 1700000000)",
        (asset_id, revision),
    )


async def test_bringing_the_schema_up_a_second_time_does_nothing(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    await _seed_asset(temp_db, "asset1")
    await _mark_described(temp_db, "asset1")

    await temp_db.initialize_schema()

    row = await temp_db.fetch_one("SELECT revision FROM semantic_indexed WHERE asset_id = 'asset1'")
    assert row is not None
    assert row["revision"] == "r1"


async def test_a_described_file_is_forgotten_when_the_file_is(temp_db: Database) -> None:
    """The row is about an asset. When the asset goes, a row saying it was described is a claim
    about something that no longer exists."""
    await temp_db.initialize_schema()
    await _seed_asset(temp_db, "asset1")
    await _mark_described(temp_db, "asset1")

    await temp_db.execute("DELETE FROM assets WHERE id = 'asset1'")

    assert await temp_db.fetch_one("SELECT asset_id FROM semantic_indexed") is None


async def test_a_database_already_at_this_version_is_left_alone(temp_db: Database) -> None:
    """Called directly, because the kernel does not call an initializer whose version already
    matches, so this is what would happen if a later version ever did."""
    await temp_db.initialize_schema()
    await _seed_asset(temp_db, "asset1")
    await _mark_described(temp_db, "asset1")

    async with temp_db.write() as connection:
        await initialize(connection, VERSION)

    row = await temp_db.fetch_one("SELECT revision FROM semantic_indexed WHERE asset_id = 'asset1'")
    assert row is not None


async def test_a_record_cannot_name_a_file_that_does_not_exist(temp_db: Database) -> None:
    """The index is derived from the library, so a row about nothing is not a state worth having."""
    await temp_db.initialize_schema()

    with pytest.raises(IntegrityError):
        await _mark_described(temp_db, "never-existed")


async def test_an_index_described_before_the_keys_is_keyed_when_the_library_opens(
    temp_db: Database,
) -> None:
    """The step that adds the keys fills them from the frames already held."""
    from sift.slices.semantic.store import DIMENSION, VectorStore

    await temp_db.initialize_schema()
    await VectorStore(temp_db).put("clip", [(0, [1.0] + [0.0] * (DIMENSION - 1))], revision="r1")
    async with temp_db.write() as connection:
        await connection.execute("DELETE FROM semantic_frame_keys")
        await connection.execute("DELETE FROM semantic_file_keys")
        await connection.execute("DROP TABLE semantic_files")
        await connection.execute(
            "UPDATE schema_version SET version = 2 WHERE component = ?", (COMPONENT,)
        )

    await temp_db.initialize_schema()

    assert await temp_db.schema_version(COMPONENT) == VERSION
    frames = await temp_db.fetch_all("SELECT asset_id FROM semantic_frame_keys")
    files = await temp_db.fetch_all("SELECT asset_id FROM semantic_file_keys")
    assert [row["asset_id"] for row in frames] == [row["asset_id"] for row in files] == ["clip"]


async def _counts(database: Database) -> dict[str, tuple[int, int]]:
    rows = await database.fetch_all("SELECT revision, files, frames FROM semantic_counts")
    return {str(row["revision"]): (int(row["files"]), int(row["frames"])) for row in rows}


async def _unrecorded(database: Database) -> list[str]:
    rows = await database.fetch_all("SELECT asset_id FROM semantic_unrecorded ORDER BY asset_id")
    return [str(row["asset_id"]) for row in rows]


async def _keyed(database: Database, asset_id: str, revision: str, frames: int) -> None:
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO semantic_file_keys (file, asset_id, revision) VALUES (NULL, ?, ?)",
            (asset_id, revision),
        )
        for _ in range(frames):
            await connection.execute(
                "INSERT INTO semantic_frame_keys (frame, asset_id, revision) VALUES (NULL, ?, ?)",
                (asset_id, revision),
            )


async def test_the_counts_follow_every_record_and_every_frame(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    for one in ("a", "b", "c"):
        await _seed_asset(temp_db, one)
    await _mark_described(temp_db, "a")
    await _mark_described(temp_db, "b")
    await _mark_described(temp_db, "c", revision="r2")
    await _keyed(temp_db, "a", "r1", 3)

    assert await _counts(temp_db) == {"r1": (2, 3), "r2": (1, 0)}

    await temp_db.execute("UPDATE semantic_indexed SET revision = 'r2' WHERE asset_id = 'b'")
    await temp_db.execute(
        "DELETE FROM semantic_frame_keys WHERE frame = (SELECT MIN(frame) FROM semantic_frame_keys)"
    )
    await temp_db.execute("DELETE FROM semantic_indexed WHERE asset_id = 'c'")

    assert await _counts(temp_db) == {"r1": (1, 2), "r2": (1, 0)}


async def test_a_file_that_leaves_with_its_numbers_held_is_kept_as_unrecorded(
    temp_db: Database,
) -> None:
    """Its record goes with it and its numbers cannot: the one row Maintenance asks about."""
    await temp_db.initialize_schema()
    for one in ("gone", "kept", "unread"):
        await _seed_asset(temp_db, one)
    await _keyed(temp_db, "unread", "r1", 1)
    await _mark_described(temp_db, "gone")
    await _keyed(temp_db, "gone", "r1", 1)
    await _mark_described(temp_db, "kept")
    await _keyed(temp_db, "kept", "r1", 1)

    assert await _unrecorded(temp_db) == ["unread"]

    await temp_db.execute("DELETE FROM assets WHERE id = 'gone'")
    await _mark_described(temp_db, "unread")
    await temp_db.execute("DELETE FROM semantic_indexed WHERE asset_id = 'kept'")
    await temp_db.execute("DELETE FROM semantic_file_keys WHERE asset_id = 'kept'")

    assert await _unrecorded(temp_db) == ["gone"]


async def test_an_index_described_before_the_counts_is_counted_when_the_library_opens(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    for one in ("a", "b"):
        await _seed_asset(temp_db, one)
    await _mark_described(temp_db, "a")
    await _keyed(temp_db, "a", "r1", 2)
    await _keyed(temp_db, "b", "r1", 1)
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE semantic_counts")
        await connection.execute("DROP TABLE semantic_unrecorded")
        await connection.execute(
            "UPDATE schema_version SET version = 4 WHERE component = ?", (COMPONENT,)
        )

    await temp_db.initialize_schema()

    assert await temp_db.schema_version(COMPONENT) == VERSION
    assert await _counts(temp_db) == {"r1": (1, 3)}
    assert await _unrecorded(temp_db) == ["b"]


# --- an older library ends as a new one does ---------------------------------------------------

#: The tables keyed by file alone, as versions 1 to 7 made them.
_INDEXED_BY_FILE = (
    """
CREATE TABLE semantic_indexed (
  asset_id   TEXT PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,
  revision   TEXT NOT NULL,
  frames     INTEGER NOT NULL,
  indexed_at INTEGER NOT NULL
)
""",
    "CREATE INDEX ix_semantic_revision ON semantic_indexed(revision)",
)
_KEYS_BY_FILE = """
CREATE TABLE semantic_file_keys (
  file     INTEGER PRIMARY KEY,
  asset_id TEXT NOT NULL UNIQUE,
  revision TEXT NOT NULL
)
"""
#: The triggers on those two tables, as version 5 made them.
_TRIGGERS_BY_FILE = (
    """
CREATE TRIGGER semantic_counts_file_added AFTER INSERT ON semantic_indexed BEGIN
  INSERT INTO semantic_counts (revision) SELECT NEW.revision
   WHERE NOT EXISTS (SELECT 1 FROM semantic_counts WHERE revision = NEW.revision);
  UPDATE semantic_counts SET files = files + 1 WHERE revision = NEW.revision;
  DELETE FROM semantic_unrecorded WHERE asset_id = NEW.asset_id;
END
""",
    """
CREATE TRIGGER semantic_counts_file_removed AFTER DELETE ON semantic_indexed BEGIN
  UPDATE semantic_counts SET files = files - 1 WHERE revision = OLD.revision;
  INSERT INTO semantic_unrecorded (asset_id) SELECT OLD.asset_id
   WHERE EXISTS (SELECT 1 FROM semantic_file_keys WHERE asset_id = OLD.asset_id)
     AND NOT EXISTS (SELECT 1 FROM semantic_unrecorded WHERE asset_id = OLD.asset_id);
END
""",
    """
CREATE TRIGGER semantic_counts_file_moved
AFTER UPDATE OF revision ON semantic_indexed WHEN OLD.revision IS NOT NEW.revision BEGIN
  UPDATE semantic_counts SET files = files - 1 WHERE revision = OLD.revision;
  INSERT INTO semantic_counts (revision) SELECT NEW.revision
   WHERE NOT EXISTS (SELECT 1 FROM semantic_counts WHERE revision = NEW.revision);
  UPDATE semantic_counts SET files = files + 1 WHERE revision = NEW.revision;
END
""",
    """
CREATE TRIGGER semantic_unrecorded_keyed AFTER INSERT ON semantic_file_keys BEGIN
  INSERT INTO semantic_unrecorded (asset_id) SELECT NEW.asset_id
   WHERE NOT EXISTS (SELECT 1 FROM semantic_indexed WHERE asset_id = NEW.asset_id)
     AND NOT EXISTS (SELECT 1 FROM semantic_unrecorded WHERE asset_id = NEW.asset_id);
END
""",
    """
CREATE TRIGGER semantic_unrecorded_unkeyed AFTER DELETE ON semantic_file_keys BEGIN
  DELETE FROM semantic_unrecorded WHERE asset_id = OLD.asset_id;
END
""",
)
_SINCE_VERSION_2 = (
    "semantic_file_keys",
    "semantic_frame_keys",
    "semantic_counts",
    "semantic_unrecorded",
    "semantic_frame_vectors",
    "semantic_frame_vectors_owed",
    "semantic_set",
    "similar_prints",
    "similar_prints_owed",
)


async def _made(database: Database) -> dict[str, str]:
    """Every table, index and trigger of this feature with its text, but for the vector tables,
    which are made on first use."""
    rows = await database.fetch_all(
        "SELECT type, name, COALESCE(sql, '') AS sql FROM sqlite_master"
        " WHERE (tbl_name GLOB 'semantic_*' OR name GLOB '*similar_print*')"
        " AND NOT (name GLOB '*semantic_frames*' OR name GLOB '*semantic_files*')"
    )
    # A renamed table's name is written in quotes.
    return {
        f"{row['type']} {row['name']}": " ".join(str(row["sql"]).replace('"', "").split())
        for row in rows
    }


async def _as_version(database: Database, version: int, statements: tuple[str, ...]) -> None:
    async with database.write() as connection:
        for statement in statements:
            await connection.execute(statement)
        await connection.execute(
            "UPDATE schema_version SET version = ? WHERE component = ?", (version, COMPONENT)
        )


async def test_a_version_2_library_ends_as_a_new_one_does(temp_db: Database) -> None:
    from sift.slices.semantic.schema import PRINT_TRIGGERS
    from sift.slices.semantic.store import DIMENSION, VectorStore

    await temp_db.initialize_schema()
    new = await _made(temp_db)
    await _seed_asset(temp_db, "clip")
    axis = [1.0] + [0.0] * (DIMENSION - 1)
    await VectorStore(temp_db).put("clip", [(0, axis), (1000, axis)], revision="r1")
    await _as_version(
        temp_db,
        2,
        (
            *(f"DROP TRIGGER {name}" for name in PRINT_TRIGGERS),
            "DROP TABLE semantic_files",
            "DROP TABLE semantic_indexed",
            *(f"DROP TABLE {name}" for name in _SINCE_VERSION_2),
            *_INDEXED_BY_FILE,
        ),
    )
    await _mark_described(temp_db, "clip")

    await temp_db.initialize_schema()

    assert await _made(temp_db) == new
    assert await _counts(temp_db) == {"r1": (1, 2)}
    assert await _unrecorded(temp_db) == []
    files = await temp_db.fetch_all("SELECT asset_id, revision FROM semantic_file_keys")
    assert [tuple(row) for row in files] == [("clip", "r1")]
    owed = await temp_db.fetch_all("SELECT after, upto FROM semantic_frame_vectors_owed")
    assert [tuple(row) for row in owed] == [(0, 2)]


async def test_a_version_7_library_ends_as_a_new_one_does(temp_db: Database) -> None:
    from sift.slices.semantic.schema import _MARKS

    await temp_db.initialize_schema()
    new = await _made(temp_db)
    await _as_version(
        temp_db,
        7,
        (
            "DROP TABLE semantic_set",
            "DROP TABLE semantic_indexed",
            "DROP TABLE semantic_file_keys",
            "DROP INDEX ix_semantic_frame_keys_revision",
            *_INDEXED_BY_FILE,
            _KEYS_BY_FILE,
            *_TRIGGERS_BY_FILE,
            *_MARKS,
        ),
    )
    for one in ("a", "b"):
        await _seed_asset(temp_db, one)
    await _mark_described(temp_db, "a")
    await _keyed(temp_db, "a", "r1", 2)
    await _keyed(temp_db, "b", "r1", 1)
    assert await _made(temp_db) != new

    await temp_db.initialize_schema()

    assert await _made(temp_db) == new
    assert await _counts(temp_db) == {"r1": (1, 3)}
    assert await _unrecorded(temp_db) == ["b"]
    record = await temp_db.fetch_all("SELECT * FROM semantic_indexed")
    assert [tuple(row) for row in record] == [("a", "r1", 3, 1700000000)]
    files = await temp_db.fetch_all("SELECT file, asset_id FROM semantic_file_keys ORDER BY file")
    assert [tuple(row) for row in files] == [(1, "a"), (2, "b")]
    # Described by a second set, then forgotten under the first: still on record.
    await _mark_described(temp_db, "a", revision="r2")
    await temp_db.execute("DELETE FROM semantic_indexed WHERE revision = 'r1'")
    assert await _unrecorded(temp_db) == ["b"]
