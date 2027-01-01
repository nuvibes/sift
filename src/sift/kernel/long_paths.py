# SPDX-License-Identifier: AGPL-3.0-or-later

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

_IN_TEXT = re.compile(
    r"(?P<two>(?P<one>\\{1,4}?)(?P=one))\?(?P=one)(?:(?P<share>UNC(?P=one))|(?=[A-Za-z]:))"
)

# quirk: Windows refuses to create a folder whose path is 248 characters or longer
EXTENDED_FROM = 248

_NOT_THERE = frozenset({errno.ENOENT, errno.ENOTDIR, errno.EBADF, errno.ELOOP})
_NOT_THERE_ON_WINDOWS = frozenset({21, 123, 1921})

LONGEST_PATH = 259
LONGEST_NAME = 255


def system_path(path: str | os.PathLike[str]) -> str:
    text = os.fspath(path)
    if not _WINDOWS or _length(text) < EXTENDED_FROM or text.startswith(_AS_WRITTEN):
        return text
    return extended(text)


def system_tree(path: str | os.PathLike[str]) -> str:
    text = os.fspath(path)
    return extended(text) if _WINDOWS else text


def real_path(path: str | os.PathLike[str], *, strict: bool = False) -> Path:
    if isinstance(path, Path) and type(path).resolve is not Path.resolve:
        return path.resolve(strict=strict)
    return Path(plain_path(os.path.realpath(system_path(path), strict=strict)))


def stat_whole(path: Path) -> os.stat_result:
    if type(path).stat is not Path.stat:
        return path.stat()
    return os.stat(system_path(path))


def there(path: Path) -> bool:
    return os.path.exists(system_path(path))


def mode_of(path: Path) -> int | None:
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
    mode = mode_of(path)
    return mode is not None and stat.S_ISREG(mode)


def is_folder(path: Path) -> bool:
    mode = mode_of(path)
    return mode is not None and stat.S_ISDIR(mode)


def tool_path(path: str | os.PathLike[str]) -> str:
    return system_path(path)


def open_whole(path: Path, mode: str) -> BinaryIO:
    if type(path).open is not Path.open:
        return cast("BinaryIO", path.open(mode))
    return cast("BinaryIO", open(system_path(path), mode))


def read_bytes(path: Path) -> bytes:
    with open_whole(path, "rb") as reading:
        return bytes(reading.read())


def write_bytes(path: Path, data: bytes) -> None:
    with open_whole(path, "wb") as writing:
        writing.write(data)


def listed(folder: Path) -> list[tuple[Path, os.DirEntry[str]]]:
    with os.scandir(system_path(folder)) as entries:
        return [(folder / entry.name, entry) for entry in entries]


def scratch_folder(within: Path, prefix: str) -> Path:
    return Path(plain_path(tempfile.mkdtemp(prefix=prefix, dir=system_tree(within))))


def drop_scratch(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        os.unlink(system_path(path))  # nosemgrep: sift-no-file-removal-outside-delete-trash


def extended(text: str) -> str:
    if text.startswith(_AS_WRITTEN):
        return text
    whole = os.path.abspath(text)
    if whole.startswith("\\\\"):
        return _EXTENDED_SHARE + whole[2:]
    return _EXTENDED + whole


def plain_path(text: str) -> str:
    if text.startswith(_EXTENDED_SHARE):
        return "\\\\" + text[len(_EXTENDED_SHARE) :]
    return text[len(_EXTENDED) :] if text.startswith(_EXTENDED) and text[5:6] == ":" else text


def plain_text(text: str) -> str:
    if "?" not in text or "\\" not in text:
        return text
    return _IN_TEXT.sub(lambda found: found["two"] if found["share"] else "", text)


def too_long(path: Path) -> bool:
    if not _WINDOWS:
        return False
    return name_too_long(path) or (_length(str(path)) > LONGEST_PATH and not long_paths_on())


def name_too_long(path: Path) -> bool:
    return _WINDOWS and any(_length(name) > LONGEST_NAME for name in path.parts[1:])


@cache
def long_paths_on() -> bool:
    try:
        os.lstat(os.path.join(os.path.dirname(sys.executable), "x" * LONGEST_NAME))
    except OSError as error:
        return getattr(error, "winerror", None) == 2
    return True  # pragma: no cover


def refused_for_length(failure: OSError) -> bool:
    return failure.errno == errno.ENAMETOOLONG or getattr(failure, "winerror", None) == 206


def _length(text: str) -> int:
    return len(text) if text.isascii() else len(text.encode("utf-16-le", "surrogatepass")) // 2
