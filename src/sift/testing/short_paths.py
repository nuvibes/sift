# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Windows with its long-path setting off, whatever this machine's is.

Every call here that is handed an ordinary path over the limit answers as that Windows does: the
path is not there. One handed the extended form, or a path that fits, is the real call."""

from __future__ import annotations

import builtins
import io
import ntpath
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from sift.kernel.long_paths import long_paths_on

#: The longest file path, and the longest folder it creates.
FILE, FOLDER = 259, 247

_RAISES = {
    **dict.fromkeys(("lstat", "open", "rmdir", "scandir", "stat", "unlink", "utime"), 1),
    **dict.fromkeys(("link", "rename", "replace"), 2),
    "listdir": 1,
}
_SAYS_NO = ("exists", "isdir", "isfile", "isjunction", "islink", "lexists")


def _over(path: object, most: int = FILE) -> bool:
    if not isinstance(path, str | os.PathLike):
        return False
    text = os.fspath(path)
    return isinstance(text, str) and len(text) > most and not text.startswith("\\\\?\\")


def _refusing[T](
    real: Callable[..., T], paths: int, most: int, asked: list[str]
) -> Callable[..., T]:
    def call(*args: Any, **kwargs: Any) -> T:
        for path in args[:paths]:
            if isinstance(path, str | os.PathLike):
                asked.append(str(os.fspath(path)))
            if _over(path, most):
                raise FileNotFoundError(2, "The system cannot find the path", str(path), 3)
        return real(*args, **kwargs)

    return call


def turn_long_paths_off(patch: pytest.MonkeyPatch) -> list[str]:
    """Refuse every ordinary path over the limit; the paths each refusing call is handed from now."""
    asked: list[str] = []
    for name, paths in _RAISES.items():
        patch.setattr(os, name, _refusing(getattr(os, name), paths, FILE, asked))
    patch.setattr(os, "mkdir", _refusing(os.mkdir, 1, FOLDER, asked))
    patch.setattr(builtins, "open", _refusing(builtins.open, 1, FILE, asked))
    patch.setattr(io, "FileIO", _refusing(io.FileIO, 1, FILE, asked))
    if hasattr(ntpath, "_getfinalpathname"):
        final = _refusing(ntpath._getfinalpathname, 1, FILE, asked)
        patch.setattr(ntpath, "_getfinalpathname", final)
    for name in _SAYS_NO:
        patch.setattr(os.path, name, _saying_no(getattr(os.path, name)))
    return asked


def _saying_no(real: Callable[..., bool]) -> Callable[..., bool]:
    return lambda path: not _over(path) and real(path)


#: Where a process keeps whether it reads long paths: a byte of its environment block, and the bit.
_FLAGS_AT, _READS_LONG_PATHS = 3, 0x80


@contextmanager
def long_paths_really_off() -> Iterator[None]:
    """This process as it would run with the setting off: Windows itself refuses. A child does not
    inherit it. The byte is not documented, so a Windows that keeps it elsewhere skips the test."""
    if os.name != "nt":
        pytest.skip("the limit is Windows' own")
    import ctypes

    ntdll = ctypes.WinDLL("ntdll")
    ntdll.RtlGetCurrentPeb.restype = ctypes.c_void_p
    ntdll.RtlAreLongPathsEnabled.restype = ctypes.c_ubyte
    flags = ctypes.c_ubyte.from_address(ntdll.RtlGetCurrentPeb() + _FLAGS_AT)
    before = flags.value
    if bool(before & _READS_LONG_PATHS) != bool(ntdll.RtlAreLongPathsEnabled()):
        pytest.skip("this Windows keeps the flag somewhere else")
    flags.value = before & ~_READS_LONG_PATHS
    long_paths_on.cache_clear()
    try:
        assert not ntdll.RtlAreLongPathsEnabled()
        yield
    finally:
        flags.value = before
        long_paths_on.cache_clear()
