# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

from sift.kernel.settings_registry import register_setting

NORMAL = "normal"
DETAILED = "detailed"

DETAIL_KEY = "logs.detail"
KEEP_MB_KEY = "logs.keep_mb"
HIDE_PERSONAL_KEY = "logs.hide_personal"

BYTES_PER_MB = 1_000_000


def detailed_from(value: object) -> bool:
    return value == DETAILED


def hide_personal_from(value: object) -> bool:
    return value is True


DEFAULT_KEEP_MB = 1024
MOST_KEEP_MB = 10_000


def keep_bytes_from(value: object) -> int:
    if not isinstance(value, str | int | float):
        return DEFAULT_KEEP_MB * BYTES_PER_MB
    try:
        megabytes = int(value)
    except ValueError:
        return DEFAULT_KEEP_MB * BYTES_PER_MB
    return max(1, megabytes) * BYTES_PER_MB


def per_file_bytes(total_bytes: int, backups: int) -> int:
    return max(BYTES_PER_MB, total_bytes // max(1, backups + 1))


def largest_file_bytes(backups: int) -> int:
    return per_file_bytes(MOST_KEEP_MB * BYTES_PER_MB, backups)


def fit_within(log_file: Path, backups: int, total_bytes: int) -> int:
    try:
        room = total_bytes - log_file.stat().st_size
    except OSError:
        room = total_bytes
    freed = 0
    number = 1
    while True:
        older = log_file.with_name(f"{log_file.name}.{number}")
        try:
            size = older.stat().st_size
        except OSError:
            if number > backups:
                break
            number += 1
            continue
        if size <= room and number <= backups:
            room -= size
        else:
            room = 0
            try:
                older.unlink()  # nosemgrep: sift-no-file-removal-outside-delete-trash
                freed += size
            except OSError:
                pass
        number += 1
    return freed


register_setting(
    key=DETAIL_KEY,
    scope="app",
    default=NORMAL,
    choices=(NORMAL, DETAILED),
    choice_labels=("Normal", "Detailed"),
    choice_notes={
        NORMAL: "Records what happened",
        DETAILED: "Includes more technical details and fills the log faster",
    },
    section="Logs",
    label="Log detail",
    help=(
        "Choose how much Sift records in the log. Use Detailed when you're"
        " troubleshooting a problem."
    ),
)

register_setting(
    key=HIDE_PERSONAL_KEY,
    scope="app",
    default=False,
    section="Logs",
    label="Hide personal details in the log",
    help="Hide the names in file paths, usernames and email addresses, so you can share"
    " the log more safely.",
    disclosure=(
        "Sift always hides passwords, cookies and keys. This doesn't change lines that"
        " are already in the log."
    ),
    default_since="0.1.218",
)

register_setting(
    key=KEEP_MB_KEY,
    scope="app",
    default=DEFAULT_KEEP_MB,
    minimum=16,
    maximum=MOST_KEEP_MB,
    unit="MB",
    section="Logs",
    label="Maximum log size",
    disclosure=(
        "Sift deletes the oldest lines when the log is full. How many days the log covers"
        " depends on how busy your library is."
    ),
    help="Set the maximum disk space the log can use.",
)
