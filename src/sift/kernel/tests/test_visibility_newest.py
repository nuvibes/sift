# SPDX-License-Identifier: AGPL-3.0-or-later
"""The newest file under each folder, kept beside its count: after every kind of write it is the
newest the user may see, or still to be found and read by a walk of that folder; the pages behind a
write find it; a level's order and covers read a row per folder at any size; and a library from
before it is filled a page at a time, taking up where a stop left it."""

from __future__ import annotations

import random
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access import (
    Repository,
    Role,
    Viewer,
    visibility,
    visibility_refill,
    visibility_settled,
)
from sift.kernel.access import visibility_by_media as bm
from sift.kernel.access import visibility_newest as vn
from sift.kernel.access.repository.folders import _NEWEST_FILE, _NEWEST_UNDER
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary, fixture_library
from sift.testing.library import hidden_row
from sift.testing.steps import Counted

Library = tuple[FixtureLibrary, Database]

#: The newest file under every folder by the facts, for one user and way of reading.
_TRUE = """
SELECT an.ancestor_id AS folder_id, a.id AS cover, a.added_at AS at
  FROM viewer_assets v
  JOIN assets a ON a.id = v.asset_id
  JOIN asset_locations l ON l.asset_id = a.id
  JOIN folder_ancestry an ON an.folder_id = l.folder_id
 WHERE v.user_id = ? AND (? = 1 OR v.concealed = 0)
 ORDER BY a.added_at, a.id
"""
_TO_FIND = "SELECT COUNT(*) AS n FROM viewer_entity_counts WHERE newest = '' OR newest_shown = ''"
_FOLDERS = "SELECT json_group_array(id) AS ids FROM folders"


@pytest.fixture(autouse=True)
def pages_by_hand(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)


@pytest.fixture
async def library(tmp_path: Path, built_library: Built) -> AsyncIterator[Library]:
    lib = await built_library(400, 7, tmp_path / "library.sqlite3")
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    try:
        yield lib, database
    finally:
        await database.close()


async def _reads_true(database: Database, users: tuple[str, ...], said: str) -> None:
    """The covers and the times of every folder, as each user reads them, are the facts' own."""
    row = await database.fetch_one(_FOLDERS)
    assert row is not None
    for user in users:
        for reveal in (0, 1):
            truth = {
                str(one["folder_id"]): (str(one["cover"]), int(one["at"]))
                for one in await database.fetch_all(_TRUE, (user, reveal))
            }
            asked = {"viewer": user, "reveal": reveal, "folder_ids": row["ids"]}
            covers = {
                str(one["folder_id"]): str(one["cover"])
                for one in await database.fetch_all(_NEWEST_FILE, asked)
                if one["cover"]
            }
            times = {
                str(one["folder_id"]): int(one["newest"])
                for one in await database.fetch_all(_NEWEST_UNDER, asked)
            }
            assert covers == {folder: held[0] for folder, held in truth.items()}, said
            assert times == {folder: held[1] for folder, held in truth.items()}, said


async def _exact(database: Database, said: str) -> None:
    async with database.write() as connection:
        found = await visibility.differences(connection)
    assert found == [], f"{said}: {found[:4]}"


async def _paged(database: Database) -> int:
    pages = 0
    while await visibility_refill.next_page(database):
        pages += 1
    left = await database.fetch_one(_TO_FIND)
    assert left is not None and left["n"] == 0
    return pages


async def test_the_newest_is_true_after_every_kind_of_write(library: Library) -> None:
    """Of the newest file itself wherever one can be named, since any other moves nothing."""
    lib, database = library
    rng = random.Random(5)
    users = (lib.admin, *lib.guests[:2])
    grant = (
        "INSERT OR REPLACE INTO acl_grants"
        " (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES (?, 'item', ?, ?, ?, 0)"
    )
    seen = 0
    for step in range(60):
        newest = await database.fetch_all(
            "SELECT DISTINCT newest AS id FROM viewer_entity_counts WHERE newest <> ''"
        )
        file = str(rng.choice(newest)["id"])
        folder = str(rng.choice(await database.fetch_all("SELECT id FROM folders"))["id"])
        user = rng.choice(users)
        moved = "UPDATE asset_locations SET folder_id = ?1, root_id = (SELECT root_id FROM folders"
        kind, (sql, params) = rng.choice(
            (
                ("hide", hidden_row("asset", file, user)),
                ("show", ("DELETE FROM asset_user_state WHERE user_id = ?", (user,))),
                ("restrict", (grant, (f"G{step:025d}", file, user, "restrict"))),
                ("share", (grant, (f"G{step:025d}", file, user, "share"))),
                ("ungrant", ("DELETE FROM acl_grants WHERE object_type = 'item'", ())),
                ("move", (moved + " WHERE id = ?1) WHERE asset_id = ?2", (folder, file))),
                ("no copy", ("DELETE FROM asset_locations WHERE asset_id = ?", (file,))),
                ("gone", ("DELETE FROM assets WHERE id = ?", (file,))),
                ("later", ("UPDATE assets SET added_at = 9000000000000 + ?", (step,))),
                ("earlier", ("UPDATE assets SET added_at = ? WHERE id = ?", (step, file))),
                ("hide a folder", hidden_row("folder", folder, user)),
                (
                    "folder moves",
                    (
                        "UPDATE folders SET parent_id = NULL WHERE id = ?",
                        (folder,),
                    ),
                ),
            )
        )
        if kind == "later":
            sql, params = sql + " WHERE id = ?", (step, file)
        # nosemgrep: sift-no-string-built-sql (the test's own statements and names)
        await database.execute(sql, params)
        said = f"{step}, {kind}"
        await _exact(database, said)
        await _reads_true(database, users, said)
        left = await database.fetch_one(_TO_FIND)
        assert left is not None
        if left["n"]:
            seen += 1
            if rng.random() < 0.5:
                assert await _paged(database) > 0
                await _exact(database, said + ", found")
                await _reads_true(database, users, said + ", found")
    assert seen > 10, "too few writes took a folder's newest"


async def test_a_file_only_filed_moves_no_folder(library: Library) -> None:
    """A tag, or a person found on a file, leaves every folder's newest as it was."""
    lib, database = library
    before = await database.fetch_all("SELECT object_id, newest FROM viewer_entity_counts")
    await database.execute(
        "INSERT OR IGNORE INTO asset_people (asset_id, person_id) VALUES (?, ?)",
        (lib.asset, lib.small_person),
    )
    after = await database.fetch_all(
        "SELECT object_id, newest FROM viewer_entity_counts WHERE newest IS NOT NULL"
    )
    held = [tuple(row) for row in before if row["newest"] is not None]
    assert sorted(tuple(row) for row in after) == sorted(held)


async def test_a_page_finds_a_folder_only_after_those_inside_it(library: Library) -> None:
    """Found one a page, every folder's is the true one from its page on: none is taken from what
    a folder inside it does not hold yet."""
    lib, database = library
    # A folder read before the one inside it, which holds its only file.
    held = await database.fetch_one("SELECT root_id FROM asset_locations LIMIT 1")
    assert held is not None
    async with database.write() as connection:
        for folder, parent in (("0A", None), ("0B", "0A")):
            await connection.execute(
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, ?, ?, ?, ?)",
                (folder, held["root_id"], parent, f"kelp {folder}", folder),
            )
        await connection.execute(
            "UPDATE asset_locations SET folder_id = '0B' WHERE asset_id = ?", (lib.asset,)
        )
    rows = (
        "SELECT object_id, newest FROM viewer_entity_counts"
        " WHERE kind = 'folder' AND user_id = ? ORDER BY 1"
    )
    truth = {
        str(row["object_id"]): row["newest"] for row in await database.fetch_all(rows, (lib.admin,))
    }
    assert truth["0A"] == truth["0B"] == lib.asset
    async with database.write() as connection:
        await connection.execute(
            "UPDATE viewer_entity_counts SET newest = '' WHERE kind = 'folder' AND user_id = ?",
            (lib.admin,),
        )
        while await vn.find_page(connection, 1):
            now = await connection.execute_fetchall(rows, (lib.admin,))
            found = {str(row["object_id"]): row["newest"] for row in now if row["newest"] != ""}
            assert found == {folder: truth[folder] for folder in found}


async def _hide_each(connection: Any, asset: str, user: str) -> None:
    await connection.execute(*hidden_row("asset", asset, user))


async def _keep_each(connection: Any, asset: str, user: str) -> None:
    await connection.execute(
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES (?, 'item', ?, ?, 'restrict', 0)",
        (new_id(), asset, user),
    )


async def _shown(database: Database, user: str) -> set[str]:
    rows = await database.fetch_all(
        "SELECT asset_id FROM viewer_assets WHERE user_id = ? AND concealed = 0", (user,)
    )
    return {str(row["asset_id"]) for row in rows}


async def _answered(database: Database, user: str) -> set[str]:
    """The files the folders' covers and their order by newest answer with, Hidden shut."""
    row = await database.fetch_one(_FOLDERS)
    assert row is not None
    asked = {"viewer": user, "reveal": 0, "folder_ids": row["ids"]}
    covers = {
        str(one["folder_id"]): str(one["cover"])
        for one in await database.fetch_all(_NEWEST_FILE, asked)
        if one["cover"]
    }
    # The order's times are the same files' own.
    for one in await database.fetch_all(_NEWEST_UNDER, asked):
        at = await database.fetch_one(
            "SELECT added_at FROM assets WHERE id = ?", (covers[str(one["folder_id"])],)
        )
        assert at is not None and at["added_at"] == one["newest"]
    return set(covers.values())


@pytest.mark.parametrize("left_from", [1_000, 250], ids=["counted", "left to the pages"])
@pytest.mark.parametrize("lose", [_hide_each, _keep_each])
async def test_no_folder_answers_with_a_file_just_lost(
    tmp_path: Path, built_library: Built, monkeypatch: pytest.MonkeyPatch, lose: Any, left_from: int
) -> None:
    """Files hidden or kept from two users in one write of many: before any page no read answers
    one, though a kept row names it; counted in the write, none does."""
    monkeypatch.setattr(visibility_settled, "LEFT_FROM", left_from)
    lib = await built_library(6_000, 7, tmp_path / "library.sqlite3")
    database = await _opened(lib.path)
    # Nothing is kept from an admin, so theirs are only ever hidden.
    users = (lib.admin if lose is _hide_each else lib.guests[0], lib.guests[-1])
    each = 600
    kept = (
        "SELECT user_id, object_id, newest, newest_shown FROM viewer_entity_counts"
        " WHERE kind = 'folder' AND user_id IN (?, ?)"
    )
    try:
        before = [tuple(row) for row in await database.fetch_all(kept, users)]
        async with database.write() as connection:
            for user in users:
                rows = await connection.execute_fetchall(
                    "SELECT v.asset_id FROM viewer_assets v JOIN assets a ON a.id = v.asset_id"
                    " WHERE v.user_id = ? AND v.concealed = 0 ORDER BY a.added_at DESC LIMIT ?",
                    (user, each),
                )
                files = [str(row["asset_id"]) for row in rows]
                assert len(files) == each
                for file in files:
                    await lose(connection, file, user)
        shown = {user: await _shown(database, user) for user in users}
        after = [tuple(row) for row in await database.fetch_all(kept, users)]
        named = [one for one in after if one[3] and one[3] not in shown[one[0]]]
        assert bool(named) == (left_from <= each)
        assert named or any(one[3] == "" for one in after), "no folder's newest is to be found"
        for user in users:
            assert await _answered(database, user) <= shown[user]
        await _reads_true(database, users, "to be found")

        # The rows as they were, naming the files lost: each is refused by the answer itself.
        assert any(one[3] and one[3] not in shown[one[0]] for one in before)
        put = (
            "UPDATE viewer_entity_counts SET newest = ?, newest_shown = ?"
            " WHERE kind = 'folder' AND user_id = ? AND object_id = ?"
        )
        async with database.write() as connection:
            for user, folder, newest, newest_shown in before:
                await connection.execute(put, (newest, newest_shown, user, folder))
        for user in users:
            assert await _answered(database, user) <= shown[user]
        await _reads_true(database, users, "named by the row")
        async with database.write() as connection:
            for user, folder, newest, newest_shown in after:
                await connection.execute(put, (newest, newest_shown, user, folder))
        await _paged(database)
        await _exact(database, "paged")
        await _reads_true(database, users, "paged")
    finally:
        await database.close()


@pytest.mark.parametrize("press", ["hide", "take back"])
async def test_no_folder_answers_with_a_file_of_a_library_folder_just_lost(
    tmp_path: Path, built_library: Built, press: str
) -> None:
    """A whole library folder hidden, or its share taken back: the user's counts are kept, and each
    folder's newest file is walked for where the row still names one just lost."""
    lib = await built_library(6_000, 7, tmp_path / "library.sqlite3")
    database = await _opened(lib.path)
    user = lib.guests[-1]
    root = await database.fetch_one(
        "SELECT root_id AS id FROM asset_locations GROUP BY root_id"
        " ORDER BY COUNT(DISTINCT asset_id) DESC LIMIT 1"
    )
    assert root is not None
    try:
        await database.execute(
            "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect,"
            " created_at) VALUES ('G', 'root', ?, ?, 'share', 0)",
            (root["id"], user),
        )
        await _paged(database)
        before = await _shown(database, user)
        if press == "hide":
            async with database.write() as connection:
                top = "SELECT id FROM folders WHERE root_id = ? AND parent_id IS NULL"
                for row in await connection.execute_fetchall(top, (root["id"],)):
                    await connection.execute(*hidden_row("folder", str(row["id"]), user))
        else:
            await database.execute("DELETE FROM acl_grants WHERE id = 'G'")
        now = await _shown(database, user)
        assert len(before - now) >= visibility_settled.OWED_FROM
        assert await _answered(database, user) <= now
        await _reads_true(database, (user,), press + ", still owed")
        await _paged(database)
        await _exact(database, press)
        await _reads_true(database, (user,), press)
    finally:
        await database.close()


async def _steps(path: Path, user: str, reveal: int) -> dict[str, int]:
    counted = Counted(path)
    try:
        ids = counted.connection.execute(
            "SELECT json_group_array(id) FROM (SELECT id FROM folders ORDER BY rel_path LIMIT 20)"
        ).fetchone()[0]
        made = {}
        for name, sql in (("covers", _NEWEST_FILE), ("times", _NEWEST_UNDER)):
            asked = {"viewer": user, "reveal": reveal, "folder_ids": ids}
            await counted.fetch_all(sql, asked)
            made[name] = counted.each[-1]
        return made
    finally:
        counted.connection.close()


async def test_a_level_of_folders_reads_a_row_a_folder_at_two_sizes(tmp_path: Path) -> None:
    made = []
    for files in (1_000, 4_000):
        lib = await fixture_library(files, 7, tmp_path / f"{files}.sqlite3")
        made.append(
            [await _steps(lib.path, user, 0) for user in (lib.admin, lib.guests[0])]
            + [await _steps(lib.path, lib.admin, 1)]
        )
    for one in (*made[0], *made[1]):
        assert max(one.values()) < 60 * 20, made


#: What a library at version 39 lacks.
_KINDS = [kind for fill in bm.BY_LINK_FILLS for kind in fill.sources]


def _back_to_39(path: Path) -> None:
    """The library as the version before left it: no kept newest, no count of the added kinds, the
    triggers of the time (dropped here, as the step writes them all anew)."""
    connection = sqlite3.connect(path)
    try:
        for name, _table, _ddl in visibility.triggers():
            connection.execute(f"DROP TRIGGER {name}")  # nosemgrep: sift-no-string-built-sql
        for column in vn.COLUMNS:
            # nosemgrep: sift-no-string-built-sql (the test's own statements and names)
            connection.execute(f"DROP INDEX ix_viewer_entity_counts_{column}")
            # nosemgrep: sift-no-string-built-sql
            connection.execute(f"ALTER TABLE viewer_entity_counts DROP COLUMN {column}")
        for fill in bm.BY_LINK_FILLS:
            connection.execute(f"DROP TABLE {fill.marker}")  # nosemgrep: sift-no-string-built-sql
        marks = ", ".join("?" for _ in _KINDS)
        for table in ("viewer_entity_counts", "viewer_wall_totals"):
            # nosemgrep: sift-no-string-built-sql (the test's own statements and names)
            connection.execute(f"DELETE FROM {table} WHERE kind IN ({marks})", _KINDS)  # noqa: S608
        connection.execute("UPDATE schema_version SET version = 39 WHERE component = 'visibility'")
        connection.commit()
    finally:
        connection.close()


async def _rows(database: Database) -> list[tuple[Any, ...]]:
    rows = await database.fetch_all(
        "SELECT * FROM viewer_entity_counts ORDER BY user_id, kind, object_id"
    )
    return [tuple(row) for row in rows]


async def _opened(path: Path) -> Database:
    database = Database(path, readers=1)
    await database.connect()
    await database.initialize_schema()
    return database


async def test_a_library_at_39_is_brought_to_the_same_rows_with_a_stop_half_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = await fixture_library(1_200, 7, tmp_path / "library.sqlite3")
    database = await _opened(lib.path)
    wanted = await _rows(database)
    await database.close()
    _back_to_39(lib.path)

    async def no_rebuild(_connection: object) -> None:
        raise AssertionError("the step rebuilt the stored answers")

    monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
    database = await _opened(lib.path)
    try:
        held = await database.fetch_one(
            "SELECT version FROM schema_version WHERE component = 'visibility'"
        )
        assert held is not None and held["version"] == visibility.VERSION
        left = await database.fetch_one(_TO_FIND)
        assert left is not None and left["n"] > 0, "the step itself reads no file"
        users = (lib.admin, *lib.guests[:2])
        await _reads_true(database, users, "before any page")
        # A page of each, then a stop; writes in between move only what is held.
        async with database.write() as connection:
            assert await vn.find_page(connection, 3) == 3
            # One that has held the writer long enough begins no other folder.
            assert await vn.find_page(connection, 3, within_ms=0) == 1
            assert await bm.fill_page(connection, 100, bm.BY_LINK) is True
        await database.execute(*hidden_row("asset", lib.asset, lib.admin))
        await _reads_true(database, users, "part way")
        await _exact(database, "part way")
    finally:
        await database.close()

    database = await _opened(lib.path)
    try:
        held = await database.fetch_one("SELECT upto, done FROM visibility_by_link")
        assert held is not None and held["upto"] and not held["done"], "it starts over"
        await database.execute("DELETE FROM asset_user_state WHERE asset_id = ?", (lib.asset,))
        await bm.fill_in_background(database)
        await _paged(database)
        await _exact(database, "filled")
        assert await _rows(database) == wanted
    finally:
        await database.close()


async def test_a_folder_never_waits_on_a_file_a_guest_is_not_shown(tmp_path: Path) -> None:
    """The guest's order and covers take as many steps however many files are added that they are
    not shown."""
    lib = await fixture_library(1_000, 7, tmp_path / "library.sqlite3")
    database = await _opened(lib.path)
    guest = Viewer(id=lib.guests[0], role=Role.GUEST, show_hidden=False)
    root = await database.fetch_one(
        "SELECT f.root_id, f.id FROM folders f WHERE NOT EXISTS (SELECT 1 FROM viewer_entity_counts"
        " c WHERE c.user_id = ? AND c.kind = 'folder' AND c.object_id = f.id) LIMIT 1",
        (guest.id,),
    )
    assert root is not None
    found = []
    try:
        for many in (0, 100, 200):
            async with database.write() as connection:
                for index in range(many):
                    made = f"UNSEEN{many:04d}{index:016d}"
                    await connection.execute(
                        "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
                        " VALUES (?, ?, 1, 'video', 9000000000000)",
                        (made, made),
                    )
                    await connection.execute(
                        "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                        " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                        (made, made, root["root_id"], root["id"], made, made),
                    )
            counted = Counted(lib.path)
            reads = Repository(cast(Any, counted), cast(Any, None))
            shown = await reads.visible_folders(guest)
            counted.steps = 0
            await reads.folder_covers(guest, [one.id for one in shown])
            await reads.facet_columns(guest, ("in", "acodec", "released", "duration", "photo_sets"))
            found.append(counted.steps)
            counted.connection.close()
    finally:
        await database.close()
    assert max(found) - min(found) < 40, found
