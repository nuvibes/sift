# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sift.kernel.long_paths import listed, read_bytes, system_path
from sift.kernel.version import app_version
from sift.kernel.when import day_of
from sift.kernel.when import stamp as machine_stamp
from sift.kernel.whole_file import write_json_whole

_STAMP_IN_NAME = re.compile(r"-(?P<stamp>\d{8}-\d{6})(?P<offset>[+-]\d{4})?-")


def the_backup_from(when: float) -> str:
    day = day_of(when)
    return f"the backup from {day.day} {day:%B %Y}"


def moment_in_name(name: str) -> float | None:
    found = _STAMP_IN_NAME.search(name)
    if found is None:
        return None
    try:
        taken = datetime.strptime(found["stamp"] + (found["offset"] or "+0000"), "%Y%m%d-%H%M%S%z")
    except ValueError:
        return None
    return taken.timestamp()


def _by_age(entry: Path) -> tuple[float, str]:
    return (moment_in_name(entry.name) or 0.0, entry.name)


def _taken_at(entry: Path) -> float:
    found = moment_in_name(entry.name)
    return os.stat(system_path(entry)).st_mtime if found is None else found


FILENAME_PREFIX = "sift-backup-"


FILENAME_SUFFIX = ".zip"


PARTIAL_SUFFIX = ".partial"


SAVED_MARK = "-saved"


LIBRARY_MARK_LENGTH = 12


_MARK = re.compile(rf"[0-9a-f]{{{LIBRARY_MARK_LENGTH}}}")


LIBRARY_MARK_FILENAME = "backup-mark.json"


_OURS = re.compile(
    rf"^{re.escape(FILENAME_PREFIX)}(?P<library>[0-9a-f]{{{LIBRARY_MARK_LENGTH}}})"
    rf"-\d{{8}}-\d{{6}}(?:[+-]\d{{4}})?-[A-Za-z0-9._+-]+{re.escape(FILENAME_SUFFIX)}$"
)


def _version_stamp() -> str:
    return app_version() or "unknown"


def filename_for(when: float, *, library: str, saved: bool = False) -> str:
    stamp = machine_stamp(when, "%Y%m%d-%H%M%S%z")
    mark = SAVED_MARK if saved else ""
    return f"{FILENAME_PREFIX}{library}-{stamp}-{_version_stamp()}{mark}{FILENAME_SUFFIX}"


def is_backup_filename(name: str, *, library: str) -> bool:
    matched = _OURS.match(name)
    if matched is None or matched["library"] != library:
        return False
    return not name.endswith(SAVED_MARK + FILENAME_SUFFIX)


_UNMARKED = re.compile(
    rf"^{re.escape(FILENAME_PREFIX)}\d{{8}}-\d{{6}}(?:[+-]\d{{4}})?-[A-Za-z0-9._+-]+"
    rf"(?:{re.escape(FILENAME_SUFFIX)}|\.sqlite3)$"
)


MAX_UNMARKED = 200


def is_unmarked_backup(name: str) -> bool:
    return _UNMARKED.match(name) is not None


def is_saved_by_hand(name: str, *, library: str) -> bool:
    matched = _OURS.match(name)
    return (
        matched is not None
        and matched["library"] == library
        and name.endswith(SAVED_MARK + FILENAME_SUFFIX)
    )


@dataclass(frozen=True, slots=True)
class UnmarkedBackup:
    name: str
    taken_at: int
    size_bytes: int
    saved: bool = False


def _unmarked_in(folder: Path, library: str) -> list[UnmarkedBackup]:
    try:
        entries = [one for one, _entry in listed(folder)]
    except OSError:
        return []
    listed_here = []
    for entry in entries:
        saved = is_saved_by_hand(entry.name, library=library)
        if not saved and not is_unmarked_backup(entry.name):
            continue
        try:
            if not os.path.isfile(system_path(entry)):
                continue
            size = os.stat(system_path(entry)).st_size
        except OSError:  # pragma: no cover
            continue
        listed_here.append(UnmarkedBackup(entry.name, int(_taken_at(entry)), size, saved))
    listed_here.sort(key=lambda one: (one.taken_at, one.name), reverse=True)
    return listed_here[:MAX_UNMARKED]


def mark_of_library(data_dir: Path) -> str:
    record = data_dir / LIBRARY_MARK_FILENAME
    here = os.path.normcase(os.path.abspath(data_dir))
    try:
        written = json.loads(read_bytes(record))
    except (OSError, ValueError):
        written = None
    if isinstance(written, dict) and written.get("for") == here:
        kept = written.get("mark")
        if isinstance(kept, str) and _MARK.fullmatch(kept):
            return kept
    made = secrets.token_hex(LIBRARY_MARK_LENGTH // 2)
    os.makedirs(system_path(data_dir), exist_ok=True)
    write_json_whole(record, {"mark": made, "for": here})
    return made
