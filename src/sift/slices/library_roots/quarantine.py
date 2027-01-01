# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from stat import S_ISREG

from sift.kernel.access import Viewer
from sift.kernel.access.gone_from_hidden import REMOVED_FROM_SIFT, SKIPPED_BEFORE
from sift.kernel.access.held_places import (
    PATH_FILE_CONCEALED,
    PATH_UNDER_HIDDEN,
    ROOT_HELD,
    gone_file_held,
    gone_held,
)
from sift.kernel.config import Settings
from sift.kernel.db import Database, Row, in_clause
from sift.kernel.ingress import NOTE_SUFFIX
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice

log = get_logger(__name__)

DEFAULT_KEEP_DAYS = 0

KEEP_DAYS_KEY = "quarantine.keep_days"

_SECONDS_A_DAY = 86_400


@dataclass(frozen=True, slots=True)
class Quarantined:
    id: str
    original_name: str
    reason: str
    detected: str | None
    origin: str
    size_bytes: int | None
    quarantined_at: int
    explained: bool = True


def _read_note(note: Path) -> dict[str, object]:
    try:
        found = json.loads(note.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _text(note: dict[str, object], key: str) -> str | None:
    value = note.get(key)
    return str(value) if isinstance(value, (str, int)) else None


def _whole(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def keep_days_from(stored: object) -> int:
    try:
        days = int(str(stored))
    except (TypeError, ValueError):
        return DEFAULT_KEEP_DAYS
    return max(0, days)


def listing(settings: Settings) -> list[Quarantined]:
    directory = settings.quarantine_dir
    found: list[Quarantined] = []
    try:
        entries = sorted(directory.iterdir())
    except OSError:
        return []

    for entry in entries:
        if entry.name.endswith(NOTE_SUFFIX):
            continue
        try:
            on_disk = entry.stat()
        except OSError:
            continue
        if not S_ISREG(on_disk.st_mode):
            continue
        note_path = entry.with_name(entry.name + NOTE_SUFFIX)
        note = _read_note(note_path) if note_path.exists() else {}
        found.append(
            Quarantined(
                id=entry.name,
                original_name=_text(note, "original_name") or entry.name,
                reason=_text(note, "reason") or "unknown",
                detected=_text(note, "detected"),
                origin=_text(note, "origin") or "unknown",
                size_bytes=_whole(note.get("size_bytes")) or on_disk.st_size,
                quarantined_at=_whole(note.get("quarantined_at")) or int(on_disk.st_mtime),
                explained=bool(note),
            )
        )
    return sorted(found, key=lambda one: one.quarantined_at, reverse=True)


def resolve(settings: Settings, name: str) -> Path | None:
    if not name or name != Path(name).name or name in (".", ".."):
        return None
    directory = settings.quarantine_dir
    try:
        candidate = (directory / name).resolve()
        if candidate.parent != directory.resolve() or not candidate.is_file():
            return None
    except (OSError, RuntimeError):
        return None
    return candidate


def remove(settings: Settings, name: str) -> bool:
    target = resolve(settings, name)
    if target is None:
        return False
    note = target.with_name(target.name + NOTE_SUFFIX)
    try:
        target.unlink()
    except OSError as exc:
        log.error("quarantine.remove_failed", error=str(exc))
        return False
    note.unlink(missing_ok=True)
    log.info("quarantine.removed")
    return True


def prune(settings: Settings, *, keep_days: int, now: float | None = None) -> int:
    if keep_days <= 0:
        return 0
    cutoff = (time.time() if now is None else now) - keep_days * _SECONDS_A_DAY
    removed = 0
    for one in listing(settings):
        if one.quarantined_at < cutoff and remove(settings, one.id):
            removed += 1
    if removed:
        log.info("quarantine.pruned", removed=removed, keep_days=keep_days)
    return removed


_REFUSED_IN_ROOTS = """
SELECT * FROM (
  SELECT r.*, ROW_NUMBER() OVER (PARTITION BY r.root_id ORDER BY r.rel_path) AS place
    FROM scan_rejections r
   WHERE r.root_id IN (?*) AND r.on_disk = 1
) WHERE place <= ?
 ORDER BY root_id, rel_path
"""

_REFUSED_COUNTS = """
SELECT root_id, COUNT(*) AS n FROM scan_rejections WHERE root_id IN (?*) AND on_disk = 1
 GROUP BY root_id
"""

_NOT_KNOWN = splice(
    "(r.reason = :removed AND r.asset_id IS NULL AND {{HELD}})",
    HELD=gone_held(splice("'{{KIND}}'", KIND=SKIPPED_BEFORE), ":removed"),
)

_TOLD = splice(
    """ AND NOT ({{ROOT_HELD}}
       OR {{NOT_KNOWN}}
       OR (r.reason = :removed AND ({{WENT_HELD}}
           OR EXISTS (SELECT 1 FROM viewer_assets v
                       WHERE v.user_id = :viewer AND v.asset_id = r.asset_id AND v.concealed = 1)))
       OR {{UNDER_HIDDEN}}
       OR {{FILE_CONCEALED}})""",
    ROOT_HELD=splice(ROOT_HELD, ROOT="r.root_id"),
    UNDER_HIDDEN=splice(PATH_UNDER_HIDDEN, ROOT="r.root_id", PATH="r.rel_path"),
    FILE_CONCEALED=splice(PATH_FILE_CONCEALED, ROOT="r.root_id", PATH="r.rel_path"),
    NOT_KNOWN=_NOT_KNOWN,
    WENT_HELD=gone_file_held("r.asset_id"),
)

_REFUSED_TOLD = splice(
    """
SELECT * FROM (
  SELECT r.*, ROW_NUMBER() OVER (PARTITION BY r.root_id ORDER BY r.rel_path) AS place
    FROM scan_rejections r
   WHERE r.root_id IN (SELECT value FROM json_each(:roots)) AND r.on_disk = 1 {{TOLD}}
) WHERE place <= :limit
 ORDER BY root_id, rel_path
""",
    TOLD=_TOLD,
)

_REFUSED_TOLD_COUNTS = splice(
    """
SELECT r.root_id AS root_id, COUNT(*) AS n, COALESCE(SUM(r.reason = :removed), 0) AS removed
  FROM scan_rejections r WHERE r.on_disk = 1 {{TOLD}} GROUP BY r.root_id
""",
    TOLD=_TOLD,
)

_REMOVED_HELD = splice(
    """
SELECT EXISTS (SELECT 1 FROM scan_rejections r
                WHERE r.root_id IN (SELECT value FROM json_each(:roots)) AND r.on_disk = 1
                  AND {{NOT_KNOWN}}) AS held
""",
    NOT_KNOWN=_NOT_KNOWN,
)

_ROOTS_PER_STATEMENT = 500


@dataclass(frozen=True, slots=True)
class Told:
    rows: dict[str, list[Row]]
    counts: dict[str, int]
    removed: dict[str, int]
    left_out: bool


async def told_in_roots(
    database: Database, root_ids: Sequence[str], viewer: Viewer, *, limit: int
) -> Told:
    said = {"viewer": viewer.id, "removed": REMOVED_FROM_SIFT}
    within = {**said, "roots": json.dumps(list(root_ids))}
    rows: dict[str, list[Row]] = {}
    for row in await database.fetch_all(_REFUSED_TOLD, {**within, "limit": limit}):
        rows.setdefault(str(row["root_id"]), []).append(row)
    counts = await database.fetch_all(_REFUSED_TOLD_COUNTS, said)
    return Told(
        rows,
        {str(row["root_id"]): int(row["n"]) for row in counts},
        {str(row["root_id"]): int(row["removed"]) for row in counts},
        bool((await database.fetch_all(_REMOVED_HELD, within))[0]["held"]),
    )


async def told_count(database: Database, viewer: Viewer) -> int:
    said = {"viewer": viewer.id, "removed": REMOVED_FROM_SIFT}
    return sum(int(row["n"]) for row in await database.fetch_all(_REFUSED_TOLD_COUNTS, said))


async def refused_in_roots(
    database: Database, root_ids: Sequence[str], *, limit: int
) -> tuple[dict[str, list[Row]], dict[str, int]]:
    rows: dict[str, list[Row]] = {}
    counts: dict[str, int] = {}
    ids = list(dict.fromkeys(root_ids))
    for start in range(0, len(ids), _ROOTS_PER_STATEMENT):
        chunk = ids[start : start + _ROOTS_PER_STATEMENT]
        sql, params = in_clause(_REFUSED_IN_ROOTS, chunk)
        for row in await database.fetch_all(sql, [*params, limit]):
            rows.setdefault(str(row["root_id"]), []).append(row)
        sql, params = in_clause(_REFUSED_COUNTS, chunk)
        for row in await database.fetch_all(sql, params):
            counts[str(row["root_id"])] = int(row["n"])
    return rows, counts


__all__ = [
    "DEFAULT_KEEP_DAYS",
    "KEEP_DAYS_KEY",
    "REMOVED_FROM_SIFT",
    "Quarantined",
    "keep_days_from",
    "listing",
    "prune",
    "refused_in_roots",
    "remove",
    "resolve",
    "told_count",
    "told_in_roots",
]
