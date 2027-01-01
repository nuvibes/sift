# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import gzip
import json
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path
from typing import Any

import pytest

import sift.main  # noqa: F401
from sift.kernel.access import visibility
from sift.kernel.content.songs import ARTISTS_JOINED_BY
from sift.kernel.db import Database, _ordered_components, registered_components
from sift.slices.stash_boxes.taken_back import RECEIPTS, left_by_a_refusal
from tests.gates.test_schema_shape_is_pinned import _new_library, describe, differences

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

DATA = Path(__file__).parent / "data"


def _version_of(fixture: Path) -> tuple[int, ...]:
    version = fixture.name.removeprefix("library-").removesuffix(".sql.gz")
    return tuple(int(one) for one in version.split("-")[0].split("."))


RELEASED = sorted(DATA.glob("library-*.sql.gz"), key=_version_of)

released_library = pytest.mark.parametrize(
    "released", RELEASED, ids=[one.name.removesuffix(".sql.gz") for one in RELEASED]
)

_SEEDS: tuple[tuple[str, tuple[object, ...]], ...] = (
    (
        "INSERT INTO stash_boxes (id, name, endpoint, created_at) VALUES (?, ?, ?, 0)",
        ("box", "FansDB", "https://box.example/graphql"),
    ),
    (
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 0)",
        ("f", "f"),
    ),
    (
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 0)",
        ("g", "g"),
    ),
    (
        "INSERT INTO sites (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
        ("s", "Storefront", "s"),
    ),
    (
        "INSERT INTO people (id, name, name_sort, created_at, created_by_kind, created_by_box_id)"
        " VALUES (?, ?, ?, 0, 'box', 'box')",
        ("p", "Wren Halloway", "wren halloway"),
    ),
    (
        "INSERT INTO usernames (id, site_id, name, name_sort, person_id, created_at)"
        " VALUES (?, ?, ?, ?, ?, 0)",
        ("u", "s", "wrenclips", "wrenclips", "p"),
    ),
    (
        "INSERT INTO asset_people (asset_id, person_id, source) VALUES (?, ?, 'stash_box')",
        ("f", "p"),
    ),
    (
        "INSERT INTO asset_usernames (asset_id, username_id, source) VALUES (?, ?, 'stash_box')",
        ("f", "u"),
    ),
    (
        "INSERT INTO songs (id, name, name_sort, created_at, recording_id) VALUES (?, ?, ?, 0, ?)",
        ("song", "Harbour Lights", "harbour lights", "rec-1"),
    ),
    ("INSERT INTO song_files (song_id, asset_id) VALUES (?, ?)", ("song", "g")),
)

_ANSWER = json.dumps([{"fields": {"people": ["Wren Halloway"]}}])

_STEPS: dict[tuple[str, int], tuple[tuple[str, tuple[object, ...]], ...]] = {
    ("stash_boxes", 19): (
        (
            "INSERT INTO asset_stash_box_matches"
            " (asset_id, box_id, remote_id, payload, grade, state, found_at, decided_at)"
            " VALUES (?, ?, 'scene', ?, 'unsure', 'refused', 0, 1)",
            ("f", "box", _ANSWER),
        ),
    ),
    ("stash_boxes", 20): (
        (
            "INSERT INTO asset_stash_box_matches"
            " (asset_id, box_id, remote_id, payload, grade, state, found_at)"
            " VALUES (?, ?, 'scene', ?, 'unsure', 'waiting', 0)",
            ("f", "box", _ANSWER),
        ),
        (
            "INSERT INTO stash_box_scans (id, asset_id, box_id, scanned_at, found)"
            " VALUES (?, ?, ?, ?, 1)",
            ("scan-1", "f", "box", 0),
        ),
        (
            "INSERT INTO stash_box_scans (id, asset_id, box_id, scanned_at, found)"
            " VALUES (?, ?, ?, ?, 1)",
            ("scan-2", "f", "box", 1),
        ),
    ),
    ("music", 5): (
        (
            "INSERT INTO music_lookups"
            " (asset_id, looked_up_at, lengths_sent, status, recording_id, title, artists, score)"
            " VALUES (?, 0, '[]', 'named', ?, ?, ?, 0.9)",
            (
                "g",
                "rec-1",
                "Harbour Lights",
                ARTISTS_JOINED_BY.join(["Example Band", "Low Tide"]),
            ),
        ),
    ),
    ("faces", 54): (
        *(
            (
                "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
                " person_id, attribution, created_at) VALUES (?, 'f', 0, 0, 1, 1.0, 'p', ?, 0)",
                (track, how),
            )
            for track, how in (
                ("t-confirmed", "confirmed"),
                ("t-grouped", "matched"),
                ("t-matched", "matched"),
            )
        ),
        (
            "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at)"
            " VALUES ('named', 'identified', 'You said 1 group is Wren Halloway', '', ?, 0)",
            (json.dumps({"act": "named-groups", "person_id": "p", "matched": ["t-grouped"]}),),
        ),
        (
            "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
            " VALUES ('named', 'person', 'p')",
            (),
        ),
    ),
    ("catalog", 90): (
        ("INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)", ("gone", "u")),
        (
            "INSERT INTO collections (id, name, owner_id, created_at) VALUES (?, ?, ?, 0)",
            ("c-gone", "Gone", "nobody"),
        ),
        ("INSERT INTO collections (id, name, created_at) VALUES (?, ?, 0)", ("c-shared", "Shared")),
        (
            "INSERT INTO tags (id, name, cover_asset_id, parent_id, created_at)"
            " VALUES (?, ?, ?, ?, 0)",
            ("t-left", "Harbour", "gone", "t-gone"),
        ),
        (
            "INSERT INTO tags (id, name, cover_asset_id, parent_id, created_at)"
            " VALUES (?, ?, ?, ?, 0)",
            ("t-kept", "Lights", "f", "t-left"),
        ),
    ),
}


def _the_last_release(path: Path, released: Path) -> set[tuple[str, int]]:
    connection = sqlite3.connect(path)
    try:
        connection.executescript(gzip.decompress(released.read_bytes()).decode("utf-8"))
    finally:
        connection.close()
    connection = sqlite3.connect(path)
    try:
        released = dict(connection.execute("SELECT component, version FROM schema_version"))
        fed: set[tuple[str, int]] = set()
        for component, version in sorted(_STEPS):
            if released.get(component, 0) >= version or any(c == component for c, _ in fed):
                continue
            fed.add((component, version))
        for statement, values in _SEEDS:
            connection.execute(statement, values)
        for step in fed:
            for statement, values in _STEPS[step]:
                connection.execute(statement, values)
        connection.commit()
    finally:
        connection.close()
    return fed


def _rows_held(path: Path) -> dict[str, int]:
    tables = (
        "SELECT name FROM pragma_table_list WHERE schema = 'main' AND type = 'table'"
        " AND name NOT LIKE 'sqlite_%'"
    )
    connection = sqlite3.connect(path)
    try:
        return {
            # nosemgrep: sift-no-string-built-sql
            str(name): int(connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0])  # noqa: S608
            for (name,) in connection.execute(tables).fetchall()
        }
    finally:
        connection.close()


def _rows_lost(before: dict[str, int], after: dict[str, int]) -> dict[str, str]:
    return {
        table: f"{held} before, {after.get(table, 0)} after"
        for table, held in before.items()
        if after.get(table, 0) < held
    }


def test_a_table_rebuilt_by_drop_is_seen_to_lose_its_childrens_rows(tmp_path: Path) -> None:
    path = tmp_path / "library.sqlite3"
    connection = sqlite3.connect(path)
    try:
        connection.executescript(
            "PRAGMA foreign_keys = ON;"
            "CREATE TABLE songs (id TEXT PRIMARY KEY);"
            "CREATE TABLE song_files (song_id TEXT REFERENCES songs(id) ON DELETE CASCADE);"
            "INSERT INTO songs VALUES ('song');"
            "INSERT INTO song_files VALUES ('song');"
        )
        before = _rows_held(path)
        connection.executescript(
            "CREATE TABLE songs_new (id TEXT PRIMARY KEY, name TEXT);"
            "INSERT INTO songs_new (id) SELECT id FROM songs;"
            "DROP TABLE songs;"
            "ALTER TABLE songs_new RENAME TO songs;"
        )
    finally:
        connection.close()
    assert _rows_lost(before, _rows_held(path)) == {"song_files": "1 before, 0 after"}


@released_library
async def test_a_library_from_the_last_release_comes_forward_in_one_boot(
    tmp_path: Path, released: Path
) -> None:
    path = tmp_path / "library.sqlite3"
    fed = {component for component, _version in _the_last_release(path, released)}
    before = _rows_held(path)
    database = Database(path)
    await database.connect()
    try:
        await database.initialize_schema()

        recorded = {
            str(row["component"]): int(row["version"])
            for row in await database.fetch_all("SELECT component, version FROM schema_version")
        }
        expected = {name: one.version for name, one in registered_components().items()}
        assert {name: recorded.get(name) for name in expected} == expected
        written = await database.fetch_all(
            "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'vis_%'"
        )
        assert {str(row["name"]): str(row["sql"]) for row in written} == {
            name: ddl.replace("CREATE TRIGGER IF NOT EXISTS", "CREATE TRIGGER", 1)
            for name, _table, ddl in visibility.triggers()
        }
        if "stash_boxes" in fed:
            assert await left_by_a_refusal(database) == 0
            line = await database.fetch_one(
                "SELECT payload, client_kind FROM workbench_decisions WHERE queue = ?",
                (RECEIPTS,),
            )
            assert line is not None and json.loads(str(line["payload"]))["files"] == 1
        if "faces" in fed:
            givers = await database.fetch_all("SELECT id, named_by FROM face_tracks ORDER BY id")
            assert [tuple(one) for one in givers] == [
                ("t-confirmed", "person"),
                ("t-grouped", "person"),
                ("t-matched", "sift"),
            ]
        if "music" in fed:
            credited = await database.fetch_all(
                "SELECT a.name AS name FROM song_artists c JOIN artists a ON a.id = c.artist_id"
                " WHERE c.song_id = 'song' ORDER BY c.position"
            )
            assert [str(one["name"]) for one in credited] == ["Example Band", "Low Tide"]
        assert await database.fetch_all("SELECT * FROM pragma_foreign_key_check") == []
        if "catalog" in fed:
            filed = await database.fetch_all("SELECT asset_id, username_id FROM asset_usernames")
            assert [tuple(one) for one in filed] == [("f", "u")]
            kept = await database.fetch_all("SELECT id FROM collections ORDER BY id")
            assert [str(one["id"]) for one in kept] == ["c-shared"]
            tags = await database.fetch_all(
                "SELECT id, cover_asset_id, parent_id FROM tags WHERE id LIKE 't-%' ORDER BY id"
            )
            assert [tuple(one) for one in tags] == [
                ("t-kept", "f", "t-left"),
                ("t-left", None, None),
            ]
    finally:
        await database.close()
    lost = _rows_lost(before, _rows_held(path))
    assert not lost, (
        "a table rebuilt by DROP TABLE takes the rows of every table that points at it with "
        f"ON DELETE CASCADE. Move those rows out first, as stash_migration/schema.py does: {lost}"
    )


def test_the_ledgers_owner_comes_up_before_every_component_not_beneath_it() -> None:
    ordered = [one.name for one in _ordered_components()]
    leader = next(one for one in registered_components().values() if one.leads)
    beneath: set[str] = set()
    waiting = list(leader.depends_on)
    while waiting:
        name = waiting.pop()
        if name not in beneath:
            beneath.add(name)
            waiting.extend(registered_components()[name].depends_on)
    at = ordered.index(leader.name)
    assert set(ordered[:at]) == beneath


@released_library
async def test_a_library_brought_forward_has_the_schema_a_new_one_has(
    tmp_path: Path, released: Path
) -> None:
    path = tmp_path / "library.sqlite3"
    _the_last_release(path, released)
    database = Database(path)
    await database.connect()
    try:
        await database.initialize_schema()
    finally:
        await database.close()
    (tmp_path / "new").mkdir()
    await _new_library(tmp_path / "new")
    described = []
    for library in (tmp_path / "new" / "new.sqlite3", path):
        connection = sqlite3.connect(f"{library.absolute().as_uri()}?mode=ro", uri=True)
        try:
            described.append(describe(connection, with_rows=False))
        finally:
            connection.close()
    new, forward = described
    assert differences(new, forward) == []


@released_library
async def test_bringing_the_last_release_forward_reads_the_versions_without_a_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, released: Path
) -> None:
    path = tmp_path / "library.sqlite3"
    _the_last_release(path, released)
    database = Database(path)
    await database.connect()
    asked: list[str] = []
    fetch_one, fetch_all = database.fetch_one, database.fetch_all

    async def noted(read: Any, statement: Any, params: Any = ()) -> Any:
        asked.append(str(getattr(statement, "sql", statement)))
        return await read(statement, params)

    monkeypatch.setattr(database, "fetch_one", lambda s, p=(): noted(fetch_one, s, p))
    monkeypatch.setattr(database, "fetch_all", lambda s, p=(): noted(fetch_all, s, p))
    try:
        await database.initialize_schema()
    finally:
        await database.close()

    assert [one for one in asked if "schema_version" in one] == []
