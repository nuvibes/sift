# SPDX-License-Identifier: AGPL-3.0-or-later
"""A move changes nothing but the location: every table of the library is read before and after,
and only the rows and columns that say where a file is, or record the move itself, may differ.

The file is given a row in EVERY table that names a file (an `asset_id`, a duplicate pair's
`asset_a`, a cover, a song's or a product's source), whatever that table is, filled with plain
values: People, faces, tags, rating, Loop, Collections, Photo Sets, Sites, Usernames, notes, Hidden,
view history, fingerprints, near-duplicate pairs, products, Smart Search rows, watermarks, songs,
download and swap provenance, and any table added later. Then four moves run through the real
engine: a single file by a rule, an archive by a rule, a Move between disks, and Change location
for its folder.
"""

from __future__ import annotations

import re
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path
from typing import Any

import pytest

import sift.main  # noqa: F401 (every component registers its tables)
from sift.kernel.access import Repository, Role
from sift.kernel.content import LibraryStore, Root
from sift.kernel.content.transfers import Step
from sift.kernel.db import Database
from sift.slices.library_roots import taking_in
from sift.slices.library_roots.tests.test_archive_scan import gallery
from sift.slices.library_roots.tests.test_folder_change_location import (  # noqa: F401
    CORPUS,
    _Task,
    far,
    mover,
    organizer,
    scan,
    two_disks,
)
from sift.slices.organize.moving import FOLDER_CHANGE, MOVE_FILES, Mover
from sift.slices.organize.rules import Timing
from sift.slices.organize.service import Organizer
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.anyio

#: The columns that name a file: a row with any of them is a row about the file.
NAMES_A_FILE = ("asset_id", "asset_a", "cover_asset_id", "source_asset_id", "from_asset_id")

#: What a move is meant to change, each with why. A whole table is named alone; a column as
#: "table.column".
MOVES_THIS = {
    "asset_locations.root_id": "where the file is",
    "asset_locations.rel_path": "where the file is",
    "asset_locations.folder_id": "where the file is",
    "asset_locations.archive_rel_path": "where the archive the file is in is",
    "asset_locations.last_seen_at": "read again where it landed",
    "asset_locations.mtime": "the copy's own time on the new disk",
    "file_moves": "the move's own record, which Undo reads",
    "move_rules.said": "what the rule's last run said",
    "move_rules.updated_at": "when the rule last ran",
    "jobs": "the work queued around the move",
    "job_tallies": "the work queued around the move, counted",
    "job_family_tallies": "the work queued around the move, counted",
    "scan_archives": "the scan's memory of the archive goes with it",
    "backlog_clock": "when files last moved, for what reads only what changed",
    "backlog_moved": "when files last moved, for what reads only what changed",
    "viewer_entity_counts": "how many files each person sees in each place, counted again",
    "viewer_wall_totals": "how many files each person sees in each place, counted again",
    "viewer_order_keys": "the keys a guest's pages are sorted by, kept again for the new place",
    "viewer_leftover": "what a large take left to clear, cleared by the pages after a write",
    "visibility_places": "the places visibility is decided by",
    "visibility_owed": "visibility worked out again for the new place",
    "visibility_pending": "visibility worked out again for the new place",
    "visibility_moved": "visibility worked out again for the new place",
}

#: What Change location also changes, and only it: the folder becomes a library folder of its own.
CHANGE_ALSO = {
    "library_roots": "a library folder is added",
    "root_user_state": "a library folder is added",
    "folders.root_id": "the folder is the new library folder's",
    "folders.parent_id": "the folder is the new library folder's top",
    "folders.rel_path": "paths from the new top",
    "folders.name": "the top is named as the new place",
    "visibility_by_column": "the counts by folder name are filled again after the new name",
    "visibility_by_link_place": "the counts by folder name are filled again after the new name",
    "folder_ancestry": "the folder's chain is the new library folder's",
    "acl_grants": "what was shared or kept from above is given on the folder",
    "folder_user_state": "Hidden from above is Hidden on the folder",
    "root_import_prefs": "the new library folder answers as the old one did",
    "move_rules": "the rule that reached it from above is its own",
}

#: What a move of a file also writes: its line on App History.
TOLD_ALSO = {
    "workbench_decisions": "the move's line on App History, which Undo reads",
    "workbench_decision_subjects": "the file that line names",
    "workbench_press_totals": "the lines of one press, counted",
    "workbench_press_subjects": "the lines of one press, counted",
    "workbench_press_objects": "the lines of one press, counted",
}

#: What a guest's App History keeps from the record of acts, built and emptied by its own pages
#: whenever they run, whatever was pressed: the seeded act of this test is taken in by them
#: during any of the four moves. A row here follows that record, never a file's place.
PAGES_EMPTY = {
    "workbench_seen_presses": "the presses in a guest's sight, kept from the record",
    "workbench_seen_owed": "the files whose presses are to be looked at again",
    "workbench_seen_acts": "the lines still to be looked at",
    "workbench_seen_build": "how far the first building has come",
}

#: Empty between two writes, so a row seeded there means nothing.
SCRATCH = (
    "default_cover_owed",
    "visibility_decided",
    "visibility_read",
    "visibility_undecided",
    "visibility_was_list",
)

#: Columns read back as one of a few words the table does not list, each given one of them: a move
#: left part way by a stop, whose disks are not here, stays as it is while other files move.
ONE_OF_A_FEW = {"file_transfers.step": Step.INTENT.value}


#: A table's columns and its foreign keys, the table named as a parameter.
_COLUMNS = "SELECT * FROM pragma_table_info(?)"
_KEYS = "SELECT * FROM pragma_foreign_key_list(?)"
_IDENTIFIER = re.compile(r"[a-z_][a-z0-9_]*")


def _quoted(*names: str) -> str:
    """Table or column names read from the library's own `sqlite_master`, each checked to be a
    plain identifier, quoted and joined."""
    for name in names:
        if not _IDENTIFIER.fullmatch(name):
            raise ValueError(f"not a plain identifier: {name!r}")
    return ", ".join(f'"{name}"' for name in names)


def _marks(count: int) -> str:
    """As many `?` marks as values."""
    return ", ".join("?" * count)


def _sql(template: str, *parts: str) -> str:
    """The one place a statement here is put together: from `_quoted` names and `?` marks only,
    since the test reads every table whatever it is called."""
    return template.format(*parts)  # nosemgrep: sift-no-string-built-sql (names via _quoted)


REFUSED: dict[str, str] = {}


def _seed(path: Path, asset_id: str) -> list[str]:
    """A row about the file in every table that names one, in plain values, and a row for
    everything those rows point at; the tables seeded."""
    connection = sqlite3.connect(path)
    seeded: list[str] = []
    try:
        tables = connection.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table'"
            " AND sql NOT LIKE 'CREATE VIRTUAL%' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        for name, sql in tables:
            columns = connection.execute(_COLUMNS, (name,)).fetchall()
            if name in ("assets", "asset_locations", *SCRATCH) or not any(
                one[1] in NAMES_A_FILE for one in columns
            ):
                continue
            if _insert(connection, name, sql, asset_id, {}):
                seeded.append(name)
        _point_somewhere(connection, asset_id)
        connection.commit()
    finally:
        connection.close()
    return seeded


def _insert(
    connection: sqlite3.Connection, name: str, sql: str, asset_id: str, given: dict[str, object]
) -> bool:
    columns = connection.execute(_COLUMNS, (name,)).fetchall()
    values = {one[1]: _value(name, one, sql, asset_id) for one in columns} | given
    values = {key: value for key, value in values.items() if value is not None}
    names = _quoted(*values)
    try:
        connection.execute(
            _sql("INSERT INTO {} ({}) VALUES ({})", _quoted(name), names, _marks(len(values))),
            list(values.values()),
        )
    except sqlite3.DatabaseError as refused:
        REFUSED[name] = str(refused)
        return False
    return True


def _point_somewhere(connection: sqlite3.Connection, asset_id: str) -> None:
    """Every row seeded points at a row that is there: a person, a tag, a collection."""
    made: set[tuple[str, str, object]] = set()
    for _round in range(6):
        missing = connection.execute("PRAGMA foreign_key_check").fetchall()
        if not missing:
            return
        for table, _rowid, _parent, key in missing:
            rule = [one for one in connection.execute(_KEYS, (table,)) if one[0] == key]
            for _id, _seq, parent, child, column, *_rest in rule:
                column = column or "id"
                missing_from = _sql(
                    "SELECT DISTINCT {0} FROM {1} WHERE {0} IS NOT NULL"
                    " AND {0} NOT IN (SELECT {2} FROM {3})",
                    *(_quoted(one) for one in (child, table, column, parent)),
                )
                values = connection.execute(missing_from).fetchall()
                sql = connection.execute(
                    "SELECT sql FROM sqlite_master WHERE name = ?", (parent,)
                ).fetchone()[0]
                for (value,) in values:
                    if (parent, column, value) not in made:
                        made.add((parent, column, value))
                        _insert(connection, parent, sql, asset_id, {column: value})


def _value(table: str, column: tuple[Any, ...], sql: str, asset_id: str) -> object:
    """A plain value a column takes: the file's id where it names one, the first value a CHECK
    lists, a number rising with the column's place (an end after its start), or words."""
    position, name, kind, not_null, _default, primary = column
    if name in NAMES_A_FILE:
        return asset_id
    if f"{table}.{name}" in ONE_OF_A_FEW:
        return ONE_OF_A_FEW[f"{table}.{name}"]
    if not not_null and not primary:
        return None
    allowed = re.search(rf"\b{name}\b[^,]*?CHECK\s*\(\s*{name}\s+IN\s*\(\s*'([^']*)'", sql, re.I)
    if allowed:
        return allowed.group(1)
    kind = (kind or "").upper()
    if "INT" in kind or "REAL" in kind:
        return position + 1
    if "BLOB" in kind:
        return f"seed-{asset_id}".encode()
    return f"seed-{table}-{name}-{asset_id}"


def _snapshot(path: Path, left_out: dict[str, str]) -> dict[str, list[tuple[object, ...]]]:
    """Every table, its rows sorted, with what a move is meant to change left out."""
    connection = sqlite3.connect(path)
    try:
        out: dict[str, list[tuple[object, ...]]] = {}
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            " AND sql NOT LIKE 'CREATE VIRTUAL%'"
        ).fetchall()
        for (name,) in tables:
            if name in left_out or name.endswith(
                ("_data", "_idx", "_content", "_docsize", "_config")
            ):
                continue
            kept = [
                one[1]
                for one in connection.execute(_COLUMNS, (name,)).fetchall()
                if f"{name}.{one[1]}" not in left_out
            ]
            rows = connection.execute(
                _sql("SELECT {} FROM {}", _quoted(*kept), _quoted(name))
            ).fetchall()
            out[name] = sorted(rows, key=repr)
        return out
    finally:
        connection.close()


def _changed(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Each table that differs, as the rows gone and the rows come."""
    out: dict[str, Any] = {}
    for name in sorted(set(before) | set(after)):
        was, now = before.get(name) or [], after.get(name) or []
        if was != now:
            out[name] = {
                "gone": [one for one in was if one not in now],
                "come": [one for one in now if one not in was],
            }
    return out


def _every_exclusion_is_real(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        for named in MOVES_THIS | CHANGE_ALSO | TOLD_ALSO | PAGES_EMPTY:
            table, _, column = named.partition(".")
            columns = [one[1] for one in connection.execute(_COLUMNS, (table,))]
            assert columns and (not column or column in columns), named
    finally:
        connection.close()


@pytest.fixture
async def library(
    root: Root,
    root_path: Path,
    tmp_path: Path,
    temp_db: Database,
    scan: Any,  # noqa: F811
) -> Any:
    """One film and an archive of two pictures in `set/`, scanned and read."""
    (root_path / "set").mkdir(parents=True, exist_ok=True)
    (root_path / "set" / "a.mp4").write_bytes((CORPUS / "accepted.mp4").read_bytes())
    gallery(root_path / "set" / "shoot.zip", ["01.png", "02.png"], tmp_path)
    await scan(root)
    await temp_db.execute("UPDATE assets SET probed_at = 1")
    await temp_db.execute("DELETE FROM jobs WHERE type = ?", (taking_in.PROBE,))
    # The folder's own marks, which a change of its location keeps.
    await temp_db.execute(
        "UPDATE folders SET keep_local = 1, keep_from_swaps = 1, seen_mtime = 7 WHERE rel_path = 'set'"
    )


async def _ids(temp_db: Database) -> tuple[str, list[str]]:
    rows = await temp_db.fetch_all("SELECT asset_id, archive_rel_path FROM asset_locations")
    film = [str(one["asset_id"]) for one in rows if one["archive_rel_path"] is None]
    pictures = sorted(str(one["asset_id"]) for one in rows if one["archive_rel_path"] is not None)
    return film[0], pictures


async def _rule(moving: Mover, library_store: LibraryStore, root: Root, kept: Root) -> str:
    source = await library_store.upsert_folder(root.id, "set")
    target = await library_store.root_folder(kept.id)
    assert target is not None
    return (await moving.rules.put(source.id, target.id, Timing.FINISHED, now=1)).id


async def _by_move(
    moving: Organizer, library_store: LibraryStore, kept: Root, admin: Any, film: str
) -> None:
    target = await library_store.root_folder(kept.id)
    assert target is not None
    await moving.move(film, folder_id=target.id, actor=admin)


async def _by_change(
    moving: Mover, library_store: LibraryStore, root: Root, tmp_path: Path
) -> None:
    folder = await library_store.upsert_folder(root.id, "set")
    assert moving.changer is not None
    await moving.changer.start(folder.id, str(tmp_path / "elsewhere"), by=None)
    [payload] = [
        one for one in await moving._queue.queued_payloads(MOVE_FILES) if FOLDER_CHANGE in one
    ]
    await moving.run(_Task(payload))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "how", ["a file and an archive by a rule", "a Move between disks", "Change location"]
)
async def test_a_move_changes_nothing_but_the_location(
    how: str,
    library: Any,
    mover: Mover,  # noqa: F811
    organizer: Organizer,  # noqa: F811
    temp_db: Database,
    access: Repository,
    library_store: LibraryStore,
    root: Root,
    far: Root,  # noqa: F811
    tmp_path: Path,
) -> None:
    film, pictures = await _ids(temp_db)
    admin = await create_user(temp_db, Role.ADMIN)
    rule = await _rule(mover, library_store, root, far)
    path = tmp_path / "test.sqlite3"
    seeded = _seed(path, film)
    for one in pictures:
        _seed(path, one)
    assert len(seeded) > 60, "the file is given a row in every table that names one"
    for kind in (
        "asset_people",
        "asset_tags",
        "loops",
        "collection_items",
        "photo_set_items",
        "asset_usernames",
        "asset_user_state",
        "plays",
        "dedup_candidates",
        "produced_files",
        "semantic_indexed",
        "watermark_reads",
        "song_files",
        "download_items",
        "swap_landed_as",
        "face_references",
        "file_transfers",
    ):
        assert kind in seeded, (kind, REFUSED.get(kind))
    _every_exclusion_is_real(path)
    left_out = MOVES_THIS | PAGES_EMPTY | (CHANGE_ALSO if how == "Change location" else TOLD_ALSO)
    before = _snapshot(path, left_out)

    if how == "a file and an archive by a rule":
        await mover.run(_Task({"rule_id": rule}))  # type: ignore[arg-type]
    elif how == "a Move between disks":
        await _by_move(organizer, library_store, far, admin, film)
    else:
        await _by_change(mover, library_store, root, tmp_path)

    where = await temp_db.fetch_all("SELECT asset_id, root_id FROM asset_locations")
    moved = {str(one["asset_id"]) for one in where if one["root_id"] != root.id}
    assert moved == ({film} if how == "a Move between disks" else {film, *pictures})
    changed = _changed(before, _snapshot(path, left_out))
    assert changed == {}
