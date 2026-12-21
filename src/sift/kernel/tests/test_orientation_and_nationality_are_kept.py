# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Orientation and Nationality columns read counts kept per User, held to a recount by every
write that moves them and by a check at start; a guest's are over their files and the people on
them, and their read costs the same whatever hidden files hold."""

from __future__ import annotations

import random
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from typing import Any, cast

import pytest

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Effect,
    ObjectType,
    Repository,
    Viewer,
    Where,
    visibility,
    visibility_by_media,
)
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors

pytestmark = pytest.mark.integration


class _Counted:
    """A plain connection that counts the statement steps every read takes."""

    def __init__(self, path: Any) -> None:
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.steps = 0
        self.connection.set_progress_handler(self._step, 1)

    def _step(self) -> int:
        self.steps += 1
        return 0

    async def fetch_all(self, statement: Any, params: Any = ()) -> list[Any]:
        return self.connection.execute(getattr(statement, "sql", statement), params).fetchall()

    async def fetch_one(self, statement: Any, params: Any = ()) -> Any:
        rows = await self.fetch_all(statement, params)
        return rows[0] if rows else None


async def _file(db: Database, width: int | None = None, height: int | None = None) -> str:
    """A file with one copy, in a folder every file here shares."""
    asset = new_id()
    await db.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, added_at, width, height)"
        " VALUES (?, ?, 1, 'image', 0, ?, ?)",
        (asset, "digest-" + asset, width, height),
    )
    await db.execute(
        "INSERT OR IGNORE INTO library_roots (id, name, abs_path, created_at)"
        " VALUES ('root', 'root', '/root', 0)"
    )
    await db.execute(
        "INSERT OR IGNORE INTO folders (id, root_id, rel_path, name)"
        " VALUES ('folder', 'root', 'folder', 'folder')"
    )
    await db.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
        " first_seen_at, last_seen_at) VALUES (?, ?, 'root', 'folder', ?, 'f', 0, 0)",
        (new_id(), asset, "folder/" + asset),
    )
    return asset


async def _person(db: Database, country: str | None, files: list[str]) -> str:
    person = new_id()
    await db.execute(
        "INSERT INTO people (id, name, name_sort, created_at, country) VALUES (?, ?, ?, 0, ?)",
        (person, "p " + person, "p " + person, country),
    )
    for asset in files:
        await db.execute(
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (asset, person)
        )
    return person


async def _column(access: Repository, viewer: Viewer, facet: str) -> dict[str, int]:
    return {one.value: one.count for one in await access.facet_counts(viewer, facet, limit=200)}


async def _in_step(db: Database) -> None:
    async with db.write() as connection:
        assert await visibility.differences(connection) == []


async def test_the_orientation_column_is_a_recount_after_files_come_turn_and_go(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    wide = [await _file(temp_db, 1920, 1080) for _ in range(3)]
    tall = [await _file(temp_db, 1080, 1920) for _ in range(2)]
    await _file(temp_db, 500, 500)
    await _file(temp_db)
    assert await _column(access, actors.admin, "orientation") == {
        "landscape": 3,
        "portrait": 2,
        "square": 1,
    }
    # A file measured again on its side changes its word.
    await temp_db.execute("UPDATE assets SET width = 1080, height = 1920 WHERE id = ?", (wide[0],))
    await temp_db.execute("DELETE FROM assets WHERE id = ?", (tall[0],))
    assert await _column(access, actors.admin, "orientation") == {
        "landscape": 2,
        "portrait": 2,
        "square": 1,
    }
    await _in_step(temp_db)


_IMAGES = AssetFilter(where=AllOf((Where("media_type", ("image",)),)))


async def _steps(
    db: Database,
    viewer: Viewer,
    facet: str,
    among: list[str] | None = None,
    asked: AssetFilter | None = None,
) -> Any:
    counted = _Counted(db.path)
    try:
        reads = FileReads(cast(Any, counted), cast(Any, None))
        if among is None:
            column = await reads.facet_counts(viewer, facet, limit=200)
        else:
            column = await reads.facet_values_among(
                viewer, facet, among, asset_filter=asked or AssetFilter(), limit=200
            )
        return counted.steps, sorted((one.value, one.count) for one in column)
    finally:
        counted.connection.close()


async def test_the_orientation_column_reads_its_kept_counts_not_the_files(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    for _ in range(5):
        await _file(temp_db, 1920, 1080)
    few = await _steps(temp_db, actors.admin, "orientation")
    for _ in range(200):
        await _file(temp_db, 1920, 1080)
    many = await _steps(temp_db, actors.admin, "orientation")
    assert many[0] == few[0]
    assert many[1] == [("landscape", 205)]


async def _countries(db: Database, access: Repository, actors: Actors) -> dict[str, Any]:
    """250 nationalities over 250 people, one file each and more for the first; a guest shared the
    files of every person but the last, whose nationality nobody else holds."""
    files = [await _file(db) for _ in range(260)]
    people = []
    for n in range(250):
        code = f"Q{n:03d}"
        people.append(await _person(db, code, files[n : n + 1] + (files[250:] if n == 0 else [])))
    for person in people[:-1]:
        await access.grant(ObjectType.PERSON, person, actors.guest.id, Effect.SHARE)
    return {"files": files, "people": people}


async def test_a_nationality_past_the_first_200_is_found_by_its_code(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await _countries(temp_db, access, actors)
    column = await _column(access, actors.admin, "nationality")
    assert len(column) == 200 and "Q248" not in column
    found = await access.facet_values_among(actors.admin, "nationality", ["q248", "Q000"])
    assert [(one.value, one.count) for one in found] == [("Q000", 11), ("Q248", 1)]
    # The guest is never told the nationality only a person they are not shown holds.
    theirs = await access.facet_values_among(actors.guest, "nationality", ["Q249", "Q248"])
    assert [(one.value, one.count) for one in theirs] == [("Q248", 1)]
    # Under another filter the files it keeps are walked, kept to the codes asked.
    walked = await access.facet_values_among(
        actors.guest, "nationality", ["Q249", "Q001"], asset_filter=_IMAGES
    )
    assert [(one.value, one.count) for one in walked] == [("Q001", 1)]


async def test_a_guests_nationality_search_costs_the_same_whatever_hidden_people_hold(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await _countries(temp_db, access, actors)
    hidden = [await _file(temp_db) for _ in range(40)]
    first, second = await _person(temp_db, "Q248", hidden), await _person(temp_db, "Q002", hidden)
    codes = ["Q249", "Q001"]
    before = [
        await _steps(temp_db, actors.guest, "nationality", codes),
        await _steps(temp_db, actors.guest, "nationality", codes, _IMAGES),
        await _steps(temp_db, actors.guest, "nationality"),
    ]
    # The same people, now holding the nationalities asked: the same rows, other values.
    await temp_db.execute("UPDATE people SET country = 'Q249' WHERE id = ?", (first,))
    await temp_db.execute("UPDATE people SET country = 'Q001' WHERE id = ?", (second,))
    assert [
        await _steps(temp_db, actors.guest, "nationality", codes),
        await _steps(temp_db, actors.guest, "nationality", codes, _IMAGES),
        await _steps(temp_db, actors.guest, "nationality"),
    ] == before
    admin = await access.facet_values_among(actors.admin, "nationality", ["Q249", "Q001"])
    assert sorted((one.value, one.count) for one in admin) == [("Q001", 41), ("Q249", 41)]


async def test_the_nationality_counts_follow_a_person_changed_merged_and_removed(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    library = await _countries(temp_db, access, actors)
    people, files = library["people"], library["files"]
    await temp_db.execute("UPDATE people SET country = 'Q001' WHERE id = ?", (people[2],))
    await temp_db.execute("UPDATE people SET country = NULL WHERE id = ?", (people[3],))
    # Merged: the files moved to the one kept, the other removed.
    await temp_db.execute(
        "UPDATE OR IGNORE asset_people SET person_id = ? WHERE person_id = ?",
        (people[4], people[5]),
    )
    await temp_db.execute("DELETE FROM people WHERE id = ?", (people[5],))
    await temp_db.execute("DELETE FROM people WHERE id = ?", (people[6],))
    await temp_db.execute("DELETE FROM assets WHERE id = ?", (files[7],))
    found = await access.facet_values_among(
        actors.admin, "nationality", ["Q001", "Q003", "Q004", "Q005", "Q006", "Q007"]
    )
    assert [(one.value, one.count) for one in found] == [("Q001", 2), ("Q004", 2)]
    await _in_step(temp_db)


async def test_a_kept_count_out_of_step_at_start_is_made_again(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await _countries(temp_db, access, actors)
    await _file(temp_db, 10, 20)
    assert await visibility_by_media.columns_whole(temp_db)
    await temp_db.execute(
        "UPDATE viewer_entity_counts SET permitted = permitted + 1 WHERE kind = 'orientation'"
    )
    # Told by what is kept, not by the log: another test's logging setup outlives it in a worker.
    await visibility_by_media.check_columns(temp_db)
    await visibility_by_media.check_columns(temp_db)
    assert await visibility_by_media.columns_whole(temp_db)
    assert await _column(access, actors.admin, "orientation") == {"portrait": 1}
    await _in_step(temp_db)


async def test_a_set_dropped_to_be_filled_again_is_not_read_as_whole_meanwhile(
    temp_db: Database, access: Repository, actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _countries(temp_db, access, actors)
    await _file(temp_db, 10, 20)
    assert await access._whole(visibility_by_media.COLUMN_WHOLE_NOW)
    await temp_db.execute(
        "UPDATE viewer_entity_counts SET permitted = permitted + 1 WHERE kind = 'orientation'"
    )

    async def not_yet(database: Database) -> None:
        return None

    monkeypatch.setattr(visibility_by_media, "fill_in_background", not_yet)
    await visibility_by_media.check_columns(temp_db)

    assert not await access._whole(visibility_by_media.COLUMN_WHOLE_NOW)


async def test_random_writes_leave_every_kept_count_a_recount(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    """Imports, moves, deletes, a folder moved under another and a library folder removed, in a
    seeded order: nothing kept is out of step after any of them."""
    rng = random.Random(1221)
    roots = [new_id(), new_id()]
    folders: list[tuple[str, str]] = []
    for root in roots:
        await temp_db.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)",
            (root, root, "/" + root),
        )
    for chain, root in enumerate((roots[0], roots[0], roots[1])):
        parent = None
        for depth in range(3):
            folder = new_id()
            await temp_db.execute(
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, ?, ?, ?, ?)",
                (folder, root, parent, f"{chain}/{depth}", f"f{depth}"),
            )
            folders.append((root, folder))
            parent = folder
    files: list[str] = []
    for step in range(60):
        move = rng.choice(("import", "import", "move", "delete", "turn", "country"))
        if move == "import" or not files:
            root, folder = rng.choice(folders)
            asset = await _file(temp_db, rng.choice((10, 20)), rng.choice((10, 20)))
            await temp_db.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, 'f', 0, 0)",
                (new_id(), asset, root, folder, f"{folder}/{step}"),
            )
            await _person(temp_db, rng.choice(("AA", "BB", None)), [asset])
            files.append(asset)
        elif move == "move":
            root, folder = rng.choice(folders)
            await temp_db.execute(
                "UPDATE asset_locations SET root_id = ?, folder_id = ? WHERE asset_id = ?",
                (root, folder, rng.choice(files)),
            )
        elif move == "delete":
            await temp_db.execute("DELETE FROM assets WHERE id = ?", (files.pop(),))
        elif move == "turn":
            await temp_db.execute(
                "UPDATE assets SET width = height, height = width WHERE id = ?",
                (rng.choice(files),),
            )
        else:
            await temp_db.execute(
                "UPDATE people SET country = ? WHERE id IN (SELECT person_id FROM asset_people"
                " WHERE asset_id = ?)",
                (rng.choice(("AA", "CC")), rng.choice(files)),
            )
    await _in_step(temp_db)
    # A top folder moved under another tree's leaf, then the second library removed.
    await temp_db.execute(
        "UPDATE folders SET parent_id = ? WHERE id = ?", (folders[2][1], folders[3][1])
    )
    await _in_step(temp_db)
    await temp_db.execute("DELETE FROM library_roots WHERE id = ?", (roots[1],))
    await _in_step(temp_db)
