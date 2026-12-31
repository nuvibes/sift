# SPDX-License-Identifier: AGPL-3.0-or-later
"""The passes' counts kept as rows: each count a term over the files, its total per media kind.

A write that can move a file into or out of a term marks the file in `backlog_moved`, in the
write's own transaction, by the triggers `marks` writes on every table a term reads. A read adds
in the files marked since that term was last folded, on a read connection, and the fold that
writes them into the rows runs behind it; so a count costs the files that moved rather than the
library, never waits on the writer, and is exact whenever it is read. A term is built
from the library the first time it is asked, and again when a check finds it disagreeing.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
import weakref
from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import structlog

from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.sql_splice import splice

log = structlog.get_logger(__name__)

#: How many terms are kept: one bit each of a file's mask. The least recently asked gives way.
TERMS_KEPT = 62

#: How often a kept count is walked again and compared, which is what bounds a missed mark.
CHECK_EVERY_SECONDS = 6 * 3600

#: How long a term read with nothing to fold goes without its last asked time moving.
ASKED_EVERY_SECONDS = 3600

#: How long a term nobody asks for keeps the marks it has not folded. Past it the term is set aside:
#: the marks go, and the next reader of it has it built again.
SET_ASIDE_SECONDS = 7 * 24 * 3600

#: The most marks one write lets go: those a term set aside kept may be one a file.
_PRUNED_PER_WRITE = 5000

#: Files evaluated per statement when folding, and per write when building.
_FOLD_PER_STATEMENT = 500
_BUILD_PER_WRITE = 500

#: Marked files folded per write, the page sized by what the last one held the writer for: a
#: bulk write marks the whole library, and folding that in one write holds every press behind it.
_FOLD_FIRST_PAGE = 500
_FOLD_MOST_PAGE = 5000
_FOLD_LEAST_PAGE = 50

#: The build of a new term, by its task's name, for whoever must wait for it.
BUILD_TASK = "backlog.build"

#: The most marked files a read evaluates itself. A read further behind than this (a scan that
#: touched the library) answers "not kept" and leaves the marks to the paced fold: a press then
#: starts a run that weighs itself rather than paying for the whole library's marks.
READ_MOST_MARKS = 5000

#: A file's kind as these counts keep it: its media kind, and a video's length beside it
#: (`video:12`), in the steps the sampler's ladder changes at, so what a pass has left can be
#: priced by the frames it reads (`by_length`).
KIND_AND_LENGTH = (
    "CASE WHEN a.media_type <> 'video' OR COALESCE(a.duration_ms, 0) <= 0 THEN a.media_type"
    " WHEN a.duration_ms <= 20000 THEN 'video:' || ((a.duration_ms + 999) / 1000)"
    " WHEN a.duration_ms <= 60000 THEN 'video:' || ((a.duration_ms + 2999) / 3000 * 3)"
    " WHEN a.duration_ms <= 300000 THEN 'video:' || ((a.duration_ms + 9999) / 10000 * 10)"
    " ELSE 'video:301' END"
)

_CREATE_CLOCK = """
CREATE TABLE IF NOT EXISTS backlog_clock (
  id  INTEGER PRIMARY KEY CHECK (id = 1),
  seq INTEGER NOT NULL
)
"""

_SEED_CLOCK = "INSERT OR IGNORE INTO backlog_clock (id, seq) VALUES (1, 0)"

# No foreign key on either: a file that has left is marked and folded out like any other.
_CREATE_MOVED = """
CREATE TABLE IF NOT EXISTS backlog_moved (
  asset_id TEXT PRIMARY KEY,
  seq      INTEGER NOT NULL
) WITHOUT ROWID
"""

_CREATE_TERMS = """
CREATE TABLE IF NOT EXISTS backlog_terms (
  bit        INTEGER PRIMARY KEY CHECK (bit BETWEEN 0 AND 61),
  signature  TEXT NOT NULL UNIQUE,
  folded_to  INTEGER NOT NULL,
  asked_at   INTEGER NOT NULL,
  checked_at INTEGER NOT NULL,
  building   INTEGER NOT NULL DEFAULT 0
)
"""

_CREATE_FILES = """
CREATE TABLE IF NOT EXISTS backlog_files (
  asset_id TEXT PRIMARY KEY,
  kind     TEXT NOT NULL,
  mask     INTEGER NOT NULL
) WITHOUT ROWID
"""

_CREATE_COUNTS = """
CREATE TABLE IF NOT EXISTS backlog_counts (
  bit  INTEGER NOT NULL,
  kind TEXT NOT NULL,
  n    INTEGER NOT NULL,
  PRIMARY KEY (bit, kind)
) WITHOUT ROWID
"""

TABLES = (
    _CREATE_CLOCK,
    _SEED_CLOCK,
    _CREATE_MOVED,
    "CREATE INDEX IF NOT EXISTS ix_backlog_moved_seq ON backlog_moved(seq)",
    _CREATE_TERMS,
    _CREATE_FILES,
    _CREATE_COUNTS,
)

# A delete then an insert, never OR REPLACE: a trigger's conflict clause gives way to the one on
# the statement that fired it, and an upsert or OR IGNORE there would fail or drop the mark.
_MARK = (
    "UPDATE backlog_clock SET seq = seq + 1 WHERE id = 1;"
    " DELETE FROM backlog_moved WHERE asset_id = <<ID>>;"
    " INSERT INTO backlog_moved (asset_id, seq)"
    " VALUES (<<ID>>, (SELECT seq FROM backlog_clock WHERE id = 1));"
)


#: Each table that marks, and the columns an update of it marks on; None is every column. A kept
#: term may read only these (`unwatched`).
WATCHED: dict[str, frozenset[str] | None] = {}


def marks(table: str, column: str = "asset_id", *, watched: Sequence[str] = ()) -> tuple[str, ...]:
    """The triggers that mark a file whenever a row of `table` naming it is written. `watched`
    narrows an update to those columns, and to a value that changed; none is every update."""
    WATCHED[table] = frozenset(watched) if watched else None
    named = f"backlog_{table}"
    changed = " OR ".join(f"OLD.{one} IS NOT NEW.{one}" for one in watched)
    on_update = f"AFTER UPDATE ON {table}"
    if watched:
        on_update = f"AFTER UPDATE OF {', '.join(watched)} ON {table} WHEN {changed}"
    old, new = _MARK.replace("<<ID>>", f"OLD.{column}"), _MARK.replace("<<ID>>", f"NEW.{column}")
    return (
        f"CREATE TRIGGER IF NOT EXISTS {named}_added AFTER INSERT ON {table} BEGIN {new} END",
        f"CREATE TRIGGER IF NOT EXISTS {named}_removed AFTER DELETE ON {table} BEGIN {old} END",
        f"CREATE TRIGGER IF NOT EXISTS {named}_moved {on_update} BEGIN {old} {new} END",
    )


@dataclass(frozen=True, slots=True)
class Term:
    """One count: a condition over the assets row `a`, its values bound in order."""

    condition: str
    params: tuple[Any, ...] = ()

    @property
    def signature(self) -> str:
        # With how the kinds are kept: a term counted under other kinds is another count.
        text = json.dumps([KIND_AND_LENGTH, self.condition, list(self.params)], default=str)
        return hashlib.sha256(text.encode()).hexdigest()


#: The file's own columns a kept count may read (over the row `a`): an update of `assets` marks
#: the file only when one of these changes (`content.schema`). A term reading any other column,
#: of this or any table, is never kept (`StoredCounts.totals` walks it instead), so no count can
#: go stale without a mark.
COUNTED_ASSET_COLUMNS = (
    "id",
    "identity",
    "media_type",
    "mime",
    "width",
    "height",
    "duration_ms",
    "fps",
    "size_bytes",
    "container",
    "vcodec",
    "acodec",
    "bit_depth",
    "phash",
    "videohash",
    "added_at",
    "probed_at",
    "interleave_gap",
    "oshash",
    "video_phash",
    "identity_version",
    "whole_digest",
    "color_transfer",
    "stranded_at",
    "fingerprint_version",
    "audio_channels",
    "audio_sample_rate",
    "video_duration_ms",
    "classified_version",
    "music",
    "still_at_ms",
)

#: A term's text in reading order: a bracket, a table read with its alias if it gives one (a
#: table-valued function is not a table), or a column named through an alias or a table.
_TERM_PARTS = re.compile(
    r"(?P<open>\()|(?P<close>\))"
    r"|\b(?:FROM|JOIN)\s+(?P<table>[a-z_]+)\b(?!\s*\()(?:\s+(?:AS\s+)?(?!(?:WHERE|ON|JOIN|LEFT"
    r"|INNER|CROSS|USING|GROUP|ORDER|LIMIT|UNION)\b)(?P<alias>[a-z_]+))?"
    r"|\b(?P<of>[A-Za-z_]+)\.(?P<column>[a-z_]+)\b",
    re.IGNORECASE,
)


@dataclass
class _Scope:
    """One bracket of a term: the aliases its FROM gives, and the columns named inside it."""

    parent: _Scope | None
    aliases: dict[str, str]
    named: list[tuple[str, str]]

    def table_of(self, alias: str) -> str:
        scope: _Scope | None = self
        while scope is not None:
            if alias in scope.aliases:
                return scope.aliases[alias]
            scope = scope.parent
        return alias


def unwatched(term: Term) -> set[str]:
    """The `table.column` pairs this term reads that no mark watches an update of; empty for one
    that can be kept. Each alias is resolved in the bracket that gives it (`a` is the file), and
    one naming no table that marks is never kept."""
    top = _Scope(None, {"a": "assets", "assets": "assets"}, [])
    scopes, scope = [top], top
    for part in _TERM_PARTS.finditer(term.condition):
        if part["open"]:
            scope = _Scope(scope, {}, [])
            scopes.append(scope)
        elif part["close"]:
            scope = scope.parent or top
        elif part["table"]:
            scope.aliases[part["table"]] = part["table"]
            scope.aliases[part["alias"] or part["table"]] = part["table"]
        else:
            scope.named.append((part["of"], part["column"]))
    missing: set[str] = set()
    for one in scopes:
        for alias, column in one.named:
            table = one.table_of(alias)
            watched = WATCHED.get(table, frozenset())
            if watched is not None and column not in watched:
                missing.add(f"{table}.{column}")
    return missing


_NOW = "SELECT seq FROM backlog_clock WHERE id = 1"

_TERMS_OF = (
    "SELECT bit, signature, folded_to, asked_at, checked_at, building FROM backlog_terms"
    " WHERE signature IN (SELECT value FROM json_each(?))"
)

_BITS_TAKEN = "SELECT bit FROM backlog_terms ORDER BY asked_at, bit"

_NEW_TERM = (
    "INSERT INTO backlog_terms (bit, signature, folded_to, asked_at, checked_at, building)"
    " VALUES (?, ?, ?, ?, ?, 1)"
)

_BUILT = "UPDATE backlog_terms SET building = 0 WHERE bit = ?"

_FORGET_TERM = "DELETE FROM backlog_terms WHERE bit = ?"

_FORGET_COUNTS = "DELETE FROM backlog_counts WHERE bit = ?"

_CLEAR_BIT = "UPDATE backlog_files SET mask = mask & ~(1 << ?) WHERE (mask & (1 << ?)) <> 0"

_DROP_EMPTY = "DELETE FROM backlog_files WHERE mask = 0"

_MOVED_SINCE = "SELECT asset_id FROM backlog_moved WHERE seq > ? ORDER BY seq"

#: How many files are marked since, read no further than the bound it is asked against.
_MARKED_UP_TO = "SELECT COUNT(*) AS n FROM (SELECT 1 FROM backlog_moved WHERE seq > ? LIMIT ?)"
_LEAST_FOLDED = (
    "SELECT COUNT(*) AS kept, MIN(folded_to) AS folded_to, (SELECT seq FROM backlog_clock WHERE id = 1)"
    " AS seq FROM backlog_terms WHERE signature IN (SELECT value FROM json_each(?)) AND building = 0"
)

_MOVED_PAGE = "SELECT asset_id, seq FROM backlog_moved WHERE seq > ? ORDER BY seq LIMIT ?"

_FILES_OF = (
    "SELECT asset_id, kind, mask FROM backlog_files"
    " WHERE asset_id IN (SELECT value FROM json_each(?))"
)

_KEEP_FILE = (
    "INSERT INTO backlog_files (asset_id, kind, mask) VALUES (?, ?, ?)"
    " ON CONFLICT(asset_id) DO UPDATE SET kind = excluded.kind, mask = excluded.mask"
)

_DROP_FILE = "DELETE FROM backlog_files WHERE asset_id = ?"

_ADD_COUNT = (
    "INSERT INTO backlog_counts (bit, kind, n) VALUES (?, ?, ?)"
    " ON CONFLICT(bit, kind) DO UPDATE SET n = n + excluded.n"
)

_COUNTS_OF = (
    "SELECT bit, kind, n FROM backlog_counts"
    " WHERE bit IN (SELECT value FROM json_each(?)) AND n <> 0"
)

_FOLDED = (
    "UPDATE backlog_terms SET folded_to = ?, asked_at = ?"
    " WHERE bit IN (SELECT value FROM json_each(?))"
)

#: Both name the signature: a term given up during its check may have handed its bit on.
_CHECKED = "UPDATE backlog_terms SET checked_at = ? WHERE bit = ? AND signature = ?"

_STILL_KEPT = "SELECT 1 FROM backlog_terms WHERE bit = ? AND signature = ?"

#: `building` of a term set aside: read as one left half built is, so asking it builds it again.
_ASIDE = 2

_SET_ASIDE = "UPDATE backlog_terms SET building = ? WHERE building <> ? AND asked_at < ?"

_PRUNE = (
    "DELETE FROM backlog_moved WHERE asset_id IN (SELECT asset_id FROM backlog_moved"
    " WHERE seq <= (SELECT MIN(folded_to) FROM backlog_terms WHERE building <> ?)"
    " ORDER BY seq LIMIT ?)"
)

#: Each term's value for some files; `<<TERMS>>` is `(condition) AS tN`, the constants only.
_EVALUATE = splice(
    "SELECT a.id AS id, {{KIND}} AS kind, <<TERMS>> FROM assets a"
    " WHERE a.id IN (SELECT value FROM json_each(?))",
    KIND=KIND_AND_LENGTH,
)

_EVALUATE_AFTER = splice(
    "SELECT a.id AS id, {{KIND}} AS kind, <<TERMS>> FROM assets a"
    " WHERE a.id > ? ORDER BY a.id LIMIT ?",
    KIND=KIND_AND_LENGTH,
)

#: The check: the same terms walked over every file, by kind.
_WALK = splice("SELECT {{KIND}} AS kind, <<SUMS>> FROM assets a GROUP BY 1", KIND=KIND_AND_LENGTH)

Totals = dict[str, int]


def by_length(totals: Mapping[str, int]) -> tuple[dict[str, int], dict[int, int]]:
    """Files counted by `KIND_AND_LENGTH`, by media kind alone, and the videos of a known length
    by its seconds."""
    kinds: dict[str, int] = {}
    lengths: dict[int, int] = {}
    for one, n in totals.items():
        kind, _, seconds = one.partition(":")
        kinds[kind] = kinds.get(kind, 0) + n
        if seconds:
            lengths[int(seconds)] = lengths.get(int(seconds), 0) + n
    return kinds, lengths


def _evaluating(statement: str, terms: Sequence[Term]) -> tuple[str, list[Any]]:
    """`_EVALUATE` or `_EVALUATE_AFTER` naming each term `tN` by position, and the terms' values
    in `?` order. Only each term's constant condition goes in as text."""
    text = ", ".join(f"({one.condition}) AS t{n}" for n, one in enumerate(terms))
    return statement.replace("<<TERMS>>", text), [value for one in terms for value in one.params]


def _walking(term: Term) -> str:
    """`_WALK` for one term, its constant condition the only text that goes in."""
    return _WALK.replace("<<SUMS>>", f"SUM(({term.condition})) AS n")


class _Fold:
    """What evaluating some files changes: their rows, and the counts moved per bit and kind."""

    def __init__(self) -> None:
        self.rows: dict[str, tuple[str, int]] = {}
        self.dropped: list[str] = []
        self.counts: dict[tuple[int, str], int] = {}

    def add(self, bit: int, kind: str, by: int) -> None:
        self.counts[(bit, kind)] = self.counts.get((bit, kind), 0) + by

    def file(
        self, asset_id: str, stored: tuple[str, int] | None, now: Any, bits: Sequence[int]
    ) -> None:
        """One file: `stored` its kind and mask, `now` its evaluated row (None: gone)."""
        kind, mask = stored if stored is not None else (None, 0)
        if now is not None and kind != now["kind"]:
            # Every bit it carries moves with it, so each count stays the sum of its rows.
            for bit in _bits_of(mask):
                self.add(bit, str(kind), -1)
                self.add(bit, str(now["kind"]), 1)
            kind = str(now["kind"])
        if kind is None:
            return
        for n, bit in enumerate(bits):
            wanted = now is not None and bool(now[f"t{n}"])
            if wanted != bool(mask >> bit & 1):
                mask ^= 1 << bit
                self.add(bit, kind, 1 if wanted else -1)
        if stored is not None and (kind, mask) == stored:
            return
        if mask:
            self.rows[asset_id] = (kind, mask)
        elif stored is not None:
            self.dropped.append(asset_id)

    async def write(self, connection: Connection) -> None:
        if self.rows:
            await connection.executemany(
                _KEEP_FILE, [(key, kind, mask) for key, (kind, mask) in self.rows.items()]
            )
        if self.dropped:
            await connection.executemany(_DROP_FILE, [(key,) for key in self.dropped])
        moved_counts = [(bit, kind, by) for (bit, kind), by in self.counts.items() if by]
        if moved_counts:
            await connection.executemany(_ADD_COUNT, moved_counts)


def _bits_of(mask: int) -> list[int]:
    return [bit for bit in range(TERMS_KEPT) if mask >> bit & 1]


async def _apply(
    connection: Connection, ids: Sequence[str], rows: Iterable[Any], bits: Sequence[int]
) -> None:
    """Bring these files' rows and the counts in step with their evaluated `rows`."""
    stored = {
        str(row["asset_id"]): (str(row["kind"]), int(row["mask"]))
        for row in await connection.execute_fetchall(_FILES_OF, (json.dumps(list(ids)),))
    }
    now = {str(row["id"]): row for row in rows}
    fold = _Fold()
    for asset_id in ids:
        fold.file(asset_id, stored.get(asset_id), now.get(asset_id), bits)
    await fold.write(connection)


#: Every kept count of this process, so a shutdown can stop their builds before the database closes.
_EVERY: weakref.WeakSet[StoredCounts] = weakref.WeakSet()


async def stop_builds() -> None:
    """Stop every build under way and start none after: a build left running past the close
    fails on a closed database. One stopped half way is started again on the next start."""
    for kept in list(_EVERY):
        await kept.stop()


class StoredCounts:
    """The terms' counts, read from their rows. One per database."""

    def __init__(self, database: Database, clock: Any) -> None:
        self._db = database
        self._clock = clock
        #: The terms this process is building: a reader asking one meanwhile walks instead.
        self._building: set[str] = set()
        self._builds: set[asyncio.Task[None]] = set()
        #: The terms read since the last fold, and the one fold under way.
        self._to_fold: dict[str, Term] = {}
        self._folding: asyncio.Task[None] | None = None
        #: The terms read with a check due, and the one check under way.
        self._to_check: dict[str, Term] = {}
        self._checking: asyncio.Task[None] | None = None
        #: The terms whose bits are being claimed behind a read that could not answer.
        self._ensuring: set[str] = set()
        #: The terms whose columns of the file are all watched, so each is looked at one time.
        self._checked_columns: set[str] = set()
        self._stopped = False
        _EVERY.add(self)

    async def settled(self) -> None:
        """Wait for the builds under way to end."""
        while self._builds:
            await asyncio.gather(*self._builds)

    async def stop(self) -> None:
        """Cancel the builds under way and refuse new ones: every count walks from here on."""
        self._stopped = True
        builds = list(self._builds)
        for task in builds:
            task.cancel()
        await asyncio.gather(*builds, return_exceptions=True)

    async def totals(
        self, terms: Sequence[Term], *, snapshot: Connection | None = None
    ) -> list[Totals] | None:
        """Each term's count per media kind, in order; None where the caller must walk: a term
        not built yet, which is then built in the background, or one a check found wrong.

        Read on a read connection, never the writer: the stored counts plus what the files marked
        since each term was folded change, all from one snapshot, so the answer is exact and a
        reader never queues behind a write. Folding those files into the rows runs behind it, and
        so does a check that is due: a read costs the files that moved, never the library. A term
        the snapshot cannot answer is claimed and built behind the answer too, so a press never
        waits on the writer here. In the caller's own `snapshot`, where one is given."""
        unique = list(dict.fromkeys(terms))
        if (
            self._stopped
            or len(unique) > TERMS_KEPT
            or any(one.signature in self._building for one in unique)
            or not self._watched(unique)
        ):
            return None
        read = await self._read(unique, snapshot)
        if read is not None:
            counted, behind, due = read
            if behind:
                self._fold_behind(unique)
            if counted is None:
                # Too far behind to add the marks in here (`READ_MOST_MARKS`): the fold catches up.
                return None
            if due:
                self._check_behind(unique)
            return [counted[one.signature] for one in terms]
        self._ensure_behind(unique)
        return None

    def _watched(self, terms: Sequence[Term]) -> bool:
        """Whether every column of the file these terms read is one a mark watches; a term that
        reads another is walked every time, and said once."""
        for term in terms:
            if term.signature in self._checked_columns:
                continue
            missing = unwatched(term)
            if missing:
                log.warning("backlog.unwatched_column", columns=sorted(missing))
                return False
            self._checked_columns.add(term.signature)
        return True

    async def _read(
        self, terms: Sequence[Term], snapshot: Connection | None
    ) -> tuple[dict[str, Totals] | None, bool, bool] | None:
        """Each term's count by signature from one read snapshot, whether a fold is owed and
        whether a check is due; None when a term is not kept and built: the writer's path decides."""
        if snapshot is None:
            async with one_snapshot(self._db) as connection:
                return await self._read(terms, connection)
        if await _too_far_behind(snapshot, terms):
            return None, True, False
        return await _read_counts(snapshot, terms, int(self._clock()))

    def _fold_behind(self, terms: Sequence[Term]) -> None:
        """Fold the files marked since into the rows, one fold at a time, never awaited."""
        self._to_fold.update((one.signature, one) for one in terms)
        if self._folding is not None or self._stopped:
            return
        task = asyncio.create_task(self._fold_pending(), name="backlog.fold")
        self._folding = task
        self._builds.add(task)
        task.add_done_callback(self._builds.discard)

    async def _fold_pending(self) -> None:
        """The marks a paced page per write, so a bulk write's marks never hold the writer long."""
        pacer = PagePacer(_FOLD_FIRST_PAGE, most=_FOLD_MOST_PAGE, least=_FOLD_LEAST_PAGE)
        try:
            while self._to_fold and not self._stopped:
                pending = list(self._to_fold.values())
                self._to_fold.clear()
                more = True
                while more and not self._stopped:
                    async with self._db.write() as connection:
                        began = time.monotonic()
                        more = await self._fold(connection, pending, pacer.size)
                    pacer.held((time.monotonic() - began) * 1000)
                    await asyncio.sleep(pacer.pause)
        except Exception:
            # The marks stay, so the next fold takes them; a read meanwhile adds them in itself.
            log.exception("backlog.fold_stopped", terms=len(self._to_fold))
        finally:
            self._folding = None

    def _check_behind(self, terms: Sequence[Term]) -> None:
        """Check the due terms against a walk, one check at a time, never awaited."""
        self._to_check.update((one.signature, one) for one in terms)
        if self._checking is not None or self._stopped:
            return
        task = asyncio.create_task(self._check_pending(), name="backlog.check")
        self._checking = task
        self._builds.add(task)
        task.add_done_callback(self._builds.discard)

    async def _check_pending(self) -> None:
        try:
            while self._to_check and not self._stopped:
                pending = list(self._to_check.values())
                self._to_check.clear()
                for term in pending:
                    await self._check(term)
        except Exception:
            # Still due, so the next read asks again.
            log.exception("backlog.check_stopped", terms=len(self._to_check))
        finally:
            self._checking = None

    async def _check(self, term: Term) -> None:
        """Walk one term once its check is due and compare, the kept count and the walk from one
        read snapshot so they agree exactly when the count is right. The writer is taken only to
        record the check, or to forget a count that disagrees, which is then built again."""
        async with one_snapshot(self._db) as connection:
            found = await _checked(connection, term, int(self._clock()))
        if found is None:
            return
        bit, agrees, kept, walked = found
        async with self._db.write() as connection:
            if agrees:
                await connection.execute(_CHECKED, (int(self._clock()), bit, term.signature))
                return
            still = await connection.execute_fetchall(_STILL_KEPT, (bit, term.signature))
            if still:
                log.warning("backlog.mismatch", kept=kept, walked=walked)
                await _forget(connection, bit)

    def _ensure_behind(self, terms: Sequence[Term]) -> None:
        """Claim the terms the snapshot could not answer under the writer, never awaited: a term
        to build is built from there, one built since the snapshot is folded from there."""
        wanted = [one for one in terms if one.signature not in self._ensuring]
        if not wanted or self._stopped:
            return
        self._ensuring |= {one.signature for one in wanted}
        task = asyncio.create_task(self._ensure_now(wanted), name="backlog.ensure")
        self._builds.add(task)
        task.add_done_callback(self._builds.discard)

    async def _ensure_now(self, terms: Sequence[Term]) -> None:
        try:
            if await self._ensure(terms) is not None:
                self._fold_behind(terms)
        except Exception:
            # Nothing claimed stays half done: the next read asks again.
            log.exception("backlog.ensure_stopped", terms=len(terms))
        finally:
            self._ensuring -= {one.signature for one in terms}

    async def _ensure(self, terms: Sequence[Term]) -> dict[str, int] | None:
        """Each term's bit; None once the terms not kept yet are being built."""
        now = int(self._clock())
        async with self._db.write() as connection:
            known = {
                str(row["signature"]): row
                for row in await connection.execute_fetchall(
                    _TERMS_OF, (json.dumps([one.signature for one in terms]),)
                )
            }
            # Left half built by a process that stopped: started again from nothing.
            for signature, row in list(known.items()):
                if row["building"]:
                    await _forget(connection, int(row["bit"]))
                    del known[signature]
            bits = {key: int(row["bit"]) for key, row in known.items()}
            new = [one for one in terms if one.signature not in bits]
            if new:
                bits.update(await _take_bits(connection, new, set(bits.values()), now))
                # Claimed before the writer is let go, so no other reader takes them as left over.
                self._building |= {one.signature for one in new}
        if not new:
            return bits
        # In the background: the asker walks this once rather than wait for the library.
        task = asyncio.create_task(self._build(new, bits), name=BUILD_TASK)
        self._builds.add(task)
        task.add_done_callback(self._builds.discard)
        return None

    async def _build(self, terms: Sequence[Term], bits: dict[str, int]) -> None:
        """Count new terms over every file, a page per write so the writer is never held long."""
        signatures = {one.signature for one in terms}
        try:
            statement, params = _evaluating(_EVALUATE_AFTER, terms)
            order = [bits[one.signature] for one in terms]
            after = ""
            while True:
                async with self._db.write() as connection:
                    rows = list(
                        await connection.execute_fetchall(
                            statement, (*params, after, _BUILD_PER_WRITE)
                        )
                    )
                    ids = [str(row["id"]) for row in rows]
                    await _apply(connection, ids, rows, order)
                if len(ids) < _BUILD_PER_WRITE:
                    break
                after = ids[-1]
            async with self._db.write() as connection:
                await connection.executemany(_BUILT, [(bit,) for bit in order])
        except Exception:
            # Left marked as building, so the next asker starts it again; the count walks meanwhile.
            log.exception("backlog.build_stopped", terms=len(terms))
        finally:
            self._building -= signatures

    async def _fold(self, connection: Connection, terms: Sequence[Term], most: int) -> bool:
        """At most `most` of the files marked since each term was last read, evaluated again for
        it, in the order they were marked, and the term folded to the last of them. True while
        marks are left; False once none are, or when a term was given up meanwhile to another
        reader's, which folds nothing."""
        (clock,) = await connection.execute_fetchall(_NOW, ())
        top = int(clock[0])
        rows = await connection.execute_fetchall(
            _TERMS_OF, (json.dumps([one.signature for one in terms]),)
        )
        by_term = {str(row["signature"]): row for row in rows if row["building"] != _ASIDE}
        if len(by_term) < len(terms):
            return False
        groups: dict[int, list[Term]] = {}
        for one in terms:
            groups.setdefault(int(by_term[one.signature]["folded_to"]), []).append(one)
        more = False
        asked = int(self._clock())
        for folded_to, group in groups.items():
            order = [int(by_term[one.signature]["bit"]) for one in group]
            to = top
            if folded_to < top:
                marked = list(await connection.execute_fetchall(_MOVED_PAGE, (folded_to, most)))
                ids = [str(row["asset_id"]) for row in marked]
                if len(ids) >= most:
                    to, more = int(marked[-1]["seq"]), True
                statement, params = _evaluating(_EVALUATE, group)
                for start in range(0, len(ids), _FOLD_PER_STATEMENT):
                    page = ids[start : start + _FOLD_PER_STATEMENT]
                    evaluated = await connection.execute_fetchall(
                        statement, (*params, json.dumps(page))
                    )
                    await _apply(connection, page, evaluated, order)
            await connection.execute(_FOLDED, (to, asked, json.dumps(order)))
        await connection.execute(_SET_ASIDE, (_ASIDE, _ASIDE, asked - SET_ASIDE_SECONDS))
        await connection.execute(_PRUNE, (_ASIDE, _PRUNED_PER_WRITE))
        return more


@asynccontextmanager
async def one_snapshot(database: Database) -> AsyncIterator[Connection]:
    """A read connection whose every statement sees the library as it is at the first of them."""
    async with database.read() as connection:
        await connection.execute("BEGIN")
        try:
            yield connection
        finally:
            await _out_of_the_snapshot(connection)


async def _out_of_the_snapshot(connection: Connection) -> None:
    """Roll the snapshot back before its connection goes back to the pool, through any cancel that
    lands meanwhile: a reader handed one still in a transaction would read an older library."""
    cancelled: BaseException | None = None
    while connection.in_transaction:
        try:
            await asyncio.shield(connection.rollback())
        except asyncio.CancelledError as error:
            cancelled = error
    if cancelled is not None:
        raise cancelled


async def _checked(
    connection: Connection, term: Term, now: int
) -> tuple[int, bool, int, int] | None:
    """`StoredCounts._check` inside its snapshot: the term's bit, whether its kept count equals a
    walk, and the two totals; None when it is not kept, is being built or is not due."""
    read = await _read_counts(connection, [term], now)
    rows = list(await connection.execute_fetchall(_TERMS_OF, (json.dumps([term.signature]),)))
    if read is None or not read[2] or not rows:
        return None
    kept = read[0][term.signature]
    walked = await connection.execute_fetchall(_walking(term), term.params)
    found = {str(one["kind"]): int(one["n"]) for one in walked if one["n"]}
    return int(rows[0]["bit"]), found == kept, sum(kept.values()), sum(found.values())


async def _read_counts(
    connection: Connection, terms: Sequence[Term], now: int
) -> tuple[dict[str, Totals], bool, bool] | None:
    """`StoredCounts._read` inside its snapshot: the stored counts, and each marked file's move
    evaluated as `_fold` would, without writing it; with whether files are marked since or a last
    asked time is old, either of which a fold puts right, and whether a check is due. None when a
    term is missing or being built."""
    rows = await connection.execute_fetchall(
        _TERMS_OF, (json.dumps([one.signature for one in terms]),)
    )
    by_term = {str(row["signature"]): row for row in rows}
    if len(by_term) < len(terms) or any(row["building"] for row in rows):
        return None
    due = any(now - int(row["checked_at"]) >= CHECK_EVERY_SECONDS for row in rows)
    (clock,) = await connection.execute_fetchall(_NOW, ())
    bits = {key: int(row["bit"]) for key, row in by_term.items()}
    totals: dict[int, Totals] = {bit: {} for bit in bits.values()}
    for row in await connection.execute_fetchall(_COUNTS_OF, (json.dumps(sorted(totals)),)):
        totals[int(row["bit"])][str(row["kind"])] = int(row["n"])
    groups: dict[int, list[Term]] = {}
    for one in terms:
        groups.setdefault(int(by_term[one.signature]["folded_to"]), []).append(one)
    known: dict[str, tuple[str, int] | None] = {}
    behind = any(now - int(row["asked_at"]) >= ASKED_EVERY_SECONDS for row in rows)
    for folded_to, group in groups.items():
        if folded_to >= int(clock[0]):
            continue
        behind = True
        ids = [
            str(row["asset_id"])
            for row in await connection.execute_fetchall(_MOVED_SINCE, (folded_to,))
        ]
        statement, params = _evaluating(_EVALUATE, group)
        order = [bits[one.signature] for one in group]
        for start in range(0, len(ids), _FOLD_PER_STATEMENT):
            page = ids[start : start + _FOLD_PER_STATEMENT]
            await _known(connection, [one for one in page if one not in known], known)
            evaluated = await connection.execute_fetchall(statement, (*params, json.dumps(page)))
            moved = {str(row["id"]): row for row in evaluated}
            fold = _Fold()
            for asset_id in page:
                fold.file(asset_id, known[asset_id], moved.get(asset_id), order)
            for (bit, kind), by in fold.counts.items():
                if bit in totals:
                    totals[bit][kind] = totals[bit].get(kind, 0) + by
            known.update(fold.rows)
            known.update(dict.fromkeys(fold.dropped))
    counted = {key: {kind: n for kind, n in totals[bit].items() if n} for key, bit in bits.items()}
    return counted, behind, due


async def _too_far_behind(connection: Connection, terms: Sequence[Term]) -> bool:
    """Whether more than `READ_MOST_MARKS` files are marked since the least folded of these
    terms. The clock moves once per mark, so a gap within the bound needs no count of the marks.
    No while one of them is not kept: the fold waits for them all, so that one is built first."""
    (row,) = await connection.execute_fetchall(
        _LEAST_FOLDED, (json.dumps([one.signature for one in terms]),)
    )
    if row["folded_to"] is None or int(row["kept"]) < len(terms):
        return False
    if int(row["seq"]) - int(row["folded_to"]) <= READ_MOST_MARKS:
        return False
    (marked,) = await connection.execute_fetchall(
        _MARKED_UP_TO, (int(row["folded_to"]), READ_MOST_MARKS + 1)
    )
    return int(marked["n"]) > READ_MOST_MARKS


async def _known(
    connection: Connection, ids: Sequence[str], known: dict[str, tuple[str, int] | None]
) -> None:
    """Each file's stored kind and mask into `known`; None for a file with no row."""
    if not ids:
        return
    rows = await connection.execute_fetchall(_FILES_OF, (json.dumps(list(ids)),))
    known.update(dict.fromkeys(ids))
    known.update((str(row["asset_id"]), (str(row["kind"]), int(row["mask"]))) for row in rows)


async def _take_bits(
    connection: Connection, terms: Sequence[Term], keep: set[int], now: int
) -> dict[str, int]:
    """A free bit for each new term, the least recently asked others giving theirs up."""
    taken = [int(row["bit"]) for row in await connection.execute_fetchall(_BITS_TAKEN, ())]
    free = [bit for bit in range(TERMS_KEPT) if bit not in taken]
    for bit in taken:
        if len(free) >= len(terms):
            break
        if bit not in keep:
            await _forget(connection, bit)
            free.append(bit)
    (clock,) = await connection.execute_fetchall(_NOW, ())
    bits = dict(zip((one.signature for one in terms), free, strict=False))
    await connection.executemany(
        _NEW_TERM, [(bit, key, int(clock[0]), now, now) for key, bit in bits.items()]
    )
    return bits


async def _forget(connection: Connection, bit: int) -> None:
    """A term and its counts gone, its bit cleared from every file."""
    await connection.execute(_FORGET_TERM, (bit,))
    await connection.execute(_FORGET_COUNTS, (bit,))
    await connection.execute(_CLEAR_BIT, (bit, bit))
    await connection.execute(_DROP_EMPTY, ())
