# SPDX-License-Identifier: AGPL-3.0-or-later
"""Damage to the database file: noticed wherever a statement meets it, checked for on a timer, and
fatal to writing. A write into a damaged file can spread the damage (a broken free list hands out
pages still in use), so once any is seen nothing more is written until the file is repaired."""

from __future__ import annotations

import asyncio
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from sift.kernel.db_base import DatabaseError
from sift.kernel.db_library import _read_only_uri
from sift.kernel.log import get_logger

log = get_logger(__name__)

#: SQLite's primary result codes for a damaged file: SQLITE_CORRUPT and SQLITE_NOTADB. An extended
#: code (SQLITE_CORRUPT_INDEX and the like) carries its primary code in its low byte.
_DAMAGE_CODES = frozenset({11, 26})
_DAMAGE_WORDS = ("database disk image is malformed", "file is not a database")

#: How often a running install checks its file again.
CHECK_EVERY_SECONDS = 24 * 60 * 60
#: A check this overdue runs at the next look, quiet or not: never more than a day is skipped.
CHECK_OVERDUE_SECONDS = 2 * CHECK_EVERY_SECONDS
#: Where nobody has set quiet hours, a due check waits for this long with nothing written.
CHECK_AFTER_IDLE_SECONDS = 15 * 60
#: How often a due check looks for its moment.
CHECK_LOOK_EVERY_SECONDS = 5 * 60
#: The log a daily check may hold back from being copied in: past it the check gives way to the
#: writes, and runs again at a later look. Its read pins the log, which grows while it runs.
CHECK_LOG_CAP_BYTES = 64 * 1024 * 1024
#: An overdue check holds back four times that, and gives way past it this many times before it
#: runs whatever the log does: the log it pinned is copied in one turn of the writer afterwards,
#: about a second at this size.
CHECK_OVERDUE_LOG_CAP_BYTES = 4 * CHECK_LOG_CAP_BYTES
CHECK_OVERDUE_PUT_OFF = 3


def check_cap(reason: str, put_off: int) -> int | None:
    """The log a check for this reason may hold back, or None where it runs through whatever."""
    if reason != "overdue":
        return CHECK_LOG_CAP_BYTES
    return CHECK_OVERDUE_LOG_CAP_BYTES if put_off < CHECK_OVERDUE_PUT_OFF else None


def check_due(*, since_last: float, idle_for: float, quiet: bool | None) -> str | None:
    """Why the daily check runs now, or None while it waits.

    In quiet hours when they are set (`quiet` True or False), else once nothing has been written
    for `CHECK_AFTER_IDLE_SECONDS`; and whatever either says, once it is a day overdue."""
    if since_last >= CHECK_OVERDUE_SECONDS:
        return "overdue"
    if since_last < CHECK_EVERY_SECONDS:
        return None
    if quiet is None:
        return "idle" if idle_for >= CHECK_AFTER_IDLE_SECONDS else None
    return "quiet" if quiet else None


#: At most twenty problems listed; the first is enough to stop writing.
_QUICK_CHECK = "PRAGMA quick_check(20)"

#: Said to whatever asks to write once damage is found.
REFUSAL = (
    "Sift found damage in this library's database and has stopped writing to it, so nothing more "
    "is harmed. Nothing is being saved until the library is repaired."
)
#: Said to whatever asks to read a part of the file that is damaged.
READ_REFUSAL = (
    "Sift couldn't read this because this library's database is damaged. The library needs to be "
    "repaired before Sift can read it again."
)


def is_damage(error: BaseException) -> bool:
    """Whether this error is SQLite reporting a damaged database file."""
    if not isinstance(error, sqlite3.DatabaseError):
        return False
    code = getattr(error, "sqlite_errorcode", None)
    if isinstance(code, int) and code & 0xFF in _DAMAGE_CODES:
        return True
    text = str(error).lower()
    return any(words in text for words in _DAMAGE_WORDS)


class LibraryDamaged(DatabaseError):
    """A write refused because the database file is damaged."""


@dataclass(frozen=True)
class Damage:
    """The first sign of damage: when, what said so, and the statement it met it on."""

    found_at: float
    source: str
    detail: str
    statement: str | None


class DamageWatch:
    """One database's damage, once found. Writing stays stopped for the life of the process."""

    def __init__(self) -> None:
        self.damage: Damage | None = None

    @property
    def writing_stopped(self) -> bool:
        return self.damage is not None

    def noticed(self, error: BaseException, *, source: str, statement: str | None = None) -> None:
        """Record `error` as damage when it is; anything else passes."""
        if is_damage(error):
            self.found(source=source, detail=str(error), statement=statement)

    def found(self, *, source: str, detail: str, statement: str | None = None) -> None:
        """Stop writing. Said once, at the first sign: the rest are the same damage."""
        if self.damage is not None:
            return
        self.damage = Damage(time.time(), source, detail, statement)
        log.error("db.damaged", source=source, detail=detail, statement=statement)

    def refuse(self) -> None:
        """Raise `LibraryDamaged` once damage is found."""
        if self.damage is not None:
            raise LibraryDamaged(REFUSAL)


@dataclass(frozen=True)
class CheckProgress:
    """How far a check is: the bytes of the file it has read at the least, of how many in use, and
    the seconds left at the pace so far, or None before there is a pace to go by."""

    read: int
    whole: int
    seconds_left: float | None


#: Steps between two looks at a check's progress: a page of a table or an index is one step.
_CHECK_LOOK_STEPS = 10_000
#: A pace is not told from less than this.
_PACE_AFTER_SECONDS = 10.0


class QuickCheck:
    """`PRAGMA quick_check` on a read-only connection of its own, interruptible from another
    thread: it reads the whole file, seconds on a large library."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._connection: sqlite3.Connection | None = None
        self._stopped = False
        self._began: float | None = None
        self._steps = 0
        self._pages = self._page_bytes = 0
        # Clear while a check holds its connection open.
        self._idle = threading.Event()
        self._idle.set()

    def run(self) -> list[str]:
        """The problems found, empty when the file is sound. Blocking."""
        self._idle.clear()
        try:
            connection = sqlite3.connect(
                _read_only_uri(self.path), uri=True, check_same_thread=False
            )
            try:
                self._connection = connection
                if self._stopped:
                    raise sqlite3.OperationalError("interrupted")
                connection.execute("PRAGMA trusted_schema=OFF")
                self._page_bytes = int(connection.execute("PRAGMA page_size").fetchone()[0])
                whole = int(connection.execute("PRAGMA page_count").fetchone()[0])
                # An empty page is not read.
                self._pages = whole - int(connection.execute("PRAGMA freelist_count").fetchone()[0])
                self._steps, self._began = 0, time.monotonic()
                connection.set_progress_handler(self._stepped, _CHECK_LOOK_STEPS)
                rows = connection.execute(_QUICK_CHECK).fetchall()
            finally:
                self._connection = self._began = None
                connection.close()
        finally:
            self._idle.set()
        found = [str(row[0]) for row in rows]
        return [] if found == ["ok"] else found

    def _stepped(self) -> None:
        self._steps += _CHECK_LOOK_STEPS

    def progress(self) -> CheckProgress | None:
        """How far the check in flight is, or None with none in flight.

        SQLite takes a step for each page of a table or an index. The pages a long value runs on to
        are read without one, so this runs behind, never ahead, and the time left errs long. Then it
        compares each table with its indexes, whose length is not known ahead: that reads as all
        read."""
        began = self._began
        if began is None or not self._pages:
            return None
        read = min(self._steps, self._pages)
        took = time.monotonic() - began
        paced = 0 < read < self._pages and took >= _PACE_AFTER_SECONDS
        return CheckProgress(
            read=read * self._page_bytes,
            whole=self._pages * self._page_bytes,
            seconds_left=took / read * (self._pages - read) if paced else None,
        )

    def finished(self, timeout: float) -> bool:
        """Wait for a check in flight to let go of its connection. Blocking."""
        return self._idle.wait(timeout)

    def stop(self) -> None:
        """End a check in flight, and refuse one not yet begun."""
        self._stopped = True
        self.give_way()

    def give_way(self) -> None:
        """End a check in flight, leaving the next one free to run."""
        connection = self._connection
        if connection is not None:
            connection.interrupt()


async def check_once(check: QuickCheck, watch: DamageWatch, *, reason: str) -> bool | None:
    """One check off the event loop: True sound, False damaged, None not finished."""
    began = time.perf_counter()
    try:
        problems = await asyncio.to_thread(check.run)
    except sqlite3.Error as failure:
        if is_damage(failure):
            watch.found(source=f"check:{reason}", detail=str(failure))
            return False
        log.warning("db.check_unfinished", reason=reason, detail=str(failure))
        return None
    took_ms = round((time.perf_counter() - began) * 1000)
    if problems:
        watch.found(source=f"check:{reason}", detail="; ".join(problems[:5]))
        log.error("db.checked", reason=reason, ok=False, problems=len(problems), took_ms=took_ms)
        return False
    log.info("db.checked", reason=reason, ok=True, took_ms=took_ms)
    return True
