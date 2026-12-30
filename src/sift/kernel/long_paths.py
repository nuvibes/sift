# SPDX-License-Identifier: AGPL-3.0-or-later
r"""A path as Windows is handed it: the extended form (`\\?\`) past the limit, whole and plain first."""

from __future__ import annotations

import errno
import os
import sys
from functools import cache
from pathlib import Path

_WINDOWS = sys.platform == "win32"

_EXTENDED = "\\\\?\\"
_EXTENDED_SHARE = "\\\\?\\UNC\\"
_AS_WRITTEN = (_EXTENDED, "\\\\.\\")

#: The first length some call refuses (creating a folder).
EXTENDED_FROM = 248

#: The longest ordinary path with long paths off.
LONGEST_PATH = 259
LONGEST_NAME = 255


def system_path(path: str | os.PathLike[str]) -> str:
    """`path` for a call into the operating system: extended where Windows would refuse its length."""
    text = os.fspath(path)
    if not _WINDOWS or _length(text) < EXTENDED_FROM or text.startswith(_AS_WRITTEN):
        return text
    return extended(text)


def system_tree(path: str | os.PathLike[str]) -> str:
    """A folder to walk: always extended on Windows; the walk answers in that form."""
    text = os.fspath(path)
    return extended(text) if _WINDOWS else text


def real_path(path: str | os.PathLike[str], *, strict: bool = False) -> Path:
    """The path with its links followed, in the ordinary form. Blocking."""
    return Path(plain_path(os.path.realpath(system_path(path), strict=strict)))


def extended(text: str) -> str:
    """The extended-length form of a Windows path, whole and normal first."""
    if text.startswith(_AS_WRITTEN):
        return text
    whole = os.path.abspath(text)
    if whole.startswith("\\\\"):
        return _EXTENDED_SHARE + whole[2:]
    return _EXTENDED + whole


def plain_path(text: str) -> str:
    """The ordinary form of a path the system answered with."""
    if text.startswith(_EXTENDED_SHARE):
        return "\\\\" + text[len(_EXTENDED_SHARE) :]
    return text.removeprefix(_EXTENDED)


def too_long(path: Path) -> bool:
    """Whether a file at this path is one Windows, or a program Sift hands it to, could not open."""
    if not _WINDOWS:
        return False
    if any(_length(name) > LONGEST_NAME for name in path.parts[1:]):
        return True
    return _length(str(path)) > LONGEST_PATH and not long_paths_on()


@cache
def long_paths_on() -> bool:
    """Whether this process opens ordinary paths past the limit."""
    try:
        os.lstat(os.path.join(os.path.dirname(sys.executable), "x" * LONGEST_NAME))
    except OSError as error:
        return getattr(error, "winerror", None) == 2
    return True  # pragma: no cover - nothing has that name


def refused_for_length(failure: OSError) -> bool:
    """Whether the system refused a path for its length, where it says so."""
    return failure.errno == errno.ENAMETOOLONG or getattr(failure, "winerror", None) == 206


def _length(text: str) -> int:
    """A path's length as Windows counts it."""
    return len(text) if text.isascii() else len(text.encode("utf-16-le", "surrogatepass")) // 2
