# SPDX-License-Identifier: AGPL-3.0-or-later
"""The answer that nothing gone before it was kept was ever hidden is given once and stays given:
every start takes away by it what a step wrote as not known. And a file whose library folder goes
is written down by what reads it first, whichever order its hides and locations go in."""

from __future__ import annotations

import re

import pytest
from structlog.testing import capture_logs

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel.access import Role, gone_from_hidden
from sift.kernel.content import LibraryStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import create_user, hide

pytestmark = pytest.mark.anyio

ROWS = "SELECT kind, thing_id, known FROM gone_from_hidden ORDER BY kind, thing_id"
KEPT = (
    "INSERT INTO gone_from_hidden (user_id, kind, thing_id, known, held)"
    " SELECT id, 'tag', ?, ?, 1 FROM users"
)
BACK_BEFORE_IT = (
    "DELETE FROM gone_from_hidden",
    "DELETE FROM schema_version WHERE component = 'gone_from_hidden'",
    "UPDATE schema_version SET version = 10 WHERE component = 'insights'",
)


@pytest.fixture
async def library(temp_db: Database) -> Database:
    """One admin with a PIN, one thing known to have been in their Hidden, one not known of."""
    await temp_db.initialize_schema()
    admin = await create_user(temp_db, Role.ADMIN)
    await temp_db.execute("UPDATE users SET pin_hash = 'x' WHERE id = ?", (admin.id,))
    await temp_db.execute(KEPT, ("t-known", 1))
    await temp_db.execute(KEPT, ("t-before", 0))
    return temp_db


async def _rows(db: Database) -> list[tuple[str, str, int]]:
    return [(str(r[0]), str(r[1]), int(r[2])) for r in await db.fetch_all(ROWS)]


async def test_the_answer_tells_of_what_is_not_known_and_of_nothing_known(
    library: Database,
) -> None:
    assert await gone_from_hidden.said_never_hidden(library) is None
    told = await gone_from_hidden.say_never_hidden(library)
    assert (told.rows, told.things) == (1, 1)
    assert await _rows(library) == [("tag", "t-known", 1)]

    said = await gone_from_hidden.said_never_hidden(library)
    assert said is not None and said > 0
    await library.execute("UPDATE gone_never_hidden SET said_at = 5")
    again = await gone_from_hidden.say_never_hidden(library)
    assert again.rows == 0
    assert await gone_from_hidden.said_never_hidden(library) == 5, "given once"


@pytest.mark.parametrize("answered", [True, False])
async def test_what_an_update_writes_as_not_known_goes_by_the_answer_in_the_same_start(
    library: Database, answered: bool
) -> None:
    """Both steps that write it run again here, as on a library from before either."""
    if answered:
        await gone_from_hidden.say_never_hidden(library)
    await library.execute(
        "INSERT INTO file_departures (asset_id, ended_at, viewers_known) VALUES ('a-gone', 0, 0)"
    )
    for statement in BACK_BEFORE_IT:
        await library.execute(statement)
    with capture_logs() as said:
        await library.initialize_schema()

    written = {one["event"]: one["rows"] for one in said if "rows" in one}
    assert written["gone_from_hidden.not_known"] == 1 and written["insights.gone_not_known"] == 2
    assert written.get("gone_from_hidden.told") == (2 if answered else None)
    left = [("asset", "a-gone", 0), ("skipped_before", "removed_from_sift", 0)]
    assert await _rows(library) == ([] if answered else left)

    with capture_logs() as said:
        await library.initialize_schema()
    assert not [one for one in said if one["event"] == "gone_from_hidden.told"], "nothing to tell"


async def test_no_trigger_writes_a_row_as_not_known(library: Database) -> None:
    """Every start tells of each such row once there is an answer, so only the steps that look back
    may write one: none is written of anything that goes from then on."""
    triggers = await library.fetch_all(
        "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND sql LIKE '%gone_from_hidden%'"
    )
    writes = [
        " ".join(columns.split())
        for one in triggers
        for columns in re.findall(r"INTO gone_from_hidden\s*\(([^)]*)\)", str(one["sql"]))
    ]
    assert len(writes) > 10 and not [one for one in writes if "known" in one]
    assert not [
        one["name"] for one in triggers if re.search(r"SET\s+known|,\s*known =", one["sql"])
    ]


@pytest.mark.parametrize("way", ["file", "location", "library folder", "own hide, no place"])
@pytest.mark.parametrize("answered_first", [True, False])
async def test_a_file_once_not_known_and_then_hidden_is_held_whatever_is_answered(
    temp_db: Database, library_store: LibraryStore, way: str, answered_first: bool
) -> None:
    """On record with no place when the steps looked back, found again, hidden, then removed: what
    was in Hidden is known by then, and the answer is not about it."""
    db, admin, root, folder, file = temp_db, await create_user(temp_db, Role.ADMIN), *_ids()
    await db.execute("UPDATE users SET pin_hash = 'x' WHERE id = ?", (admin.id,))
    await _placed(db, root, folder, file)
    await db.execute(
        "INSERT INTO gone_from_hidden (user_id, kind, thing_id, known, held)"
        " VALUES (?, 'asset', ?, 0, 0)",
        (admin.id, file),
    )
    if answered_first:
        await gone_from_hidden.say_never_hidden(db)
    await hide(db, "asset", file, admin.id)
    if way == "own hide, no place":
        await db.execute("DROP TRIGGER gone_location_departs")
    if way == "library folder":
        await db.execute("DROP TRIGGER gone_location_departs")
        await db.execute("DELETE FROM library_roots WHERE id = ?", (root,))
    elif way != "file":
        await db.execute("DELETE FROM asset_locations")
    if way in ("location", "library folder"):
        # The hide goes too, so nothing but what was written then can say it.
        assert await _rows(db) == [("asset", file, 1)]
        await db.execute("DELETE FROM asset_user_state")
    await db.execute("DELETE FROM assets WHERE id = ?", (file,))

    await gone_from_hidden.say_never_hidden(db)
    await db.initialize_schema()
    held = await db.fetch_all("SELECT thing_id, known, held FROM gone_from_hidden")
    assert [tuple(one) for one in held] == [(file, 1, 1)]


# --- a library folder's files, whichever trigger comes to them ------------------------------------


@pytest.mark.parametrize("hidden", ["asset", "folder", "root"])
async def test_a_library_folders_files_are_written_down_before_anything_of_it_goes(
    temp_db: Database, library_store: LibraryStore, hidden: str
) -> None:
    """By the library folder's own trigger alone. What goes first after it, a hide or a location,
    is SQLite's to choose, and a verdict asked again without the hide says the file is shown."""
    db, admin, root, folder, file = temp_db, await create_user(temp_db, Role.ADMIN), *_ids()
    await _placed(db, root, folder, file)
    await hide(db, hidden, {"asset": file, "folder": folder, "root": root}[hidden], admin.id)
    await db.execute("DROP TRIGGER gone_location_departs")

    await db.execute("DELETE FROM library_roots WHERE id = ?", (root,))
    assert await _rows(db) == [
        ("asset", file, 1),
        *([("folder", one, 1) for one in sorted((root, folder))] if hidden == "root" else []),
        *([("folder", folder, 1)] if hidden == "folder" else []),
    ]


async def test_a_location_that_goes_by_itself_writes_its_file_down(
    temp_db: Database, library_store: LibraryStore
) -> None:
    """By the location's own trigger alone, and only as the last of them goes."""
    db, admin, root, folder, file = temp_db, await create_user(temp_db, Role.ADMIN), *_ids()
    await _placed(db, root, folder, file)
    await _located(db, root, folder, file, "b.jpg")
    await hide(db, "folder", folder, admin.id)
    await db.execute("DROP TRIGGER gone_root_departs")

    await db.execute("DELETE FROM asset_locations WHERE filename = 'a.jpg'")
    assert await _rows(db) == []
    await db.execute("DELETE FROM asset_locations WHERE filename = 'b.jpg'")
    assert await _rows(db) == [("asset", file, 1)]


def _ids() -> tuple[str, str, str]:
    return new_id(), new_id(), new_id()


async def _placed(db: Database, root: str, folder: str, file: str) -> None:
    await db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'Cove', '/cove', 0)",
        (root,),
    )
    await db.execute(
        "INSERT INTO folders (id, root_id, rel_path, name) VALUES (?, ?, 'tide', 'tide')",
        (folder, root),
    )
    await db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, 'one', 'image', 0)",
        (file,),
    )
    await _located(db, root, folder, file, "a.jpg")


async def _located(db: Database, root: str, folder: str, file: str, name: str) -> None:
    await db.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
        " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, 'tide/' || ?, ?, 0, 0)",
        (new_id(), file, root, folder, name, name),
    )
