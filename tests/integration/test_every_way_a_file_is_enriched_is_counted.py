# SPDX-License-Identifier: AGPL-3.0-or-later
"""The running application counts how a file came to be enriched off every table the column reads,
the slices' among them, and refuses to start where one of those was declared by nobody."""

from __future__ import annotations

import re
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import visibility, visibility_by_link
from sift.kernel.access.repository.asset_facets import FACETS
from sift.kernel.access.visibility import EnrichedWay, Watched
from sift.kernel.config import get_settings
from sift.kernel.db import Database, DatabaseError, library_database, registered_components
from sift.main import create_app

pytestmark = pytest.mark.integration

_TABLES = re.compile(r"\b(?:FROM|JOIN)\s+(\w+)")


def _reads(sql: str) -> set[str]:
    return set(_TABLES.findall(sql))


def test_every_table_the_column_reads_is_declared_and_watched() -> None:
    """Declared by the tables' own slices as they are imported, which is before any library opens:
    so the counts come up after both, and every write to one of them is followed."""
    joined, _value = FACETS["enriched"]
    read = {table for table in _reads(joined) if table != "stash_boxes"}
    assert set(visibility_by_link.WAYS) == read
    assert set(visibility_by_link.SLICE_TABLES) == read - {
        "asset_people",
        "asset_usernames",
        "song_files",
    }
    after = registered_components()["visibility"].depends_on
    assert {"faces", "stash_boxes"} <= set(after)
    kind = next(one for one in visibility.counted() if one.kind == "enriched")
    assert {on.table for on in kind.watched()} == read


async def test_a_started_application_holds_the_slices_triggers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    app = create_app()
    try:
        with TestClient(app):
            path = library_database(tmp_path / "data")
            with sqlite3.connect(path) as connection:
                held = connection.execute(
                    "SELECT tbl_name, sql FROM sqlite_schema WHERE type = 'trigger'"
                    " AND name LIKE 'vis_%'"
                ).fetchall()
    finally:
        get_settings.cache_clear()
    for table in (*visibility_by_link.SLICE_TABLES, "stash_boxes"):
        assert any(table == name for name, _sql in held), table
    # The counts one write moves are asked of every table the column reads.
    fold = [sql for _name, sql in held if "'enriched'" in sql]
    assert any(all(way in sql for way in visibility_by_link.WAYS) for sql in fold)


@pytest.mark.parametrize("missing", visibility_by_link.SLICE_TABLES)
async def test_a_table_nobody_declared_refuses_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    monkeypatch.delitem(visibility_by_link.WAYS, missing)
    database = Database(tmp_path / "library.sqlite3")
    await database.connect()
    try:
        with pytest.raises(DatabaseError, match=missing):
            await database.initialize_schema()
    finally:
        await database.close()


def test_a_way_is_declared_once_with_its_tables_keys() -> None:
    before = (dict(visibility_by_link.WAYS), visibility.counted())
    held = visibility_by_link.WAYS["face_tracks"]
    keyless = EnrichedWay("SELECT 'x' AS via", Watched("fresh_table"))
    other_keys = EnrichedWay("SELECT 'x' AS via", Watched("asset_tags", keys=(("not_its_key",),)))
    with pytest.raises(ValueError, match="disagree about the table's keys"):
        visibility.register_enriched(other_keys, component="faces")
    with pytest.raises(ValueError, match="already known"):
        visibility.register_enriched(held, component="faces")
    with pytest.raises(ValueError, match="must declare the table's keys"):
        visibility.register_enriched(keyless, component="faces")
    assert (dict(visibility_by_link.WAYS), visibility.counted()) == before
