# SPDX-License-Identifier: AGPL-3.0-or-later
"""What went before a table was kept is written into it by the step that adds the table, and only
then: run again, it would write back what has been answered or let go since."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel.access import Role, gone_from_hidden, merged
from sift.kernel.db import Connection, Database
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.vocabulary import Subject
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.anyio

KEPT = "01HX0000000000000000000701"
GONE = "01HX0000000000000000000703"


@pytest.fixture
async def library(temp_db: Database) -> Database:
    """A User, and one person merged into another before either table was kept."""
    await temp_db.initialize_schema()
    admin = await create_user(temp_db, Role.ADMIN)
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, 'Neve Arbor', 0)", (KEPT,)
    )
    async with temp_db.write() as connection:
        await record_event(
            connection,
            actor=Actor.user(admin.id),
            verb="merged",
            subject=Subject(kind="person", id=GONE, name="Nadia Vance"),
            object=Object(kind="person", id=KEPT, name="Neve Arbor"),
        )
        await record_event(
            connection,
            actor=Actor.user(admin.id),
            verb="edited",
            subject=Subject(kind="person", id=KEPT, name="Nadia Vance"),
        )
        await connection.execute("DELETE FROM merged_lines")
        await connection.execute("DELETE FROM gone_from_hidden")
    return temp_db


@pytest.mark.parametrize(
    ("initialize", "version", "read"),
    [
        (merged.initialize, merged.VERSION, "SELECT thing_id FROM merged_lines"),
        (
            gone_from_hidden.initialize,
            gone_from_hidden.VERSION,
            "SELECT thing_id FROM gone_from_hidden WHERE kind = 'person'",
        ),
    ],
    ids=["merged", "gone"],
)
async def test_a_library_already_at_the_version_is_not_filled_again(
    library: Database,
    initialize: Callable[[Connection, int], Awaitable[None]],
    version: int,
    read: str,
) -> None:
    async with library.write() as connection:
        await initialize(connection, version)
    assert await library.fetch_all(read) == []

    async with library.write() as connection:
        await initialize(connection, 0)
    assert {str(row["thing_id"]) for row in await library.fetch_all(read)} == {GONE}


async def test_a_library_that_keeps_no_record_has_only_its_files_to_go_by(
    library: Database,
) -> None:
    """The record is a feature's own table: without it nothing that went is known by name."""
    await library.execute("DROP TABLE workbench_decision_subjects")
    await library.execute("DROP TABLE workbench_decisions")

    async with library.write() as connection:
        await gone_from_hidden.initialize(connection, 0)

    assert [
        str(row["kind"]) for row in await library.fetch_all("SELECT kind FROM gone_from_hidden")
    ] == [gone_from_hidden.SKIPPED_BEFORE]


async def test_a_start_on_a_library_that_lost_the_table_does_not_stop(library: Database) -> None:
    """A damaged library can record the version and hold no table: the start goes on."""
    async with library.write() as connection:
        await connection.execute("DROP TABLE gone_from_hidden")
        await gone_from_hidden.keep_true(connection)
    assert (
        await library.fetch_one("SELECT 1 FROM sqlite_master WHERE name = 'gone_from_hidden'")
        is None
    )
