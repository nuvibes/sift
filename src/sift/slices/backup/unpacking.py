# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
import shutil
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sift.kernel.long_paths import open_whole, system_path
from sift.kernel.paths import PathEscape, confine
from sift.kernel.sizes import size_said
from sift.kernel.threads import waits_on_storage
from sift.slices.backup.packing import DATABASE_MEMBER, MANIFEST_MEMBER
from sift.slices.backup.refusals import NoRoomToUnpack, NotABackup

_ZIP_MAGIC = b"PK\x03\x04"


def is_backup_archive(path: Path) -> bool:
    try:
        with open_whole(path, "rb") as handle:
            return handle.read(len(_ZIP_MAGIC)) == _ZIP_MAGIC
    except OSError:
        return False


@waits_on_storage
def _manifest_of(archive_path: Path) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(system_path(archive_path)) as archive:
            names = set(archive.namelist())
            if MANIFEST_MEMBER not in names or DATABASE_MEMBER not in names:
                raise NotABackup("That file isn't a Sift backup.")
            manifest = json.loads(archive.read(MANIFEST_MEMBER))
    except (zipfile.BadZipFile, ValueError) as broken:
        raise NotABackup("That file isn't a Sift backup.") from broken
    if not isinstance(manifest, dict) or not isinstance(manifest.get("carried"), list):
        raise NotABackup("That file isn't a Sift backup.")
    return manifest


ROOM_TO_SPARE = 512 * 1024 * 1024

_REFUSED_IN_NAMES = frozenset("\\:\x00")


def free_bytes(place: Path) -> int:
    probe = place
    while not os.path.exists(system_path(probe)) and probe.parent != probe:
        probe = probe.parent
    return shutil.disk_usage(system_path(probe)).free


def _refuse_without_room(members: Sequence[zipfile.ZipInfo], into: Path) -> None:
    need = sum(member.file_size for member in members)
    if free_bytes(into) < need + ROOM_TO_SPARE:
        raise NoRoomToUnpack(
            f"Restoring this backup needs about {size_said(need + ROOM_TO_SPARE)} of free"
            " space. Free up disk space, then try again. Nothing was changed."
        )


def _member_target(into: Path, relative: str) -> Path:
    parts = relative.split("/")
    if any(part in ("", ".", "..") or _REFUSED_IN_NAMES.intersection(part) for part in parts):
        raise NotABackup("That file isn't a Sift backup.")
    try:
        return confine(into, into.joinpath(*parts))
    except PathEscape as escape:
        raise NotABackup("That file isn't a Sift backup.") from escape


def _extract_database(archive_path: Path, into: Path) -> None:
    try:
        with zipfile.ZipFile(system_path(archive_path)) as archive:
            _refuse_without_room([archive.getinfo(DATABASE_MEMBER)], into.parent)
            with archive.open(DATABASE_MEMBER) as member, open_whole(into, "wb") as sink:
                shutil.copyfileobj(member, sink)
    except zipfile.BadZipFile as broken:
        raise NotABackup("That file isn't a Sift backup.") from broken


def _extract_folder(archive_path: Path, name: str, into: Path) -> None:
    prefix = name + "/"
    os.makedirs(system_path(into), exist_ok=True)
    try:
        with zipfile.ZipFile(system_path(archive_path)) as archive:
            members = [
                member
                for member in archive.infolist()
                if member.filename.startswith(prefix) and not member.is_dir()
            ]
            targets = [_member_target(into, one.filename[len(prefix) :]) for one in members]
            _refuse_without_room(members, into)
            for member, target in zip(members, targets, strict=True):
                os.makedirs(system_path(target.parent), exist_ok=True)
                with archive.open(member) as source, open_whole(target, "wb") as sink:
                    shutil.copyfileobj(source, sink)
    except zipfile.BadZipFile as broken:
        raise NotABackup("That file isn't a Sift backup.") from broken
