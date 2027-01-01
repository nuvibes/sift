# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from collections.abc import Mapping
from contextvars import ContextVar
from pathlib import PurePath, PurePosixPath, PureWindowsPath
from typing import Final

A_FOLDER: Final = "a folder"

_OUTSIDE: ContextVar[bool] = ContextVar("sift_answering_outside", default=False)


def answering(*, outside: bool) -> None:
    _OUTSIDE.set(outside)


def answering_outside() -> bool:
    return _OUTSIDE.get()


def path_told(path: str) -> str:
    return "" if _OUTSIDE.get() else path


def machine_told(name: str | None) -> str | None:
    return None if _OUTSIDE.get() else name


def named_by_path_told[T](readings: Mapping[str, T]) -> dict[str, T]:
    return {} if _OUTSIDE.get() else dict(readings)


def folder_by_name(folder: str) -> str:
    windows, posix = PureWindowsPath(folder), PurePosixPath(folder)
    if not _OUTSIDE.get() or not (windows.is_absolute() or posix.is_absolute()):
        return folder
    place: PurePath = windows if windows.is_absolute() else posix
    return place.name or A_FOLDER


_WORD = r'[^\\/\s"<>|:;,*?]+'

_BEGINS = (
    r"(?:(?<![A-Za-z0-9])[A-Za-z]:(?:\\+|/(?!/))|(?<![\\\w])\\{2,}(?=[^\\\s])"
    rf"|(?<![\w/.:<\\])/(?={_WORD}/))"
)

_IN_TEXT = re.compile(
    rf"(?P<quote>[\"'])(?P<quoted>{_BEGINS}[^\"\r\n]*?)(?P=quote)"
    rf"|{_BEGINS}(?:{_WORD}(?: +{_WORD}){{0,8}}[\\/]+)*(?:{_WORD})?"
)


def _own_name(match: re.Match[str]) -> str:
    quote = match["quote"] or ""
    path = match["quoted"] or match[0]
    names = [part for part in re.split(r"[\\/]+", path) if part]
    if not path.startswith("/"):
        names = names[1:]
    return f"{quote}{names[-1] if names else A_FOLDER}{quote}"


def text_told(text: str) -> str:
    return _IN_TEXT.sub(_own_name, text) if _OUTSIDE.get() else text
