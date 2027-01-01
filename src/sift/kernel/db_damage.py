# SPDX-License-Identifier: AGPL-3.0-or-later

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

# quirk: SQLite keeps the primary error code in the low byte of an extended one
_DAMAGE_CODES = frozenset({11, 26})
_DAMAGE_WORDS = ("database disk image is malformed", "file is not a database")

CHECK_EVERY_SECONDS = 24 * 60 * 60
CHECK_OVERDUE_SECONDS = 2 * CHECK_EVERY_SECONDS
CHECK_AFTER_IDLE_SECONDS = 15 * 60
CHECK_LOOK_EVERY_SECONDS = 5 * 60
CHECK_LOG_CAP_BYTES = 64 * 1024 * 1024
CHECK_OVERDUE_LOG_CAP_BYTES = 4 * CHECK_LOG_CAP_BYTES
CHECK_OVERDUE_PUT_OFF = 3


def check_cap(reason: str, put_off: int) -> int | None:
    if reason != "overdue":
        return CHECK_LOG_CAP_BYTES
    return CHECK_OVERDUE_LOG_CAP_BYTES if put_off < CHECK_OVERDUE_PUT_OFF else None


def check_due(*, since_last: float, idle_for: float, quiet: bool | None) -> str | None:
    if since_last >= CHECK_OVERDUE_SECONDS:
        return "overdue"
    if since_last < CHECK_EVERY_SECONDS:
        return None
    if quiet is None:
        return "idle" if idle_for >= CHECK_AFTER_IDLE_SECONDS else None
    return "quiet" if quiet else None


_QUICK_CHECK = "PRAGMA quick_check(20)"

REFUSAL = (
    "This library's database is damaged. Sift stopped saving changes to prevent more"
    " damage. Repair the library to continue."
)
READ_REFUSAL = (
    "Sift couldn't load this because the library's database is damaged. Repair the"
    " library, then try again."
)


def is_damage(error: BaseException) -> bool:
    if not isinstance(error, sqlite3.DatabaseError):
        return False
    code = getattr(error, "sqlite_errorcode", None)
    if isinstance(code, int) and code & 0xFF in _DAMAGE_CODES:
        return True
    text = str(error).lower()
    return any(words in text for words in _DAMAGE_WORDS)


class LibraryDamaged(DatabaseError):
    pass


@dataclass(frozen=True)
class Damage:
    found_at: float
    source: str
    detail: str
    statement: str | None


class DamageWatch:
    def __init__(self) -> None:
        self.damage: Damage | None = None

    @property
    def writing_stopped(self) -> bool:
        return self.damage is not None

    def noticed(self, error: BaseException, *, source: str, statement: str | None = None) -> None:
        if is_damage(error):
            self.found(source=source, detail=str(error), statement=statement)

    def found(self, *, source: str, detail: str, statement: str | None = None) -> None:
        if self.damage is not None:
            return
        self.damage = Damage(time.time(), source, detail, statement)
        log.error("db.damaged", source=source, detail=detail, statement=statement)

    def refuse(self) -> None:
        if self.damage is not None:
            raise LibraryDamaged(REFUSAL)


@dataclass(frozen=True)
class CheckProgress:
    read: int
    whole: int
    seconds_left: float | None


_CHECK_LOOK_STEPS = 10_000
_PACE_AFTER_SECONDS = 10.0


class QuickCheck:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._connection: sqlite3.Connection | None = None
        self._stopped = False
        self._began: float | None = None
        self._steps = 0
        self._pages = self._page_bytes = 0
        self._idle = threading.Event()
        self._idle.set()

    def run(self) -> list[str]:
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
        return self._idle.wait(timeout)

    def stop(self) -> None:
        self._stopped = True
        self.give_way()

    def give_way(self) -> None:
        connection = self._connection
        if connection is not None:
            connection.interrupt()


async def check_once(check: QuickCheck, watch: DamageWatch, *, reason: str) -> bool | None:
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
