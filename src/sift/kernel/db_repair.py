# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rebuild a damaged library database into a fresh file, proven whole before it takes the place
of the old one, which is moved aside under a dated name until two backups are taken after it.

Run with Sift stopped: `python -m sift.kernel.db_repair <path to sift.sqlite3>`. The steps: a copy
through SQLite's backup (the log's pending writes included), `REINDEX` there (every index built
again from its table), `VACUUM INTO` a fresh file (every table rewritten), `REINDEX`, the write-ahead log turned
on, `integrity_check` and `foreign_key_check` clean, every table's row count the same as the copy's
and the schema the same; only then the swap.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import sqlite3
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sift.kernel.db_library import _read_only_uri
from sift.kernel.when import stamp as machine_stamp

_TABLES = (
    "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
)
_SCHEMA = "SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY type, name"
_FACTS = ("PRAGMA user_version", "PRAGMA application_id")
_COUNT_ONE = 'SELECT count(*) FROM "{table}" NOT INDEXED'
#: The side files a database in write-ahead mode keeps beside it.
_SIDE_FILES = ("-wal", "-shm")
#: The folder the damaged database is set aside in: the prefix, then the local moment and offset.
SET_ASIDE_PREFIX = "damaged-"
_LOCAL_STAMP = "%Y-%m-%d-%H%M%S"
_SET_ASIDE_STAMP = _LOCAL_STAMP + "%z"
_SET_ASIDE_NAME = re.compile(
    rf"^{SET_ASIDE_PREFIX}(?P<stamp>\d{{4}}-\d{{2}}-\d{{2}}-\d{{6}})(?P<offset>[+-]\d{{4}})?$"
)
#: Backups taken after a set-aside database before it is removed.
SET_ASIDE_OUTLIVED_BY = 2


class RepairFailed(RuntimeError):
    """The rebuilt file did not prove whole; nothing was moved."""


@dataclass
class Repaired:
    """What the repair did, for the person who ran it."""

    database: Path
    set_aside: Path
    tables: int
    rows: int
    #: Tables neither file could count (a virtual table whose module is not loaded here).
    uncounted: list[str] = field(default_factory=list)
    took_seconds: float = 0.0


def _read_only(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(_read_only_uri(path), uri=True)
    connection.execute("PRAGMA trusted_schema=OFF")
    return connection


def _counts(path: Path) -> dict[str, int | None]:
    """Every table's row count, read past its indexes; None where it cannot be counted."""
    connection = _read_only(path)
    try:
        counted: dict[str, int | None] = {}
        for (table,) in connection.execute(_TABLES).fetchall():
            name = str(table)
            try:
                quoted = name.replace('"', '""')
                # nosemgrep: sift-no-string-built-sql (a table name read off sqlite_schema)
                row = connection.execute(_COUNT_ONE.format(table=quoted)).fetchone()
                counted[name] = int(row[0])
            except sqlite3.Error:
                counted[name] = None
        return counted
    finally:
        connection.close()


def _facts(path: Path) -> tuple[object, ...]:
    """What must not change: the schema, word for word, and the version stamps."""
    connection = _read_only(path)
    try:
        schema = hashlib.sha256(repr(connection.execute(_SCHEMA).fetchall()).encode()).hexdigest()
        return (schema, *(connection.execute(one).fetchone()[0] for one in _FACTS))
    finally:
        connection.close()


#: The steps a repair says as it reaches them, in order.
STEPS = ("copying", "rebuilding", "proving", "swapping")


def _quietly(_step: str) -> None:
    """A repair nobody watches."""


def room_needed(database: Path) -> int:
    """Bytes a repair needs free beside the file: its copy and the rebuilt file."""
    sizes = (database.with_name(database.name + suffix) for suffix in ("", "-wal"))
    return 2 * sum(path.stat().st_size for path in sizes if path.exists())


def _rebuild(
    source: Path, copy: Path, rebuilt: Path, step: Callable[[str], None] = _quietly
) -> None:
    step("copying")
    reading = _read_only(source)
    try:
        writing = sqlite3.connect(copy)
        try:
            reading.backup(writing)
            # A plain file with no side files, read-only from here on.
            writing.execute("PRAGMA journal_mode=DELETE")
        finally:
            writing.close()
    finally:
        reading.close()
    step("rebuilding")
    fresh = sqlite3.connect(f"file:{rebuilt.as_posix()}", uri=True, isolation_level=None)
    try:
        fresh.execute("PRAGMA trusted_schema=OFF")
        fresh.execute("ATTACH DATABASE ? AS old", (_read_only_uri(copy),))
        _rebuild_into(fresh)
    finally:
        fresh.close()


#: Settled before the first table: they cannot change once the file holds one.
_LAYOUT = ("page_size", "auto_vacuum", "encoding")
#: The shadow tables a full-text table makes; its `rebuild` writes the index ones again from its
#: own content, so only the content and the settings are copied.
_FTS_SHADOWS = ("_data", "_idx", "_docsize", "_content", "_config")
_FTS_REBUILT = ("_data", "_idx", "_docsize")
_OLD_SCHEMA = "SELECT type, name, tbl_name, sql FROM old.sqlite_schema ORDER BY rowid"
_COPY_ROWS = (
    "INSERT INTO main.{table} ({keyed}) SELECT {keyed} FROM old.{table} NOT INDEXED WHERE 1"
)
_OLD_COLUMNS = "SELECT name, hidden FROM pragma_table_xinfo(?, 'old')"
_VIRTUAL_ROW = (
    "INSERT INTO sqlite_schema (type, name, tbl_name, rootpage, sql) VALUES ('table', ?, ?, 0, ?)"
)


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _is_fts5(sql: str) -> bool:
    return " USING FTS5" in sql.upper().replace("\n", " ")


def _fts_tables(path: Path) -> list[str]:
    connection = _read_only(path)
    try:
        rows = connection.execute("SELECT name, sql FROM sqlite_schema WHERE type = 'table'")
        return [str(name) for name, sql in rows if sql is not None and _is_fts5(str(sql))]
    finally:
        connection.close()


def _pragma(fresh: sqlite3.Connection, pragma: str) -> object:
    # nosemgrep: sift-no-string-built-sql (a pragma name from this module's own tuples)
    return fresh.execute(f"PRAGMA old.{pragma}").fetchone()[0]


def _set(fresh: sqlite3.Connection, pragma: str, value: object) -> None:
    said = repr(str(value)) if pragma == "encoding" else str(int(str(value)))
    # nosemgrep: sift-no-string-built-sql (a pragma name from this module, its value read back)
    fresh.execute(f"PRAGMA main.{pragma} = {said}")


def _rebuild_into(fresh: sqlite3.Connection) -> None:
    """Write every table of `old` into the empty `main` without reading one index: rows read past
    their indexes (`NOT INDEXED`), every index, view and trigger made afterwards from its SQL, each
    full-text table's index rebuilt from its content. Raises `RepairFailed` naming the table whose
    rows could not be read, before anything is moved."""
    for pragma in _LAYOUT:
        _set(fresh, pragma, _pragma(fresh, pragma))
    rows = [
        (str(kind), str(name), None if sql is None else str(sql))
        for kind, name, _table, sql in fresh.execute(_OLD_SCHEMA).fetchall()
    ]
    virtual = {
        name: sql
        for kind, name, sql in rows
        if kind == "table" and sql is not None and sql.upper().startswith("CREATE VIRTUAL TABLE")
    }
    fts = sorted(name for name, sql in virtual.items() if _is_fts5(sql))
    shadows = {name + part for name in fts for part in _FTS_SHADOWS}
    rebuilt = {name + part for name in fts for part in _FTS_REBUILT}
    fresh.execute("BEGIN")
    _make_tables(fresh, rows, virtual, set(fts), shadows)
    for kind, name, _sql in rows:
        if kind == "table" and name not in virtual and name not in rebuilt:
            _copy_rows(fresh, name, made=name in shadows)
    for name in fts:
        # nosemgrep: sift-no-string-built-sql (a table name read off sqlite_schema)
        fresh.execute(f"INSERT INTO {_quoted(name)} ({_quoted(name)}) VALUES ('rebuild')")  # noqa: S608
    for kind, _name, sql in rows:
        if kind in ("index", "view", "trigger") and sql is not None:
            fresh.execute(sql)
    for pragma in ("user_version", "application_id"):
        _set(fresh, pragma, _pragma(fresh, pragma))
    fresh.execute("COMMIT")


def _make_tables(
    fresh: sqlite3.Connection,
    rows: list[tuple[str, str, str | None]],
    virtual: dict[str, str],
    fts: set[str],
    shadows: set[str],
) -> None:
    """Every table, empty, from its own SQL; a full-text table makes its shadow tables itself."""
    # Writable for a table whose module is not loaded here, and for `sqlite_stat1`.
    fresh.execute("PRAGMA writable_schema = ON")
    for kind, name, sql in rows:
        if kind != "table" or sql is None or name == "sqlite_sequence" or name in shadows:
            continue
        if name in virtual and name not in fts:
            # Its rows live in its shadow tables, which are copied as tables after it.
            fresh.execute(_VIRTUAL_ROW, (name, name, sql))
        else:
            fresh.execute(sql)
    fresh.execute("PRAGMA writable_schema = OFF")


def _copy_rows(fresh: sqlite3.Connection, table: str, *, made: bool) -> None:
    """One table's rows, its row ids kept, read past every index of the damaged copy. `made`: a
    table its full-text module made with rows of its own, which the copy's replace."""
    columns = [
        str(name) for name, hidden in fresh.execute(_OLD_COLUMNS, (table,)) if hidden in (0, 1)
    ]
    listed = ", ".join(map(_quoted, columns))
    keyed = listed
    try:
        # nosemgrep: sift-no-string-built-sql (a table name read off sqlite_schema)
        fresh.execute(f"SELECT rowid FROM old.{_quoted(table)} LIMIT 0")  # noqa: S608
        keyed = "rowid, " + listed
    except sqlite3.OperationalError:
        pass  # a table WITHOUT ROWID: its key is among its columns
    if made or table == "sqlite_sequence":
        # nosemgrep: sift-no-string-built-sql (a table name read off sqlite_schema)
        fresh.execute(f"DELETE FROM main.{_quoted(table)}")  # noqa: S608
    try:
        # `WHERE 1`: a bare `SELECT` would let SQLite copy the table's pages as they stand.
        # nosemgrep: sift-no-string-built-sql (names read off sqlite_schema and its columns)
        fresh.execute(_COPY_ROWS.format(table=_quoted(table), keyed=keyed))
    except sqlite3.DatabaseError as unread:
        raise RepairFailed(
            f"The rows of {table} couldn't be read ({unread}), so no repair can keep them all. "
            "Nothing was moved."
        ) from unread


def _write_ahead(rebuilt: Path) -> None:
    """Turn the write-ahead log on, last: a file in that mode read read-only leaves side files."""
    fresh = sqlite3.connect(rebuilt, isolation_level=None)
    try:
        fresh.execute("PRAGMA journal_mode=WAL")
    finally:
        fresh.close()


def _prove(copy: Path, rebuilt: Path) -> tuple[dict[str, int | None], list[str]]:
    """The rebuilt file's checks and counts against the copy's; the problems, empty when whole."""
    problems: list[str] = []
    checked = _read_only(rebuilt)
    try:
        integrity = [str(row[0]) for row in checked.execute("PRAGMA integrity_check(20)")]
        if integrity != ["ok"]:
            problems.append("integrity: " + "; ".join(integrity[:5]))
        if checked.execute("PRAGMA foreign_key_check").fetchmany(1):
            problems.append("a foreign key points at nothing")
    finally:
        checked.close()
    before, after = _counts(copy), _counts(rebuilt)
    # A full-text index rebuilt from its content lays out its own rows anew.
    # Its rows are counted in its content table; counted through the table itself, the damaged
    # copy's figure would come from the index the repair rebuilt.
    laid_out = {name + part for name in _fts_tables(rebuilt) for part in ("", *_FTS_REBUILT)}
    differ = sorted(
        name
        for name in before.keys() | after.keys()
        if name not in laid_out and before.get(name) != after.get(name)
    )
    if differ:
        problems.append("row counts differ in " + ", ".join(differ[:10]))
    if _facts(copy) != _facts(rebuilt):
        problems.append("the schema or its version stamps changed")
    return after, problems


def set_aside_name(at: float) -> str:
    """The name of the folder a repair at `at` sets the damaged database aside in."""
    return SET_ASIDE_PREFIX + machine_stamp(at, _SET_ASIDE_STAMP)


def set_aside_moment(name: str) -> float | None:
    """When a repair set this folder aside, from its name; None for any other name. A name without
    its offset is local time, read as the later of an hour said twice."""
    found = _SET_ASIDE_NAME.match(name)
    if found is None:
        return None
    if found["offset"]:
        return datetime.strptime(found["stamp"] + found["offset"], _SET_ASIDE_STAMP).timestamp()
    return datetime.strptime(found["stamp"], _LOCAL_STAMP).replace(fold=1).timestamp()


def outlived_set_asides(folder: Path, backups: Sequence[float]) -> list[Path]:
    """The set-aside databases in `folder` with two backups taken after them. Blocking."""
    outlived: list[Path] = []
    for entry in sorted(folder.iterdir()):
        moment = set_aside_moment(entry.name)
        if moment is None or not entry.is_dir():
            continue
        if sum(one > moment for one in backups) >= SET_ASIDE_OUTLIVED_BY:
            outlived.append(entry)
    return outlived


def repair_database(
    database: Path, *, now: float | None = None, step: Callable[[str], None] = _quietly
) -> Repaired:
    """Rebuild `database`, prove the rebuilt file, then set the old one aside and swap. Blocking.

    Raises `RepairFailed`, with the old file still in place, when the rebuilt one is not whole."""
    began = time.monotonic()
    if not database.is_file():
        raise FileNotFoundError(f"there is no database at {database}")
    at = now if now is not None else time.time()
    stamp = machine_stamp(at, _LOCAL_STAMP)
    aside = database.parent / set_aside_name(at)
    if aside.exists():
        raise FileExistsError(f"{aside} is already there")
    work = database.parent / f"repair-{stamp}"
    work.mkdir()
    copy, rebuilt = work / "copy.sqlite3", work / "rebuilt.sqlite3"
    _rebuild(database, copy, rebuilt, step)
    step("proving")
    counts, problems = _prove(copy, rebuilt)
    if problems:
        raise RepairFailed(
            f"The rebuilt database isn't whole ({'; '.join(problems)}). Nothing was moved, and the "
            f"work is in {work}."
        )
    step("swapping")
    _write_ahead(rebuilt)
    aside.mkdir()
    for suffix in ("", *_SIDE_FILES):
        side = database.with_name(database.name + suffix)
        if side.exists():
            # nosemgrep: sift-no-file-removal-outside-delete-trash (the library's own database, kept aside)
            shutil.move(side, aside / side.name)
    # nosemgrep: sift-no-file-removal-outside-delete-trash (the rebuilt database into its place)
    shutil.move(rebuilt, database)
    # nosemgrep: sift-no-file-removal-outside-delete-trash (the repair's own working copy; the damaged file itself is kept)
    copy.unlink()
    # nosemgrep: sift-no-file-removal-outside-delete-trash (the repair's own working folder, empty)
    work.rmdir()
    uncounted = sorted(name for name, count in counts.items() if count is None)
    return Repaired(
        database=database,
        set_aside=aside,
        tables=len(counts),
        rows=sum(count for count in counts.values() if count is not None),
        uncounted=uncounted,
        took_seconds=round(time.monotonic() - began, 1),
    )


def _answer(text: str) -> None:
    # nosemgrep: sift-no-print-or-raw-logger (the command's answer to the person who ran it)
    print(text)


def main(argv: list[str]) -> int:
    """`python -m sift.kernel.db_repair <database>`, with Sift stopped."""
    if len(argv) != 1:
        _answer("usage: python -m sift.kernel.db_repair <path to sift.sqlite3>")
        return 2
    try:
        done = repair_database(Path(argv[0]))
    except (OSError, sqlite3.Error, RepairFailed) as failed:
        _answer(f"Not repaired: {failed}")
        return 1
    _answer(
        f"Repaired {done.database}: {done.tables} tables, {done.rows} rows, the same as before, in "
        f"{done.took_seconds} s. The damaged file is kept in {done.set_aside}."
    )
    if done.uncounted:
        _answer("Not counted, because their module isn't loaded here: " + ", ".join(done.uncounted))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
