# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import PureWindowsPath

__all__ = [
    "MAX_FILENAME_LENGTH",
    "InvalidFilename",
    "check_filename",
    "check_folder_name",
]

MAX_FILENAME_LENGTH = 200


class InvalidFilename(ValueError):
    pass


_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{digit}" for digit in "123456789"}
    | {f"LPT{digit}" for digit in "123456789"}
)


# quirk: Windows reads a name like a.mp4:b as a hidden part of a.mp4
_REFUSED_BY_WINDOWS = frozenset(':<>"|?*')


def _check_segment(name: str, *, noun: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise InvalidFilename(f"Enter a name for the {noun}.")
    if len(cleaned) > MAX_FILENAME_LENGTH:
        raise InvalidFilename(
            f"That name is too long. Use {MAX_FILENAME_LENGTH} characters or fewer."
        )
    if "/" in cleaned or "\\" in cleaned:
        raise InvalidFilename(
            f"A {noun} name can't contain a slash. To move the {noun} to another folder, use Move."
        )
    if any(ord(char) < 32 for char in cleaned):
        raise InvalidFilename(f"A {noun} name can't contain line breaks.")
    if cleaned in (".", ".."):
        raise InvalidFilename(f"Windows doesn't allow that name for a {noun}. Choose another name.")
    if PureWindowsPath(cleaned).drive:
        raise InvalidFilename(f"Windows doesn't allow that name for a {noun}. Choose another name.")
    if found := next((char for char in cleaned if char in _REFUSED_BY_WINDOWS), None):
        raise InvalidFilename(f"A {noun} name can't contain {found}")
    if cleaned.endswith((".", " ")):
        # quirk: Windows silently drops a dot or a space at the end of a name
        raise InvalidFilename(f"A {noun} name can't end with a dot or a space.")
    if cleaned.split(".")[0].upper() in _RESERVED:
        raise InvalidFilename(f"Windows reserves that name. Choose another name for the {noun}.")
    return cleaned


def check_filename(name: str) -> str:
    return _check_segment(name, noun="file")


def check_folder_name(name: str) -> str:
    return _check_segment(name, noun="folder")
