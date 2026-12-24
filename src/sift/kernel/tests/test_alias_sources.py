# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an alias came from: the step that reads it out of History, and who it is then held from."""

from __future__ import annotations

import json

import pytest

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel.access import Role, Viewer, alias_sources, gone_from_hidden, people_named
from sift.kernel.db import Database
from sift.testing.fixtures import alias_from_hidden, create_user

pytestmark = pytest.mark.anyio

ADD = (
    "INSERT INTO people_aliases (id, person_id, alias, added_at, merged_from)"
    " VALUES (?, 'p', ?, ?, ?)"
)
ADD_TO_SITE = "INSERT INTO site_aliases (id, site_id, alias, added_at) VALUES (?, 's', ?, ?)"
SOURCES = (
    "SELECT alias, merged_from FROM people_aliases"
    " UNION ALL SELECT alias, merged_from FROM site_aliases"
)


@pytest.fixture
async def library(temp_db: Database) -> Database:
    await temp_db.initialize_schema()
    await temp_db.execute("INSERT INTO people (id, name, created_at) VALUES ('p', 'Neve Arbor', 0)")
    await temp_db.execute("INSERT INTO sites (id, name) VALUES ('s', 'Harbor')")
    return temp_db


async def _admin(db: Database, *, pin: bool = True) -> Viewer:
    viewer = await create_user(db, Role.ADMIN)
    if pin:
        await db.execute("UPDATE users SET pin_hash = 'x' WHERE id = ?", (viewer.id,))
    return viewer


async def _merged(
    db: Database, line: str, kind: str, kept: str, gone: str, name: str, at: int, payload: str
) -> None:
    await db.execute(
        "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
        " object_kind, object_id) VALUES (?, 'q', '', '', ?, ?, 'merged', ?, ?)",
        (line, payload, at, kind, kept),
    )
    await db.execute(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
        " VALUES (?, ?, ?, ?)",
        (line, kind, gone, name),
    )


async def _step(db: Database) -> dict[str, list[str] | None]:
    """The library as it was before the column, and the step over it."""
    async with db.write() as connection:
        for table in ("people_aliases", "site_aliases"):
            # nosemgrep: sift-no-string-built-sql (one of the two alias tables named above)
            await connection.execute(f"DROP INDEX ix_{table}_merged")
            # nosemgrep: sift-no-string-built-sql (one of the two alias tables named above)
            await connection.execute(f"ALTER TABLE {table} DROP COLUMN merged_from")
        await alias_sources.start(connection)
        # A second run, as an upgrade cut short makes, changes nothing.
        await alias_sources.start(connection)
    return {
        str(row["alias"]): None if row["merged_from"] is None else json.loads(row["merged_from"])
        for row in await db.fetch_all(SOURCES)
    }


async def test_the_step_reads_what_each_alias_came_from_out_of_history(library: Database) -> None:
    for at, alias in ((10, "nadia vance"), (5, "Elina Sorrel"), (5, "Tam Brightwater")):
        await library.execute(ADD, (alias, alias, at, None))
    await library.execute(ADD, ("no moment", "Jane Doe", None, None))
    named = {"aliases": 1, "named": {"aliases": [{"name": "Elina Sorrel", "where": None}]}}
    await _merged(library, "one", "person", "p", "g1", "Nadia Vance", 10, json.dumps(named))
    # The same name merged in twice came from both.
    said = {"aliases": 0, "named": {"aliases": []}}
    await _merged(library, "two", "person", "p", "g2", "Nadia Vance", 20, json.dumps(said))

    # A Site's line counts the aliases it brought and names none.
    for at, alias in ((10, "Northlight Raw"), (5, "Early"), (50, "Late")):
        await library.execute(ADD_TO_SITE, (alias, alias, at))
    await _merged(library, "three", "site", "s", "g3", "Northlight Raw", 10, '{"aliases": 1}')

    found = await _step(library)
    both = found.pop("nadia vance")
    assert both is not None and sorted(both) == ["g1", "g2"]
    assert found == {
        "Elina Sorrel": ["g1"],
        "Tam Brightwater": None,
        "Jane Doe": None,
        "Northlight Raw": ["g3"],
        "Early": ["g3"],
        "Late": None,
    }


@pytest.mark.parametrize("payload", ["not json", "{}", '{"aliases": 2, "named": {"aliases": []}}'])
async def test_a_line_that_does_not_say_what_came_over_leaves_nothing_there_by_then_ordinary(
    library: Database, payload: str
) -> None:
    await library.execute(ADD, ("a", "Before", 5, None))
    await library.execute(ADD, ("b", "Undated", None, None))
    await library.execute(ADD, ("c", "Since", 50, None))
    await _merged(library, "one", "person", "p", "g1", "Nadia Vance", 10, payload)
    assert await _step(library) == {"Before": ["g1"], "Undated": ["g1"], "Since": None}


async def test_what_a_merge_before_all_this_left_is_held_until_it_is_said_it_was_never_hidden(
    library: Database,
) -> None:
    pinned = await _admin(library)
    without = await _admin(library, pin=False)
    guest = await create_user(library, Role.GUEST)
    await library.execute(ADD, ("a", "Nadia Vance", 10, None))
    await _merged(library, "one", "person", "p", "g1", "Nadia Vance", 10, '{"aliases": 0}')
    await library.execute("DELETE FROM gone_from_hidden")
    await library.execute("DELETE FROM schema_version WHERE component = 'gone_from_hidden'")
    await _step(library)
    for trigger in gone_from_hidden.TRIGGERS:
        # nosemgrep: sift-no-string-built-sql (a trigger's name, read from the kernel's own list)
        await library.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    await library.initialize_schema()

    async def named(viewer: Viewer) -> list[str]:
        return await people_named(library, "nadia vance", viewer)

    assert await named(pinned) == []
    assert await named(without) == ["p"]
    # Nobody can say whether a file of the one merged away was ever shared with a guest.
    assert await named(guest) == []
    opened = Viewer(id=pinned.id, role=Role.ADMIN, show_hidden=True)
    assert await named(opened) == ["p"]
    assert await people_named(library, "nadia vance") == ["p"]

    await gone_from_hidden.say_never_hidden(library)
    assert [await named(one) for one in (pinned, without, guest)] == [["p"]] * 3


async def test_an_alias_is_held_while_any_thing_it_came_from_is(library: Database) -> None:
    admin = await _admin(library)
    keep = "INSERT INTO gone_from_hidden (user_id, kind, thing_id, held) VALUES (?, 'person', ?, ?)"
    await library.execute(ADD, ("a", "Nadia Vance", 10, '["g1", "g2"]'))
    assert await people_named(library, "Nadia Vance", admin) == ["p"]
    await library.execute(keep, (admin.id, "g1", 0))
    assert await people_named(library, "Nadia Vance", admin) == ["p"]
    await library.execute(keep, (admin.id, "g2", 1))
    assert await people_named(library, "Nadia Vance", admin) == []


async def test_only_words_a_held_alias_holds_are_asked_for_elsewhere(library: Database) -> None:
    admin = await _admin(library)

    async def asked(text: str | None, viewer: Viewer = admin) -> list[str]:
        return sorted(
            str(one)
            for where in await alias_sources.not_found_by(library, viewer, text)
            for one in where.values
        )

    assert await asked("nadia") == []
    await alias_from_hidden(library, "p", "Nadia Vance", hider=admin.id)
    (alias,) = await library.fetch_all("SELECT id FROM people_aliases")
    held = f"A{alias['id']}"

    assert await asked(None) == await asked("") == await asked("harbor") == []
    assert await asked("NADIA harbor") == [held, "LNADIA"]
    assert await asked("na") == [held, "Lna"]
    # The two sides fold a letter like this apart, so it is asked for rather than ruled out.
    first, worded = await asked("n\u00e4d")
    assert worded.startswith("G*") and first == held
    assert await asked("nadia", Viewer(id=admin.id, role=Role.ADMIN, show_hidden=True)) == []
    assert await asked("nadia", await _admin(library)) == []


async def test_what_is_held_on_one_is_read_for_the_kinds_a_merge_leaves_names_on(
    library: Database,
) -> None:
    admin = await _admin(library)
    await alias_from_hidden(library, "p", "Nadia Vance", hider=admin.id)
    held = alias_sources.held_from
    assert await held(library, admin, "person", "p") == {"Nadia Vance"}
    assert await held(library, admin, "site", "s") == await held(library, admin, "tag", "t")
    assert await held(library, await _admin(library), "person", "p") == frozenset()


async def test_a_library_with_no_history_leaves_every_alias_as_somebody_s(
    library: Database,
) -> None:
    await library.execute("DROP TABLE workbench_decision_subjects")
    async with library.write() as connection:
        assert await gone_from_hidden.aliases_merged(connection, "person") == []


async def test_an_alias_held_is_theirs_once_they_write_it(library: Database) -> None:
    admin = await _admin(library)
    await alias_from_hidden(library, "p", "Nadia Vance", hider=admin.id)

    async def again(viewer: Viewer | None) -> str | None:
        async with library.write() as connection:
            row = await alias_sources.written_again(connection, viewer, on="p", alias="nadia vance")
        return None if row is None else str(row["alias"])

    assert await again(None) is None
    assert await again(await _admin(library)) is None
    assert await again(admin) == "Nadia Vance"
    assert await again(admin) is None
    assert await people_named(library, "Nadia Vance", admin) == ["p"]
