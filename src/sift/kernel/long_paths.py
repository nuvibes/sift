# SPDX-License-Identifier: AGPL-3.0-or-later
r"""A path as Windows is handed it, so no call depends on the machine's long-path setting.

With that setting off, Windows takes an ordinary path of at most 259 characters (247 for a folder it
creates) and says of a longer one that it is not there. The extended-length form, `\\?\C:\...` or
`\\?\UNC\server\share\...`, has no such limit, but Windows takes it exactly as written: no `/`, no
`.` or `..`, nothing tidied. So `system_path` makes the path whole and plain first, and only in the
call into the system: what is shown, stored, logged or handed to another program stays ordinary."""

from __future__ import annotations

import os
import sys

# A flag, so mypy checks the branches of both systems on either.
_WINDOWS = sys.platform == "win32"

_EXTENDED = "\\\\?\\"
_EXTENDED_SHARE = "\\\\?\\UNC\\"
#: The starts of a path Windows already takes as written.
_AS_WRITTEN = (_EXTENDED, "\\\\.\\")

#: The first length some call refuses: creating a folder. Below it both forms name the same file
#: and no limit applies, so a path keeps the form it has.
EXTENDED_FROM = 248


def system_path(path: str | os.PathLike[str]) -> str:
    """`path` for a call into the operating system: extended where Windows would refuse its length."""
    text = os.fspath(path)
    if not _WINDOWS or _length(text) < EXTENDED_FROM or text.startswith(_AS_WRITTEN):
        return text
    return extended(text)


def system_tree(path: str | os.PathLike[str]) -> str:
    """A folder to walk: always extended on Windows, since what is under it can be past the limit
    where it is not. The walk answers in the same form, for `plain_path`."""
    text = os.fspath(path)
    return extended(text) if _WINDOWS else text


def real_path(path: str | os.PathLike[str], *, strict: bool = False) -> str:
    """The path with its links followed, in the ordinary form. Blocking."""
    return plain_path(os.path.realpath(system_path(path), strict=strict))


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


def _length(text: str) -> int:
    """A path's length as Windows counts it."""
    return len(text) if text.isascii() else len(text.encode("utf-16-le", "surrogatepass")) // 2
