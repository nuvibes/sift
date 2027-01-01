# SPDX-License-Identifier: AGPL-3.0-or-later
"""A tag, a person or a collection the verdict never reads for itself (no grant names it, no User
hides it): a file given it or taken from it moves the counts over it and decides no answer again.
One that is granted or hidden decides its files' answers as before. Either way the stored answers
equal fresh ones after every write, and a thing that becomes granted or hidden after files carry
it is settled by that write."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel.access import visibility, visibility_refill, visibility_settled
from sift.kernel.db import Database, StatementRun, statement_budget
from sift.kernel.ids import new_id
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary, fixture_library
from sift.testing.library import hidden_row

# kind: (thing made, membership given, membership taken, membership moved to another file)
_KINDS = {
    "tag": (
        "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
        "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
        "DELETE FROM asset_tags WHERE asset_id = ? AND tag_id = ?",
        "UPDATE asset_tags SET asset_id = ? WHERE asset_id = ? AND tag_id = ?",
    ),
    "person": (
        "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
        "DELETE FROM asset_people WHERE asset_id = ? AND person_id = ?",
        "UPDATE asset_people SET asset_id = ? WHERE asset_id = ? AND person_id = ?",
    ),
    "collection": (
        "INSERT INTO collections (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
        "INSERT INTO collection_items (asset_id, collection_id) VALUES (?, ?)",
        "DELETE FROM collection_items WHERE asset_id = ? AND collection_id = ?",
        "UPDATE collection_items SET asset_id = ? WHERE asset_id = ? AND collection_id = ?",
    ),
}
_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, ?, ?, ?, ?, 0)"
)

Library = tuple[FixtureLibrary, Database]


@pytest.fixture
async def library(
    tmp_path: Path, built_library: Built, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Library]:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await built_library(900, 3, tmp_path / "library.sqlite3")
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    try:
        yield lib, database
    finally:
        await database.close()


async def _files(database: Database, count: int, skip: int) -> list[str]:
    found = await database.fetch_all(
        "SELECT id FROM assets ORDER BY id LIMIT ? OFFSET ?", (count, skip)
    )
    return [str(row["id"]) for row in found]


async def _exact(database: Database, said: str) -> None:
    async with database.write() as connection:
        found = await visibility.differences(connection)
    assert found == [], said


async def _given_and_taken(database: Database, kind: str, thing: str, skip: int, said: str) -> None:
    _make, give, take, move = _KINDS[kind]
    files = await _files(database, 12, skip)
    for one in files:
        await database.execute(give, (one, thing))
    await _exact(database, said + ": given")
    for one in files[:4]:
        await database.execute(take, (one, thing))
    await _exact(database, said + ": taken")
    elsewhere = await _files(database, 1, skip + 40)
    await database.execute(move, (elsewhere[0], files[5], thing))
    await _exact(database, said + ": moved")


@pytest.mark.parametrize("kind", sorted(_KINDS))
async def test_a_membership_ends_exact_plain_granted_or_hidden(library: Library, kind: str) -> None:
    lib, database = library
    thing = new_id()
    await database.execute(_KINDS[kind][0], (thing, "plain " + kind, "plain " + kind))
    await _given_and_taken(database, kind, thing, 0, "plain")
    # Hidden for one guest after files carry it: settled by the hide; then its own writes.
    await database.execute(*hidden_row(kind, thing, lib.guests[0]))
    await _exact(database, "hidden")
    await _given_and_taken(database, kind, thing, 100, "hidden")
    await database.execute(*hidden_row(kind, thing, lib.guests[0], hidden=False))
    await _exact(database, "shown")
    # Granted after files carry it, a share and then a restrict.
    for effect, skip in (("share", 200), ("restrict", 300)):
        grant = new_id()
        await database.execute(_GRANT, (grant, kind, thing, lib.guests[-1], effect))
        await _exact(database, effect)
        await _given_and_taken(database, kind, thing, skip, effect)
        await database.execute("DELETE FROM acl_grants WHERE id = ?", (grant,))
        await _exact(database, effect + " taken back")
    await _given_and_taken(database, kind, thing, 400, "plain again")


async def _tagging_steps(tmp_path: Path, files: int, granted: bool) -> int:
    """The steps of one write giving a new tag to 50 files of a library of `files` files."""
    heard: list[StatementRun] = []
    lib = await fixture_library(files, 3, tmp_path / f"tagging-{files}-{granted}.sqlite3")
    statement_budget().heard = heard
    database = Database(lib.path, readers=1)
    try:
        await database.connect()
        await database.initialize_schema()
        # What runs behind the start is no part of the write.
        await database.after_boot_settled()
        tag = new_id()
        await database.execute(_KINDS["tag"][0], (tag, "fifty", "fifty"))
        if granted:
            await database.execute(_GRANT, (new_id(), "tag", tag, lib.guests[0], "share"))
        chosen = await _files(database, 50, 0)
        before = len(heard)
        async with database.write() as connection:
            for one in chosen:
                await connection.execute(_KINDS["tag"][1], (one, tag))
        steps = sum(run.steps for run in heard[before:])
        await _exact(database, "tagged")
        return steps
    finally:
        statement_budget().heard = None
        await database.close()


async def test_a_plain_tag_costs_its_files_and_not_the_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    # Counted in the write itself, as a small one is.
    monkeypatch.setattr(visibility_settled, "LEFT_FROM", 1_000)
    small = await _tagging_steps(tmp_path, 900, granted=False)
    large = await _tagging_steps(tmp_path, 1_800, granted=False)
    granted = await _tagging_steps(tmp_path, 900, granted=True)
    assert small > 0 and large / small < 1.3, (small, large)
    # A granted tag decides its files' answers again; a plain one reads only the counts over it.
    assert small < granted * 0.8, (small, granted)
