# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a safe name for a file or folder is: one rule that keeps a path inside its folder."""

from __future__ import annotations

from pathlib import PureWindowsPath

__all__ = [
    "MAX_FILENAME_LENGTH",
    "InvalidFilename",
    "check_filename",
    "check_folder_name",
]

#: Under the 255-byte limit, with room for characters that take several bytes each.
MAX_FILENAME_LENGTH = 200


class InvalidFilename(ValueError):
    """The typed text is not a name; the message is for the person who typed it."""


#: Names Windows refuses whatever the extension; refused everywhere, as libraries move.
_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{digit}" for digit in "123456789"}
    | {f"LPT{digit}" for digit in "123456789"}
)


#: What Windows refuses in a name, or reads as something else: `a.mp4:b` is a hidden part of
#: `a.mp4`. Refused everywhere, as libraries move.
_REFUSED_BY_WINDOWS = frozenset(':<>"|?*')


def _check_segment(name: str, *, noun: str) -> str:
    """One part of a path and never a path: separators and `..` would leave the folder."""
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
        # `C:name` replaces the root on Windows; refused so a name accepted can be stored.
        raise InvalidFilename(f"Windows doesn't allow that name for a {noun}. Choose another name.")
    if found := next((char for char in cleaned if char in _REFUSED_BY_WINDOWS), None):
        raise InvalidFilename(f"A {noun} name can't contain {found}")
    if cleaned.endswith((".", " ")):
        # Windows drops both silently, so the disk and the stored row would disagree.
        raise InvalidFilename(f"A {noun} name can't end with a dot or a space.")
    if cleaned.split(".")[0].upper() in _RESERVED:
        raise InvalidFilename(f"Windows reserves that name. Choose another name for the {noun}.")
    return cleaned


def check_filename(name: str) -> str:
    """A file's name, and nothing else. Never a path."""
    return _check_segment(name, noun="file")


def check_folder_name(name: str) -> str:
    """A folder's name, and nothing else. Never a path."""
    return _check_segment(name, noun="folder")
