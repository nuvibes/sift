# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Windows with its long-path setting off, whatever this machine's is.

Every call here that is handed an ordinary path over the limit answers as that Windows does: the
path is not there. One handed the extended form, or a path that fits, is the real call."""

from __future__ import annotations

import builtins
import io
import ntpath
import os
from collections.abc import Callable
from typing import Any

import pytest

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
