# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

OURS = re.compile(
    r"^Sift-\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?-x64-setup\.exe"
    r"(?:\.sha256(?:\.minisig)?|\.manifest\.json(?:\.minisig)?)?$"
)


ARTEFACT = re.compile(
    r"^Sift-(?P<version>\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)-x64-setup\.exe"
    r"(?:\.blockmap|(?:\.sha256|\.manifest\.json)(?:\.minisig)?)?$"
)


INTERMEDIATE = re.compile(
    r"^sift-desktop-(?P<version>\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)-x64\.nsis\.7z$"
)


KEEP_RELEASES = 3


def _desktop() -> Path | None:
    import winreg

    shell_folders = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, shell_folders) as key:
            recorded, _ = winreg.QueryValueEx(key, "Desktop")
    except OSError:
        return None
    place = Path(os.path.expandvars(str(recorded)))
    return place if place.is_dir() else None


def _older_on(where: Path, kept: set[str]) -> list[Path]:
    found = sorted(where.glob("Sift-*-x64-setup.exe*"))
    return [one for one in found if OURS.match(one.name) and one.name not in kept]


def say_what_leaves_the_desktop(version: str) -> None:
    where = _desktop()
    if where is None:
        return
    installer = f"Sift-{version}-x64-setup.exe"
    older = [one for one in _older_on(where, set()) if not one.name.startswith(installer)]
    if older:
        print(f"  When it is built, these older copies are removed from {where}:")
        for one in older:
            print(f"    {one.name}")


def put_on_the_desktop(artefacts: list[Path]) -> None:
    where = _desktop()
    if where is None:
        print("\n  No desktop to copy to; the artefacts are in the release folder only.")
        return

    for old in _older_on(where, {one.name for one in artefacts}):
        old.unlink()
        print(f"  removed  {old.name}")
    for one in artefacts:
        shutil.copy2(one, where / one.name)
        print(f"  copied   {one.name}  ->  {where}")
