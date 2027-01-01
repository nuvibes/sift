# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path
from typing import Any

from sift.kernel.config import LIBRARIES_FOLDER, libraries_folder
from sift.kernel.jobs.quiet_hours import WHEN_PRESS, WHEN_QUIET, WHEN_WORK, time_of_day
from sift.kernel.jobs.schedules import ScheduledTask, register_schedule, when_key
from sift.kernel.settings_registry import SettingError, register_setting, retire_setting
from sift.slices.backup.jobs import BACKUP_RUN, register_handlers
from sift.slices.backup.libraries import (
    COPIED_NOTE,
    HANDOFF_FILENAME,
    LIBRARIES,
    LIBRARY_DUPLICATE,
    REGISTRY_FILENAME,
    LibrariesService,
    LibraryError,
    leave_origin_note,
    library_id,
    make_its_own_library,
    register_library_handlers,
    sign_everyone_out,
)
from sift.slices.backup.libraries_router import router as libraries_router
from sift.slices.backup.naming import filename_for, is_backup_filename
from sift.slices.backup.router import router
from sift.slices.backup.service import (
    AT_KEY,
    DAILY_KEY,
    DAY_SECONDS,
    DEFAULT_AT,
    DEFAULT_DAILY,
    DEFAULT_MONTHLY,
    DEFAULT_WEEKLY,
    EVERY_DAYS_KEY,
    FOLDER_KEY,
    INCLUDE_DETECTED_KEY,
    KEEP_DAYS_KEY,
    KEEP_KEY,
    MAX_EVERY_DAYS,
    MAX_KEEP_DAYS,
    MAX_KEEP_MONTHS,
    MAX_KEEP_WEEKS,
    MONTHLY_KEY,
    RETIRED_SCHEDULE_KEY,
    SERVICE,
    TASK_ID,
    WEEKLY_KEY,
    BackupError,
    BackupService,
    BackupTooNew,
    Busy,
    DestinationRefused,
    NotABackup,
    Workers,
)

MAX_KEEP = 60


def _folder_validator(value: Any) -> str:
    if not isinstance(value, str):
        raise SettingError("Choose a folder.")
    folder = value.strip()
    if not folder:
        return ""
    if not Path(folder).is_absolute():
        raise SettingError(
            "That isn't a full path. Enter the full path, starting with its drive or network share."
        )
    if ".." in folder.replace("\\", "/").split("/"):
        raise SettingError("A folder name can't contain ...")
    return folder


def _clock_time(value: Any) -> str:
    try:
        return time_of_day(value)
    except ValueError as exc:
        raise SettingError(str(exc)) from exc


register_setting(
    key=EVERY_DAYS_KEY,
    scope="app",
    default=1,
    minimum=1,
    maximum=MAX_EVERY_DAYS,
    unit="days",
    section="Scheduled tasks",
    label="How often",
    help="Choose how many days there are between automatic backups.",
    disclosure="Backups don't include your media files.",
)

register_setting(
    key=AT_KEY,
    scope="app",
    default=DEFAULT_AT,
    validator=_clock_time,
    section="Scheduled tasks",
    label="Time of day",
    help=(
        "Choose when automatic backups start. This uses the time zone of the computer running Sift."
    ),
)


def _schedule_read(values: tuple[Any, ...]) -> str:
    days, when = values
    if str(when) == WHEN_PRESS:
        return "off"
    return "weekly" if int(days) % 7 == 0 else "daily"


def _schedule_write(value: Any, current: tuple[Any, ...]) -> tuple[Any, ...]:
    days, when = current
    if value == "off":
        return (days, WHEN_PRESS)
    if value == "daily":
        return (1, when)
    if value == "weekly":
        return (7, when)
    raise SettingError("Choose Off, Daily or Weekly.")


retire_setting(
    RETIRED_SCHEDULE_KEY,
    into=(EVERY_DAYS_KEY, when_key(TASK_ID)),
    read=_schedule_read,
    write=_schedule_write,
    why="How often is a count of days and a time of day, and Off is the When's",
)

register_schedule(
    ScheduledTask(
        id=TASK_ID,
        title="Automatic backup",
        pressed_title="Backup",
        explain="Backs up your library so you can restore it later.",
        setting_keys=(EVERY_DAYS_KEY, AT_KEY),
        drawn_under={EVERY_DAYS_KEY: (WHEN_WORK, WHEN_QUIET), AT_KEY: (WHEN_WORK,)},
        job_type=BACKUP_RUN,
        when_default=WHEN_PRESS,
        every=lambda values: int(values.get(EVERY_DAYS_KEY) or 1) * DAY_SECONDS,
        at=lambda values: str(values.get(AT_KEY) or DEFAULT_AT),
        set_in="backup",
        records_runs=True,
    )
)

_NEVER_YOURS = (
    "Sift never deletes backups you saved yourself or backups of other libraries. It"
    " deletes older automatic backups after the next one."
)

register_setting(
    key=DAILY_KEY,
    scope="app",
    default=DEFAULT_DAILY,
    minimum=1,
    maximum=MAX_KEEP_DAYS,
    section="Backup",
    label="Daily backups kept",
    help="Choose how many daily backups to keep. Days without a backup don't count.",
    disclosure=_NEVER_YOURS,
)

register_setting(
    key=WEEKLY_KEY,
    scope="app",
    default=DEFAULT_WEEKLY,
    minimum=0,
    maximum=MAX_KEEP_WEEKS,
    section="Backup",
    label="Weekly backups kept",
    automatic_label="None",
    help="Choose how many weekly backups to keep.",
    disclosure=_NEVER_YOURS,
)

register_setting(
    key=MONTHLY_KEY,
    scope="app",
    default=DEFAULT_MONTHLY,
    minimum=0,
    maximum=MAX_KEEP_MONTHS,
    section="Backup",
    label="Monthly backups kept",
    automatic_label="None",
    help="Choose how many monthly backups to keep.",
    disclosure=_NEVER_YOURS,
)

register_setting(
    key=KEEP_KEY,
    scope="app",
    default=1,
    minimum=1,
    maximum=MAX_KEEP,
    section="Backup",
    label="Newest backups always kept",
    help="Always keep this many of your most recent automatic backups.",
    disclosure=_NEVER_YOURS,
)


def _age_read(values: tuple[Any, ...]) -> int:
    return int(values[0])


def _age_write(value: Any, current: tuple[Any, ...]) -> tuple[Any, ...]:
    try:
        days = int(value)
    except (TypeError, ValueError) as refused:
        raise SettingError("Enter a number of days.") from refused
    return (current[0],) if days <= 0 else (min(days, MAX_KEEP_DAYS),)


retire_setting(
    KEEP_DAYS_KEY,
    into=(DAILY_KEY,),
    read=_age_read,
    write=_age_write,
    why="Backups are kept by day, week and month. The days kept took the age rule's number",
)

register_setting(
    key=FOLDER_KEY,
    scope="app",
    default="",
    validator=_folder_validator,
    names_a_folder=True,
    section="Backup",
    label="Backup folder",
    help="Choose where Sift saves backups. Use a different drive from your library, so you"
    " can still restore it if that drive fails.",
    disclosure="If you don't choose a folder, Sift saves backups in the same location as its own"
    " data. You can't choose a folder inside your library.",
)

register_setting(
    key=INCLUDE_DETECTED_KEY,
    scope="app",
    default=False,
    section="Backup",
    label="Include detected face pictures",
    help="Include a picture of every face Sift found. This makes backups larger.",
    disclosure=(
        "Backups always include the faces you confirmed. You don't need the rest to"
        " restore your library, because Sift can find them again."
    ),
)

__all__ = [
    "AT_KEY",
    "BACKUP_RUN",
    "COPIED_NOTE",
    "DAILY_KEY",
    "EVERY_DAYS_KEY",
    "FOLDER_KEY",
    "HANDOFF_FILENAME",
    "INCLUDE_DETECTED_KEY",
    "KEEP_DAYS_KEY",
    "KEEP_KEY",
    "LIBRARIES",
    "LIBRARIES_FOLDER",
    "LIBRARY_DUPLICATE",
    "MAX_KEEP",
    "MONTHLY_KEY",
    "REGISTRY_FILENAME",
    "RETIRED_SCHEDULE_KEY",
    "SERVICE",
    "WEEKLY_KEY",
    "BackupError",
    "BackupService",
    "BackupTooNew",
    "Busy",
    "DestinationRefused",
    "LibrariesService",
    "LibraryError",
    "NotABackup",
    "Workers",
    "filename_for",
    "is_backup_filename",
    "leave_origin_note",
    "libraries_folder",
    "libraries_router",
    "library_id",
    "make_its_own_library",
    "register_handlers",
    "register_library_handlers",
    "router",
    "sign_everyone_out",
]
