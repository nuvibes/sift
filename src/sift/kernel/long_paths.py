# SPDX-License-Identifier: AGPL-3.0-or-later
r"""A path as Windows is handed it: the extended form (`\\?\`) past the limit, whole and plain first."""

from __future__ import annotations

import contextlib
import errno
import os
import re
import stat
import sys
import tempfile
from functools import cache
from pathlib import Path
from typing import BinaryIO, cast

_WINDOWS = sys.platform == "win32"

_EXTENDED = "\\\\?\\"
_EXTENDED_SHARE = "\\\\?\\UNC\\"
_AS_WRITTEN = (_EXTENDED, "\\\\.\\")

#: The prefix wherever it stands in text, its backslashes doubled by a `repr` or not.
_IN_TEXT = re.compile(
    r"(?P<two>(?P<one>\\{1,4}?)(?P=one))\?(?P=one)(?:(?P<share>UNC(?P=one))|(?=[A-Za-z]:))"
)

#: The first length some call refuses (creating a folder).
EXTENDED_FROM = 248

#: The answers that mean nothing is there, the ones `Path.exists` reads so.
_NOT_THERE = frozenset({errno.ENOENT, errno.ENOTDIR, errno.EBADF, errno.ELOOP})
#: No disk in the drive, a name that can't be one, a link that leads nowhere.
_NOT_THERE_ON_WINDOWS = frozenset({21, 123, 1921})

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
    if isinstance(path, Path) and type(path).resolve is not Path.resolve:
        return path.resolve(strict=strict)
    return Path(plain_path(os.path.realpath(system_path(path), strict=strict)))


def stat_whole(path: Path) -> os.stat_result:
    """What the disk says of `path`; a `HeardPath` asks for itself, so no question is left open."""
    if type(path).stat is not Path.stat:
        return path.stat()
    return os.stat(system_path(path))


def there(path: Path) -> bool:
    """Whether the disk has something at `path`; a refusal to say reads as no. Blocking."""
    return os.path.exists(system_path(path))


def mode_of(path: Path) -> int | None:
    """What the disk has at `path`, as its mode; None where nothing is there. A refusal to say is
    raised, as `Path.exists` and `Path.is_file` raise it. Blocking."""
    try:
        return stat_whole(path).st_mode
    except ValueError:
        return None
    except OSError as failure:
        code = getattr(failure, "winerror", None)
        if failure.errno in _NOT_THERE or code in _NOT_THERE_ON_WINDOWS:
            return None
        raise


def is_file(path: Path) -> bool:
    """`Path.is_file` for a path of any length. Blocking."""
    mode = mode_of(path)
    return mode is not None and stat.S_ISREG(mode)


def is_folder(path: Path) -> bool:
    """`Path.is_dir` for a path of any length. Blocking."""
    mode = mode_of(path)
    return mode is not None and stat.S_ISDIR(mode)


def tool_path(path: str | os.PathLike[str]) -> str:
    """`path` as an argument to a program Sift starts: `system_path`, by a name of its own."""
    return system_path(path)


def open_whole(path: Path, mode: str) -> BinaryIO:
    """`path` opened as bytes; a path with an `open` of its own (`HeardPath`) opens itself."""
    if type(path).open is not Path.open:
        return cast("BinaryIO", path.open(mode))
    return cast("BinaryIO", open(system_path(path), mode))


def read_bytes(path: Path) -> bytes:
    """The whole of a small file."""
    with open_whole(path, "rb") as reading:
        return bytes(reading.read())


def write_bytes(path: Path, data: bytes) -> None:
    """`data` as the whole of a file, created or replaced."""
    with open_whole(path, "wb") as writing:
        writing.write(data)


def listed(folder: Path) -> list[tuple[Path, os.DirEntry[str]]]:
    """Each entry of a folder with its ordinary path: its own `path` can be the extended one."""
    with os.scandir(system_path(folder)) as entries:
        return [(folder / entry.name, entry) for entry in entries]


def scratch_folder(within: Path, prefix: str) -> Path:
    """A new folder of Sift's own in `within`, named by its ordinary path. Blocking."""
    return Path(plain_path(tempfile.mkdtemp(prefix=prefix, dir=system_tree(within))))


def drop_scratch(path: Path) -> None:
    """A scratch file of Sift's own taken away, where it is still there. Blocking."""
    with contextlib.suppress(FileNotFoundError):
        # Sift's own scratch file, never a library file.
        os.unlink(system_path(path))  # nosemgrep: sift-no-file-removal-outside-delete-trash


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
    # A volume with no letter has no ordinary form.
    return text[len(_EXTENDED) :] if text.startswith(_EXTENDED) and text[5:6] == ":" else text


def plain_text(text: str) -> str:
    """Words that may name a path the system was handed, naming it in the ordinary form."""
    if "?" not in text or "\\" not in text:
        return text
    return _IN_TEXT.sub(lambda found: found["two"] if found["share"] else "", text)


def too_long(path: Path) -> bool:
    """Whether a file at this path is one Windows, or a program Sift hands it to, could not open."""
    if not _WINDOWS:
        return False
    return name_too_long(path) or (_length(str(path)) > LONGEST_PATH and not long_paths_on())


def name_too_long(path: Path) -> bool:
    """Whether a name on the way is one Windows takes in no form of the path."""
    return _WINDOWS and any(_length(name) > LONGEST_NAME for name in path.parts[1:])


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
