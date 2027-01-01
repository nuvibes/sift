# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from sift.kernel.db_base import DATABASE_FILENAME
from sift.kernel.db_schema import registered_components, too_old_to_bring_forward
from sift.kernel.long_paths import system_path
from sift.kernel.when import stamp as machine_stamp

LibraryVerdict = str

VERDICT_EMPTY: LibraryVerdict = "empty"
VERDICT_CURRENT: LibraryVerdict = "current"
VERDICT_OLDER: LibraryVerdict = "older"
VERDICT_NEWER: LibraryVerdict = "newer"
VERDICT_UNREADABLE: LibraryVerdict = "unreadable"


@dataclass(frozen=True)
class LibraryReport:
    database: Path
    verdict: LibraryVerdict
    on_disk: dict[str, int]
    expected: dict[str, int]
    detail: str = ""
    error: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "database": str(self.database),
            "verdict": self.verdict,
            "on_disk": dict(sorted(self.on_disk.items())),
            "expected": dict(sorted(self.expected.items())),
            "detail": self.detail,
            "error": self.error,
        }


def library_database(target: Path) -> Path:
    if target.suffix.lower() == ".sqlite3" and not target.is_dir():
        return target
    return target / DATABASE_FILENAME


def inspect_library(data_dir: Path) -> LibraryReport:
    return inspect_database(data_dir / DATABASE_FILENAME)


def inspect_database(database: Path) -> LibraryReport:
    expected = {name: one.version for name, one in registered_components().items()}
    if not database.exists():
        return LibraryReport(database, VERDICT_EMPTY, {}, expected)

    try:
        connection = sqlite3.connect(_read_only_uri(database), uri=True)
        connection.execute("PRAGMA trusted_schema=OFF")
    except sqlite3.Error as unopenable:
        return LibraryReport(database, VERDICT_UNREADABLE, {}, expected, error=str(unopenable))

    try:
        cursor = connection.execute("SELECT component, version FROM schema_version")
        on_disk = {str(name): int(version) for name, version in cursor.fetchall()}
    except sqlite3.DatabaseError as broken:
        if "no such table" in str(broken):
            return LibraryReport(database, VERDICT_EMPTY, {}, expected)
        return LibraryReport(database, VERDICT_UNREADABLE, {}, expected, error=str(broken))
    finally:
        connection.close()

    if not on_disk:
        return LibraryReport(database, VERDICT_EMPTY, {}, expected)

    ahead = sorted(
        name
        for name, version in on_disk.items()
        if name not in expected or version > expected[name]
    )
    if ahead:
        return LibraryReport(
            database,
            VERDICT_NEWER,
            on_disk,
            expected,
            "This library was last opened by a newer version of Sift than this one.",
        )

    refused = too_old_to_bring_forward(on_disk)
    if refused is not None:
        return LibraryReport(database, VERDICT_UNREADABLE, on_disk, expected, refused)

    behind = sorted(name for name, version in on_disk.items() if version < expected[name])
    if behind:
        return LibraryReport(
            database,
            VERDICT_OLDER,
            on_disk,
            expected,
            "This library was last opened by an older version of Sift.",
        )
    return LibraryReport(database, VERDICT_CURRENT, on_disk, expected)


def _read_only_uri(database: Path) -> str:
    # quirk: SQLite reads a raw # or ? in a URI as its end, and opens a different file
    whole = system_path(database.absolute())
    if whole != str(database.absolute()):
        # quirk: Python's as_uri writes a share or extended path with a server name in it, which SQLite refuses
        return f"file:{quote(whole, safe='')}?mode=ro"
    return f"{database.absolute().as_uri()}?mode=ro"


def copy_library_aside(data_dir: Path, *, now: float | None = None) -> Path:
    return copy_database_aside(data_dir / DATABASE_FILENAME, now=now)


def copy_database_aside(database: Path, *, now: float | None = None) -> Path:
    # quirk: SQLite in WAL mode keeps its newest rows in a side file, which a plain file copy misses
    beside = database.parent
    stamp = machine_stamp(now if now is not None else time.time(), "%Y%m%d-%H%M%S")
    snapshot = beside / f"sift-before-upgrade-{stamp}.sqlite3"
    counter = 1
    while snapshot.exists():
        snapshot = beside / f"sift-before-upgrade-{stamp}-{counter}.sqlite3"
        counter += 1
    # quirk: Python's sqlite3.connect creates an empty database where the path names none
    if not database.is_file():
        raise FileNotFoundError(f"there is no database at {database}")
    connection = sqlite3.connect(_read_only_uri(database), uri=True)
    connection.execute("PRAGMA trusted_schema=OFF")
    try:
        connection.execute("VACUUM INTO ?", (str(snapshot),))
    finally:
        connection.close()
    return snapshot


def vacuum_into(database: Path, target: Path) -> None:
    connection = sqlite3.connect(_read_only_uri(database), uri=True)
    try:
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("VACUUM INTO ?", (system_path(target),))
    finally:
        connection.close()


def adopt_database(source: Path, data_dir: Path) -> Path:
    if not os.path.isfile(system_path(source)):
        raise FileNotFoundError(f"there is no database at {source}")
    target = data_dir / DATABASE_FILENAME
    if target.exists():
        raise FileExistsError(f"there is already a library database at {target}")
    data_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(_read_only_uri(source), uri=True)
    connection.execute("PRAGMA trusted_schema=OFF")
    try:
        connection.execute("VACUUM INTO ?", (system_path(target),))
    finally:
        connection.close()
    return target


def held_open(database: Path) -> bool:
    # quirk: SQLite refuses an exclusive lock while any other connection is open, even an idle one
    if not database.is_file():
        return False
    connection = sqlite3.connect(database, timeout=0)
    try:
        connection.execute("PRAGMA locking_mode=EXCLUSIVE")
        connection.execute("BEGIN EXCLUSIVE")
        connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchall()
        connection.execute("COMMIT")
    except sqlite3.OperationalError:
        return True
    finally:
        connection.close()
    return False


def execute_blocking(database: Path, statement: str, params: tuple[object, ...] = ()) -> None:
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA trusted_schema=OFF")
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        connection.execute(statement, params)
        connection.commit()
    finally:
        connection.close()


def fetch_blocking(
    database: Path, statement: str, params: tuple[object, ...] = ()
) -> list[tuple[object, ...]]:
    connection = sqlite3.connect(_read_only_uri(database), uri=True)
    connection.execute("PRAGMA trusted_schema=OFF")
    try:
        return [tuple(row) for row in connection.execute(statement, params).fetchall()]
    finally:
        connection.close()
