# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re

import pytest

from sift.kernel.access import visibility, visibility_made, visibility_settled, visibility_sources
from sift.kernel.access.visibility_kinds import counted
from sift.kernel.db import Connection, Database

_MOST_CHARACTERS = 540_000
_RULE = ("vis_recompute_", "visibility_due_", "visibility_of_", "visibility_step_")
_COUNTS = "SELECT * FROM viewer_entity_counts ORDER BY user_id, kind, object_id"


async def _views(connection: Connection) -> dict[str, str]:
    rows = await connection.execute_fetchall(
        "SELECT name, sql FROM sqlite_master WHERE type = 'view' AND name LIKE 'visibility_of_%'"
    )
    return {str(row[0]): str(row[1]) for row in rows}


async def test_what_a_kind_is_read_from_stands_once_in_the_schema(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    rows = await temp_db.fetch_all(
        "SELECT name, sql FROM sqlite_master WHERE type IN ('trigger', 'view')"
    )
    written = "\n".join(str(row["sql"]) for row in rows)
    joined = [one for one in counted() if not one.source.isidentifier()]
    assert len(joined) > 80
    again = [one.kind for one in joined if written.count(one.source[1:-1]) > 1]
    assert again == [], f"{again}: name the view of `visibility_sources` in place of its text"
    assert {visibility_sources.named(one).source for one in joined} <= {row["name"] for row in rows}


async def test_every_connection_reads_no_more_of_the_rule_than_it_has_to(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    rows = await temp_db.fetch_all("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL")
    rule = sum(len(row["sql"]) for row in rows if str(row["name"]).startswith(_RULE))
    assert rule < _MOST_CHARACTERS, (
        f"the access rule is {rule} characters of schema, and every connection parses all of them"
        " before its first statement: call a step or name a view for what is written out twice"
    )


@pytest.mark.parametrize("recorded", [True, False])
@pytest.mark.parametrize("left", ["nothing", "another text"])
async def test_a_source_that_is_not_as_this_build_writes_it_is_written_again(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch, left: str, recorded: bool
) -> None:
    rebuilt: list[int] = []
    rebuild = visibility.refresh_everything

    async def noted(connection: Connection) -> None:
        rebuilt.append(1)
        await rebuild(connection)

    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        wanted = await _views(connection)
        await connection.execute("DROP VIEW visibility_of_has_tags")
        if left == "another text":
            await connection.execute(
                "CREATE VIEW visibility_of_has_tags (asset_id, object_id)"
                " AS SELECT asset_id, 'any' FROM asset_tags WHERE 0"
            )
        await connection.execute("CREATE VIEW visibility_of_gone AS SELECT 1 AS asset_id")
        if recorded:
            await visibility_made.record(connection)
    monkeypatch.setattr(visibility, "refresh_everything", noted)
    for _ in range(2):
        async with temp_db.write() as connection:
            await visibility.keep_true(connection)
            assert await _views(connection) == wanted
            assert await visibility.differences(connection) == []
        assert len(rebuilt) == (0 if recorded else 1)


async def test_a_library_at_version_fifty_six_takes_the_named_sources_without_a_rebuild(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_rebuild(_connection: Connection) -> None:
        raise AssertionError("the step rebuilt the stored answers")

    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        wanted = await _views(connection)
        for name in wanted:
            # nosemgrep: sift-no-string-built-sql
            await connection.execute("DROP VIEW " + name)
        for step in ("fold_read", "was_links"):
            create = visibility_settled._CREATE_STEP.replace("<<STEP>>", step)
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(create)
            trigger = (
                f"CREATE TRIGGER vis_recompute_{step} INSTEAD OF INSERT ON visibility_step_{step}"
                " BEGIN SELECT 1; END"
            )
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(trigger)
        kept = [tuple(row) for row in await connection.execute_fetchall(_COUNTS)]
        monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
        await visibility.initialize(connection, 56)
        assert await _views(connection) == wanted
        left = await connection.execute_fetchall(
            "SELECT name FROM sqlite_master WHERE name LIKE '%fold_read' OR name LIKE '%was_links'"
        )
        assert list(left) == []
        assert [tuple(row) for row in await connection.execute_fetchall(_COUNTS)] == kept
        await visibility.keep_true(connection)


_COUNTED_WHILE_SMALL = (
    "INSERT INTO sqlite_stat1 (tbl, idx, stat) VALUES"
    " ('collection_items', 'ix_collection_items_first', '16 2 2 1'),"
    " ('collection_items', 'ix_collection_items_asset', '16 1'),"
    " ('collection_items', 'sqlite_autoindex_collection_items_1', '16 2 1')"
)
_WALKED = re.compile(r"^SCAN (\S+)(?: USING (?:COVERING )?INDEX (\S+))?")


async def test_a_step_reads_a_kind_from_the_files_it_is_given_in_a_library_that_grew(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    tables = {
        str(row["name"]): str(row["tbl_name"])
        for row in await temp_db.fetch_all("SELECT name, tbl_name FROM sqlite_master")
    }
    reads = [
        (name, ddl.split(" BEGIN\n", 1)[1].rsplit(";\nEND", 1)[0].replace("NEW.side", "0"))
        for name, _table, ddl in visibility.triggers()
        if re.fullmatch(r"vis_recompute_(?:read|was)_\d+", name)
    ]
    assert len(reads) > 10
    walks = set()
    async with temp_db.write() as connection:
        await connection.execute("ANALYZE collection_items")
        await connection.execute("DELETE FROM sqlite_stat1 WHERE tbl = 'collection_items'")
        await connection.execute(_COUNTED_WHILE_SMALL)
        await connection.execute("ANALYZE sqlite_schema")
        for name, statement in reads:
            # nosemgrep: sift-no-string-built-sql
            for row in await connection.execute_fetchall("EXPLAIN QUERY PLAN " + statement):
                walked = _WALKED.match(str(row["detail"]))
                if walked and walked[2] and tables[walked[2]] != "sites":
                    walks.add((name, walked[0]))
    assert walks == set(), "a write reads every row of a table that grows with the library"
