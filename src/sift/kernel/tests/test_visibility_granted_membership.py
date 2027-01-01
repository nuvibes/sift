# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file given to or taken from a tag, a person or a collection that somebody is shared, kept
from or hides: its row reads the counts over that one table and records the file, and every
User's answer for it is decided once, when the write ends. Whatever a long run of writes does, the
stored answers and every count equal fresh ones after each; a guest is shown exactly the files the
rule gives them; nothing in a write reads an answer still undecided; and such a filing costs near
what a plain one does."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import (
    Repository,
    Role,
    Viewer,
    default_covers,
    visibility,
    visibility_refill,
    visibility_settled,
)
from sift.kernel.db import Connection, Database, StatementRun, statement_budget
from sift.kernel.db_library import execute_blocking
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary, fixture_library
from sift.testing.fixtures import Actors, World, create_user, hide
from sift.testing.library import hidden_row

_Statement = tuple[str, tuple[Any, ...]]

_MAKE = {
    "tag": "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
    "person": "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
    "collection": "INSERT INTO collections (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
}
_UNMAKE = {
    "tag": "DELETE FROM tags WHERE id = ?",
    "person": "DELETE FROM people WHERE id = ?",
    "collection": "DELETE FROM collections WHERE id = ?",
}
_THINGS = {
    "tag": "SELECT id FROM tags ORDER BY id",
    "person": "SELECT id FROM people ORDER BY id",
    "collection": "SELECT id FROM collections ORDER BY id",
}
_FILED = {
    "tag": "SELECT asset_id, tag_id FROM asset_tags ORDER BY asset_id, tag_id",
    "person": "SELECT asset_id, person_id FROM asset_people ORDER BY asset_id, person_id",
    "collection": (
        "SELECT asset_id, collection_id FROM collection_items ORDER BY asset_id, collection_id"
    ),
}
_FILE = {
    "tag": "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
    "person": "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
    "collection": "INSERT INTO collection_items (asset_id, collection_id) VALUES (?, ?)",
}
_FILE_AGAIN = {
    "tag": "INSERT OR IGNORE INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
    "person": "INSERT OR IGNORE INTO asset_people (asset_id, person_id) VALUES (?, ?)",
    "collection": "INSERT OR IGNORE INTO collection_items (asset_id, collection_id) VALUES (?, ?)",
}
_UNFILE = {
    "tag": "DELETE FROM asset_tags WHERE asset_id = ? AND tag_id = ?",
    "person": "DELETE FROM asset_people WHERE asset_id = ? AND person_id = ?",
    "collection": "DELETE FROM collection_items WHERE asset_id = ? AND collection_id = ?",
}
_TO_ANOTHER_FILE = {
    "tag": "UPDATE OR IGNORE asset_tags SET asset_id = ? WHERE asset_id = ? AND tag_id = ?",
    "person": "UPDATE OR IGNORE asset_people SET asset_id = ? WHERE asset_id = ? AND person_id = ?",
    "collection": (
        "UPDATE OR IGNORE collection_items SET asset_id = ? WHERE asset_id = ?"
        " AND collection_id = ?"
    ),
}
_TO_ANOTHER_THING = {
    "tag": "UPDATE OR IGNORE asset_tags SET tag_id = ? WHERE asset_id = ? AND tag_id = ?",
    "person": "UPDATE OR IGNORE asset_people SET person_id = ? WHERE asset_id = ? AND person_id = ?",
    "collection": (
        "UPDATE OR IGNORE collection_items SET collection_id = ? WHERE asset_id = ?"
        " AND collection_id = ?"
    ),
}
_GRANT = (
    "INSERT OR IGNORE INTO acl_grants"
    " (id, object_type, object_id, subject_user_id, effect, created_at) VALUES (?, ?, ?, ?, ?, 0)"
)
_GRANTS = (
    "SELECT id, effect FROM acl_grants WHERE object_type IN ('tag', 'person', 'collection',"
    " 'item', 'folder') ORDER BY id"
)
_UNGRANT = "DELETE FROM acl_grants WHERE id = ?"
_TURNED = "UPDATE OR IGNORE acl_grants SET effect = ? WHERE id = ?"
_ROLE = "UPDATE users SET role = CASE role WHEN 'admin' THEN 'guest' ELSE 'admin' END WHERE id = ?"
_FILES = "SELECT id FROM assets ORDER BY id"
_FOLDERS = "SELECT id FROM folders ORDER BY id"
_GONE = "DELETE FROM assets WHERE id = ?"

#: What a write may leave behind for the next one: nothing.
_SCRATCH = (
    "SELECT 'pending', COUNT(*) FROM visibility_pending"
    " UNION ALL SELECT 'places', COUNT(*) FROM visibility_places"
    " UNION ALL SELECT 'decided', COUNT(*) FROM visibility_decided"
    " UNION ALL SELECT 'moved', COUNT(*) FROM visibility_moved"
    " UNION ALL SELECT 'owed', COUNT(*) FROM visibility_owed"
    " UNION ALL SELECT 'members', COUNT(*) FROM visibility_members"
    " UNION ALL SELECT 'undecided', COUNT(*) FROM visibility_undecided"
    " UNION ALL SELECT 'read', COUNT(*) FROM visibility_read"
    " UNION ALL SELECT 'covers owed', COUNT(*) FROM default_cover_owed"
)
_STORED = (
    "SELECT user_id, asset_id, concealed FROM viewer_assets ORDER BY user_id, asset_id",
    "SELECT * FROM viewer_stats ORDER BY user_id",
    "SELECT * FROM viewer_entity_counts ORDER BY user_id, kind, object_id",
    "SELECT * FROM viewer_pair_counts ORDER BY user_id, kind_a, id_a, kind_b, id_b",
)

_KINDS = ("tag", "person", "collection")


class _Stopped(Exception):
    """Raised inside a write to roll it back."""


@dataclass
class _Run:
    """One seeded run over a library: its draws, and the ids it makes."""

    lib: FixtureLibrary
    database: Database
    rng: random.Random
    seed: int
    made: int = 0
    gone: int = 0

    def new(self) -> str:
        self.made += 1
        return f"MADE{self.seed:04d}{self.made:018d}"

    async def ids(self, sql: str) -> list[str]:
        return [str(row[0]) for row in await self.database.fetch_all(sql)]

    async def one_change(self) -> list[_Statement]:
        """One change of the kind a person makes, as the statements that make it."""
        rng, kind = self.rng, self.rng.choice(_KINDS)
        files = await self.ids(_FILES)
        things = await self.ids(_THINGS[kind])
        filed = [tuple(row) for row in await self.database.fetch_all(_FILED[kind])]
        users = (self.lib.admin, *self.lib.guests)
        draw = rng.random()
        if draw < 0.30 or not filed:
            statement = _FILE_AGAIN if rng.random() < 0.2 else _FILE
            if statement is _FILE:
                held = set(filed)
                for _ in range(20):
                    pair = (rng.choice(files), rng.choice(things))
                    if pair not in held:
                        return [(_FILE[kind], pair)]
            return [(_FILE_AGAIN[kind], (rng.choice(files), rng.choice(things)))]
        if draw < 0.45:
            return [(_UNFILE[kind], rng.choice(filed))]
        if draw < 0.52:
            file, thing = rng.choice(filed)
            return [(_TO_ANOTHER_FILE[kind], (rng.choice(files), file, thing))]
        if draw < 0.58:
            file, thing = rng.choice(filed)
            return [(_TO_ANOTHER_THING[kind], (rng.choice(things), file, thing))]
        if draw < 0.70:
            what = rng.choice((*_KINDS, "item", "folder"))
            if what == "item":
                named = rng.choice(files)
            elif what == "folder":
                named = rng.choice(await self.ids(_FOLDERS))
            else:
                named = rng.choice(await self.ids(_THINGS[what]))
            effect = "share" if rng.random() < 0.7 else "restrict"
            return [(_GRANT, (self.new(), what, named, rng.choice(self.lib.guests), effect))]
        if draw < 0.78:
            grants = await self.database.fetch_all(_GRANTS)
            if not grants:
                return []
            grant = rng.choice(grants)
            if rng.random() < 0.3:
                turned = "restrict" if grant["effect"] == "share" else "share"
                return [(_TURNED, (turned, grant["id"]))]
            return [(_UNGRANT, (grant["id"],))]
        if draw < 0.92:
            what = rng.choice((*_KINDS, "asset"))
            named = rng.choice(files if what == "asset" else await self.ids(_THINGS[what]))
            return [hidden_row(what, named, rng.choice(users), hidden=rng.random() < 0.7)]
        if draw < 0.96:
            made = self.new()
            return [(_MAKE[kind], (made, "made " + made, "made " + made))]
        if draw < 0.975 and len(things) > 4:
            return [(_UNMAKE[kind], (rng.choice(things),))]
        if draw < 0.985:
            return [(_ROLE, (self.lib.guests[4],))]
        if self.gone < 12 and len(files) > 40:
            self.gone += 1
            return [(_GONE, (rng.choice(files),))]
        return []

    async def one_write(self) -> tuple[str, list[_Statement]]:
        """The next write: one change, several in one write, or one stopped half way."""
        draw = self.rng.random()
        if draw < 0.55:
            return "one", await self.one_change()
        statements: list[_Statement] = []
        removed: set[Any] = set()
        for _ in range(self.rng.randrange(2, 9)):
            for sql, params in await self.one_change():
                # Each is drawn from the library as it stood: one naming a thing or a file an
                # earlier change of this write removed, or drawn twice, is left out.
                if removed.isdisjoint(params) and (sql, params) not in statements:
                    statements.append((sql, params))
                if sql == _GONE or sql in _UNMAKE.values():
                    removed.update(params)
        return ("stopped" if draw > 0.9 else "several"), statements


async def _undecided(connection: Connection) -> int:
    rows = await connection.execute_fetchall("SELECT COUNT(*) FROM visibility_undecided")
    return int(next(iter(rows))[0])


async def _stored(database: Database) -> list[list[tuple[Any, ...]]]:
    return [[tuple(row) for row in await database.fetch_all(sql)] for sql in _STORED]


async def _nothing_left(database: Database, said: str) -> None:
    left = {str(row[0]): int(row[1]) for row in await database.fetch_all(_SCRATCH)}
    assert not any(left.values()), f"{said}: left for the next write {left}"


async def _exact(database: Database, said: str) -> None:
    async with database.write() as connection:
        found = await visibility.differences(connection)
    assert found == [], f"{said}: {found[:6]}"


async def _set_up(run: _Run) -> None:
    """A guest with an item share, one with a folder share, one kept from a tag, one kept from a
    person, and things hidden by a guest and by the admin; the library's own grants give each
    guest whole roots, a tag, a person and a collection."""
    lib, database, rng = run.lib, run.database, run.rng
    files, folders = await run.ids(_FILES), await run.ids(_FOLDERS)
    tags, people = await run.ids(_THINGS["tag"]), await run.ids(_THINGS["person"])
    collections = await run.ids(_THINGS["collection"])
    first = [
        (_GRANT, (run.new(), "item", rng.choice(files), lib.guests[0], "share")),
        (_GRANT, (run.new(), "folder", rng.choice(folders), lib.guests[1], "share")),
        (_GRANT, (run.new(), "tag", rng.choice(tags), lib.guests[2], "restrict")),
        (_GRANT, (run.new(), "collection", rng.choice(collections), lib.guests[3], "share")),
        (_GRANT, (run.new(), "person", rng.choice(people), lib.guests[4], "restrict")),
        hidden_row("tag", rng.choice(tags), lib.guests[0]),
        hidden_row("collection", rng.choice(collections), lib.guests[0]),
        hidden_row("tag", rng.choice(tags), lib.admin),
        hidden_row("person", rng.choice(people), lib.guests[1]),
    ]
    async with database.write() as connection:
        for sql, params in first:
            await connection.execute(sql, params)
    await _exact(database, f"seed {run.seed}, set up")


#: Each seed's writes; the eight seeds make 2,080.
WRITES = 260


@pytest.mark.parametrize("seed", [11, 23, 37, 41, 53, 67, 79, 97])
async def test_every_write_of_a_long_run_ends_as_a_fresh_count_would(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seed: int
) -> None:
    """Filings, un-filings, moves, shares, restricts, hides, things and files made and removed,
    several in one write and writes stopped half way: after every one of them the stored answers,
    every count and the scratch tables are what a rebuild from the facts gives."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    # Counted in the write itself, as a small one is.
    monkeypatch.setattr(visibility_settled, "LEFT_FROM", 1_000)
    lib = await fixture_library(140, seed, tmp_path / "library.sqlite3")
    database = Database(lib.path, readers=1)
    await database.connect()
    try:
        await database.initialize_schema()
        run = _Run(lib, database, random.Random(seed), seed)
        await _set_up(run)
        kinds: dict[str, int] = {}
        decided_at_the_end = 0
        for step in range(WRITES):
            how, statements = await run.one_write()
            said = f"seed {seed}, write {step} ({how}): {statements}"
            kinds[how] = kinds.get(how, 0) + 1
            before = await _stored(database) if how == "stopped" else None
            try:
                async with database.write() as connection:
                    for sql, params in statements:
                        await connection.execute(sql, params)
                    decided_at_the_end += await _undecided(connection) > 0
                    if how == "stopped":
                        raise _Stopped
            except _Stopped:
                assert await _stored(database) == before, said
            await _nothing_left(database, said)
            await _exact(database, said)
        assert min(kinds.get(how, 0) for how in ("one", "several", "stopped")) > 5, kinds
        assert decided_at_the_end > 20, decided_at_the_end
    finally:
        await database.close()


# --- what a guest is shown


async def _shown(access: Repository, viewer: Viewer, files: Sequence[str]) -> set[str]:
    return await access.visible_of(viewer, list(files))


async def _more_files(
    database: Database, world: World, how_many: int, media: str = "video"
) -> list[str]:
    """Files in the second root, each with a copy there: no grant of the first root reaches them."""
    made = []
    for index in range(how_many):
        asset_id = f"FILE{index:022d}"
        await database.execute(
            "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
            " VALUES (?, ?, 1, ?, 0)",
            (asset_id, "digest-more-" + asset_id, media),
        )
        await database.execute(
            "INSERT INTO asset_locations"
            " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
            " VALUES (?, ?, ?, NULL, ?, ?, 0, 0)",
            ("COPY" + asset_id[4:], asset_id, world.root_two, f"clip-{index}.mp4", "clip.mp4"),
        )
        made.append(asset_id)
    return made


@pytest.mark.parametrize("kind", _KINDS)
async def test_a_guest_is_shown_exactly_the_files_filed_under_what_they_are_shared(
    temp_db: Database, access: Repository, world: World, actors: Actors, kind: str
) -> None:
    """Six files nobody shared; three filed, in one write, under a thing the guest is shared: the
    guest is shown those three and no other. One taken back in a later write is not shown again,
    and one moved to another file takes the showing with it."""
    files = await _more_files(temp_db, world, 6)
    thing = "THING" + kind.upper().ljust(21, "0")
    await temp_db.execute(_MAKE[kind], (thing, "shared " + kind, "shared " + kind))
    await temp_db.execute(_GRANT, ("GRANT" + "0" * 21, kind, thing, actors.guest.id, "share"))
    assert await _shown(access, actors.guest, files) == set()
    async with temp_db.write() as connection:
        for one in files[:3]:
            await connection.execute(_FILE[kind], (one, thing))
    assert await _shown(access, actors.guest, files) == set(files[:3])
    assert await _shown(access, actors.admin, files) == set(files)
    await _exact(temp_db, "filed")
    await temp_db.execute(_UNFILE[kind], (files[0], thing))
    assert await _shown(access, actors.guest, files) == set(files[1:3])
    await temp_db.execute(_TO_ANOTHER_FILE[kind], (files[5], files[1], thing))
    assert await _shown(access, actors.guest, files) == {files[2], files[5]}
    await _exact(temp_db, "taken back and moved")


@pytest.mark.parametrize("kind", _KINDS)
async def test_a_file_filed_under_what_a_guest_hides_or_is_kept_from_leaves_their_wall(
    temp_db: Database, access: Repository, world: World, actors: Actors, kind: str
) -> None:
    """The guest is shared the whole root. Two files filed under a thing they hide go behind
    Hidden for them alone: gone with it shut, back with it open. Two filed under a thing they are
    kept from are shown to them in neither. Taken off again, each comes back."""
    files = await _more_files(temp_db, world, 6)
    await temp_db.execute(
        _GRANT, ("GRANT" + "0" * 21, "root", world.root_two, actors.guest.id, "share")
    )
    hidden, kept = "HIDES" + kind.upper().ljust(21, "0"), "KEPTS" + kind.upper().ljust(21, "0")
    await temp_db.execute(_MAKE[kind], (hidden, "hidden " + kind, "hidden " + kind))
    await temp_db.execute(_MAKE[kind], (kept, "kept " + kind, "kept " + kind))
    await hide(temp_db, kind, hidden, actors.guest.id)
    await temp_db.execute(_GRANT, ("GRANT" + "1" * 21, kind, kept, actors.guest.id, "restrict"))
    open_hidden = replace(actors.guest, show_hidden=True)
    assert await _shown(access, actors.guest, files) == set(files)
    async with temp_db.write() as connection:
        for one in files[:2]:
            await connection.execute(_FILE[kind], (one, hidden))
        for one in files[2:4]:
            await connection.execute(_FILE[kind], (one, kept))
    assert await _shown(access, actors.guest, files) == set(files[4:])
    assert await _shown(access, open_hidden, files) == set(files[:2]) | set(files[4:])
    assert await _shown(access, actors.admin, files) == set(files)
    await _exact(temp_db, "filed")
    async with temp_db.write() as connection:
        await connection.execute(_UNFILE[kind], (files[0], hidden))
        await connection.execute(_UNFILE[kind], (files[2], kept))
    assert await _shown(access, actors.guest, files) == {files[0], files[2], *files[4:]}
    await _exact(temp_db, "taken off")


async def test_a_write_stopped_after_a_filing_leaves_nothing_for_the_next(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    """A filing under a shared tag, then the write fails: the guest is shown nothing more, the
    scratch tables are empty, and the next write's counts are exact."""
    files = await _more_files(temp_db, world, 4)
    await temp_db.execute(_GRANT, ("GRANT" + "0" * 21, "tag", world.tag, actors.guest.id, "share"))
    before = await _stored(temp_db)
    with pytest.raises(_Stopped):
        async with temp_db.write() as connection:
            for one in files:
                await connection.execute(_FILE["tag"], (one, world.tag))
            raise _Stopped
    assert await _stored(temp_db) == before
    assert await _shown(access, actors.guest, files) == set()
    await _nothing_left(temp_db, "stopped")
    await temp_db.execute(_FILE["tag"], (files[0], world.tag))
    assert await _shown(access, actors.guest, files) == {files[0]}
    await _nothing_left(temp_db, "the next write")
    await _exact(temp_db, "the next write")


_AROUND = (
    "SELECT id FROM (SELECT id FROM assets WHERE id <= :at ORDER BY id DESC LIMIT 3)"
    " UNION ALL SELECT id FROM (SELECT id FROM assets WHERE id > :at ORDER BY id LIMIT 3)"
)


async def test_a_filing_on_both_sides_of_a_refill_ends_exact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, built_library: Built
) -> None:
    """While a User's counts are being made again a page at a time, files on each side of the
    page reached are given a tag somebody is shared, kept from or hides, and some taken back:
    once the pages are through, every answer and count is a fresh one."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await built_library(7_000, 7, tmp_path / "library.sqlite3", one_root=0.75)
    database = Database(lib.path, readers=1)
    await database.connect()
    try:
        await database.initialize_schema()
        # An admin made a guest and an admin again is filed, then counted, from nothing.
        for role in ("guest", "admin"):
            await database.execute("UPDATE users SET role = ? WHERE id = ?", (role, lib.admin))
        reached = None
        while reached is None or not reached["after"]:
            assert await visibility_refill.next_page(database)
            reached = await database.fetch_one("SELECT after FROM visibility_refill")
        files = [str(row["id"]) for row in await database.fetch_all(_AROUND, {"at": reached[0]})]
        assert len(files) == 6
        for number, how in enumerate(("share", "restrict", "hidden")):
            tag = f"TAG{number:023d}"
            await database.execute(_MAKE["tag"], (tag, how, how))
            if how == "hidden":
                await hide(database, "tag", tag, lib.admin)
            else:
                await database.execute(
                    _GRANT, (f"GRANT{number:021d}", "tag", tag, lib.guests[0], how)
                )
            async with database.write() as connection:
                for one in files:
                    await connection.execute(_FILE["tag"], (one, tag))
                assert await _undecided(connection) == 6
            async with database.write() as connection:
                for one in (files[0], files[3]):
                    await connection.execute(_UNFILE["tag"], (one, tag))
        while await visibility_refill.next_page(database):
            pass
        await _nothing_left(database, "after the refill")
        await _exact(database, "after the refill")
    finally:
        await database.close()


# --- nothing in a write reads an answer still undecided

_ANSWER = "SELECT concealed FROM viewer_assets WHERE user_id = ? AND asset_id = ?"


async def test_the_commit_hook_decides_what_a_filing_left(
    temp_db: Database, world: World, actors: Actors
) -> None:
    """Inside the write the file is recorded and the guest's answer not yet there; the hook that
    moves the counts decides it first, and leaves nothing recorded and nothing to fold."""
    (file,) = await _more_files(temp_db, world, 1)
    await temp_db.execute(_GRANT, ("GRANT" + "0" * 21, "tag", world.tag, actors.guest.id, "share"))
    async with temp_db.write() as connection:
        await connection.execute(_FILE["tag"], (file, world.tag))
        assert await _undecided(connection) == 1
        assert not await connection.execute_fetchall(_ANSWER, (actors.guest.id, file))
        await visibility_settled.move_counts_once(connection)
        assert await _undecided(connection) == 0
        answer = await connection.execute_fetchall(_ANSWER, (actors.guest.id, file))
        assert [tuple(row) for row in answer] == [(0,)]
        assert not await connection.execute_fetchall(visibility_settled.ANY_TOUCHED)
    await _exact(temp_db, "decided by the hook")


async def test_a_role_given_after_a_filing_in_the_same_write_ends_exact(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    """A role given rebuilds its User and folds what the write touched so far, the filing's
    members with it. The answers decided at the end are recorded again, so their counts move."""
    files = await _more_files(temp_db, world, 3)
    await temp_db.execute(_GRANT, ("GRANT" + "0" * 21, "tag", world.tag, actors.guest.id, "share"))
    other = await create_user(temp_db, Role.GUEST)
    async with temp_db.write() as connection:
        for one in files[:2]:
            await connection.execute(_FILE["tag"], (one, world.tag))
        await connection.execute(_ROLE, (other.id,))
    assert await _shown(access, actors.guest, files) == set(files[:2])
    assert await _shown(access, replace(other, role=Role.ADMIN), files) == set(files)
    await _nothing_left(temp_db, "a role given")
    await _exact(temp_db, "a role given")


async def test_a_cover_is_picked_from_the_decided_answers(
    temp_db: Database, world: World, actors: Actors
) -> None:
    """Two pictures put in an empty collection in the write that files the first under a tag the
    admin hides. The collection's cover is the one nobody hides, and nothing is left owed: the
    pick made when the write ends reads the answers that write decided."""
    first, second = await _more_files(temp_db, world, 2, media="image")
    shelf = "SHELF" + "0" * 21
    await temp_db.execute(_MAKE["collection"], (shelf, "shelf", "shelf"))
    await hide(temp_db, "tag", world.tag, actors.admin.id)
    async with temp_db.write() as connection:
        await connection.execute(_FILE["tag"], (first, world.tag))
        await connection.execute(_FILE["collection"], (first, shelf))
        await connection.execute(_FILE["collection"], (second, shelf))
    cover = await temp_db.fetch_one("SELECT cover_asset_id FROM collections WHERE id = ?", (shelf,))
    assert cover is not None and cover["cover_asset_id"] == second
    await _nothing_left(temp_db, "the pick")


@pytest.mark.parametrize("pick", ["one", "every"])
async def test_a_pick_asked_for_inside_a_write_decides_the_answers_first(
    temp_db: Database, world: World, actors: Actors, pick: str
) -> None:
    """A merge asks for a pick before its write ends: the filing it made is decided by then."""
    (file,) = await _more_files(temp_db, world, 1, media="image")
    await hide(temp_db, "tag", world.tag, actors.guest.id)
    await temp_db.execute(
        _GRANT, ("GRANT" + "0" * 21, "root", world.root_two, actors.guest.id, "share")
    )
    async with temp_db.write() as connection:
        await connection.execute(_FILE["tag"], (file, world.tag))
        assert await _undecided(connection) == 1
        if pick == "one":
            await default_covers.assign_if_empty(connection, "collection", world.collection)
        else:
            await default_covers.fill_every_empty(connection)
        assert await _undecided(connection) == 0
        answer = await connection.execute_fetchall(_ANSWER, (actors.guest.id, file))
        assert [tuple(row) for row in answer] == [(1,)]


async def test_a_filing_committed_round_the_hook_is_decided_at_the_next_start(
    temp_db: Database, access: Repository, world: World, actors: Actors, tmp_path: Path
) -> None:
    """A commit made on a connection of its own runs no hook, so its filing stays recorded and the
    guest is not shown the file. The check every start runs decides it before anything reads."""
    files = await _more_files(temp_db, world, 2)
    await temp_db.execute(_GRANT, ("GRANT" + "0" * 21, "tag", world.tag, actors.guest.id, "share"))
    execute_blocking(tmp_path / "test.sqlite3", _FILE["tag"], (files[0], world.tag))
    assert await _shown(access, actors.guest, files) == set()
    async with temp_db.write() as connection:
        assert await _undecided(connection) == 1
        await visibility.keep_true(connection)
        assert await _undecided(connection) == 0
        answer = await connection.execute_fetchall(_ANSWER, (actors.guest.id, files[0]))
        assert [tuple(row) for row in answer] == [(0,)]
    assert await _shown(access, actors.guest, files) == {files[0]}
    await _nothing_left(temp_db, "after the start")
    await _exact(temp_db, "after the start")


_TRIGGERS = "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'vis_%'"
_A_RETIRED_TRIGGER = (
    "CREATE TRIGGER vis_asset_tags_insert_plain BEFORE INSERT ON asset_tags BEGIN SELECT 1; END"
)


async def test_the_version_32_step_makes_the_table_and_rewrites_the_triggers(
    temp_db: Database,
    access: Repository,
    world: World,
    actors: Actors,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A library at 31 has no table to record a filing in and three triggers a filing where this
    build has one. The step makes the table, takes the retired names away, rebuilds no answer,
    and run again does nothing."""
    files = await _more_files(temp_db, world, 2)
    await temp_db.execute(_GRANT, ("GRANT" + "0" * 21, "tag", world.tag, actors.guest.id, "share"))
    retired = "vis_asset_tags_insert_plain"
    async with temp_db.write() as connection:
        await connection.execute("DROP TRIGGER vis_asset_tags_insert_before")
        await connection.execute(_A_RETIRED_TRIGGER)
    # Opened again, as a start is: a connection asks once whether the table is there.
    await temp_db.close()
    execute_blocking(tmp_path / "test.sqlite3", "DROP TABLE visibility_undecided")
    await temp_db.connect()
    stored = await _stored(temp_db)

    async def no_rebuild(_connection: object) -> None:
        raise AssertionError("the step rebuilt the stored answers")

    monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
    for _ in range(2):
        async with temp_db.write() as connection:
            await visibility.initialize(connection, 31)
    present = {
        str(row["name"]): visibility._body_of(str(row["sql"]))
        for row in await temp_db.fetch_all(_TRIGGERS)
    }
    assert present == {name: visibility._body_of(ddl) for name, _t, ddl in visibility.triggers()}
    assert retired in visibility.RETIRED_TRIGGERS and retired not in present
    assert await _stored(temp_db) == stored
    await temp_db.execute(_FILE["tag"], (files[0], world.tag))
    assert await _shown(access, actors.guest, files) == {files[0]}
    await _exact(temp_db, "after the step")


async def test_the_version_33_step_makes_the_list_a_fold_reads_and_rewrites_the_triggers(
    temp_db: Database,
    access: Repository,
    world: World,
    actors: Actors,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A library at 32 has no table for a fold to list the files it reads again, and a fold that
    reads none. The step makes the table and writes the fold that fills it, rebuilds no answer,
    and run again does nothing; the fold after it leaves the list empty."""
    files = await _more_files(temp_db, world, 2)
    await temp_db.execute(_GRANT, ("GRANT" + "0" * 21, "tag", world.tag, actors.guest.id, "share"))
    async with temp_db.write() as connection:
        await connection.execute("DROP TRIGGER vis_recompute_fold")
    await temp_db.close()
    execute_blocking(tmp_path / "test.sqlite3", "DROP TABLE visibility_read")
    await temp_db.connect()
    stored = await _stored(temp_db)

    async def no_rebuild(_connection: object) -> None:
        raise AssertionError("the step rebuilt the stored answers")

    monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
    for _ in range(2):
        async with temp_db.write() as connection:
            await visibility.initialize(connection, 32)
    assert await _stored(temp_db) == stored
    await temp_db.execute(_FILE["tag"], (files[0], world.tag))
    assert await _shown(access, actors.guest, files) == {files[0]}
    await _nothing_left(temp_db, "after the step")
    await _exact(temp_db, "after the step")


# --- what it costs

_MOST_OVER_PLAIN = 1.8
_MOST_OF_EVERY_COUNT = 0.6
_SITE = "INSERT INTO sites (id, name, name_sort, created_at) VALUES (?, 'a site', 'a site', 0)"
_USERNAME = (
    "INSERT INTO usernames (id, site_id, name, name_sort, created_at)"
    " VALUES (?, ?, 'a name', 'a name', 0)"
)
_FILE_USERNAME = "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)"
_UNFILE_USERNAME = "DELETE FROM asset_usernames WHERE asset_id = ? AND username_id = ?"
_NEW_GUEST = (
    "INSERT INTO users (id, username, password_hash, role, created_at, disabled)"
    " VALUES (?, 'shown nothing', 'x', 'guest', 0, 0)"
)


async def _steps(tmp_path: Path, built_library: Built, how: str) -> tuple[int, int]:
    """The steps of one write giving a new tag to 50 files, and of one taking it off them."""
    heard: list[StatementRun] = []
    lib = await built_library(900, 3, tmp_path / f"{how}.sqlite3")
    statement_budget().heard = heard
    database = Database(lib.path, readers=1)
    try:
        await database.connect()
        await database.initialize_schema()
        tag, nobody = "TAG" + how.upper().ljust(23, "0"), "USER" + "0" * 22
        await database.execute(_MAKE["tag"], (tag, how, how))
        # A guest shown no file, so no answer moves and the filing's own cost is what is left.
        await database.execute(_NEW_GUEST, (nobody,))
        if how == "restrict":
            await database.execute(_GRANT, ("GRANT" + "0" * 21, "tag", tag, nobody, how))
        if how == "hidden":
            await hide(database, "tag", tag, nobody)
        rows = await database.fetch_all("SELECT id FROM assets ORDER BY id LIMIT 50")
        counted = []
        statements = (_FILE["tag"], _UNFILE["tag"])
        if how == "username":
            # A filing whose row reads every count of its file, to hold the others against.
            await database.execute(_SITE, (tag,))
            await database.execute(_USERNAME, (tag, tag))
            statements = _FILE_USERNAME, _UNFILE_USERNAME
        for statement in statements:
            before = len(heard)
            async with database.write() as connection:
                for row in rows:
                    await connection.execute(statement, (row["id"], tag))
            counted.append(sum(run.steps for run in heard[before:]))
            await _exact(database, how)
        return counted[0], counted[1]
    finally:
        statement_budget().heard = None
        await database.close()


async def test_a_filing_under_a_granted_or_hidden_tag_costs_near_a_plain_one(
    tmp_path: Path, built_library: Built, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The write reads the counts over the tags alone, whatever the tag: one somebody is kept
    from or hides costs deciding its files' answers once on top, not every count of each file."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    # Counted in the write itself, as a small one is.
    monkeypatch.setattr(visibility_settled, "LEFT_FROM", 1_000)
    plain, every = (
        await _steps(tmp_path, built_library, "plain"),
        await _steps(tmp_path, built_library, "username"),
    )
    for how in ("restrict", "hidden"):
        filed, unfiled = await _steps(tmp_path, built_library, how)
        assert filed < plain[0] * _MOST_OVER_PLAIN, (how, filed, plain)
        assert unfiled < plain[1] * _MOST_OVER_PLAIN, (how, unfiled, plain)
        assert filed < every[0] * _MOST_OF_EVERY_COUNT, (how, filed, every)
        assert unfiled < every[1] * _MOST_OF_EVERY_COUNT, (how, unfiled, every)
