# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an answer leaving the home network says of the computer running Sift.

A stolen session may read the library, never where it sits: no path and not the computer's name.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from contextvars import ContextVar
from pathlib import PurePath, PurePosixPath, PureWindowsPath
from typing import Final

#: A folder said by nothing, where its path is a whole drive and so has no name.
A_FOLDER: Final = "a folder"

_OUTSIDE: ContextVar[bool] = ContextVar("sift_answering_outside", default=False)


def answering(*, outside: bool) -> None:
    """Said by the front door of every request."""
    _OUTSIDE.set(outside)


def answering_outside() -> bool:
    return _OUTSIDE.get()


def path_told(path: str) -> str:
    return "" if _OUTSIDE.get() else path


def machine_told(name: str | None) -> str | None:
    return None if _OUTSIDE.get() else name


def named_by_path_told[T](readings: Mapping[str, T]) -> dict[str, T]:
    """Readings whose names are drives or shares."""
    return {} if _OUTSIDE.get() else dict(readings)


def folder_by_name(folder: str) -> str:
    """A folder's path as the folder's own name; anything else as it is."""
    windows, posix = PureWindowsPath(folder), PurePosixPath(folder)
    if not _OUTSIDE.get() or not (windows.is_absolute() or posix.is_absolute()):
        return folder
    place: PurePath = windows if windows.is_absolute() else posix
    return place.name or A_FOLDER


#: A word of a folder's name. No separator, quote or mark a sentence puts beside a path.
_WORD = r'[^\\/\s"<>|:;,*?]+'

#: How a path begins: a drive, a share, or a folder in a folder from the root; no web address.
_BEGINS = (
    r"(?:(?<![A-Za-z0-9])[A-Za-z]:(?:\\+|/(?!/))|(?<![\\\w])\\{2,}(?=[^\\\s])"
    rf"|(?<![\w/.:<\\])/(?={_WORD}/))"
)

#: A path in a sentence: to its closing quote, or word by word while a separator still follows.
_IN_TEXT = re.compile(
    rf"(?P<quote>[\"'])(?P<quoted>{_BEGINS}[^\"\r\n]*?)(?P=quote)"
    rf"|{_BEGINS}(?:{_WORD}(?: +{_WORD}){{0,8}}[\\/]+)*(?:{_WORD})?"
)


def _own_name(match: re.Match[str]) -> str:
    quote = match["quote"] or ""
    path = match["quoted"] or match[0]
    names = [part for part in re.split(r"[\\/]+", path) if part]
    # What a path starts with is a drive, or the computer a share is on.
    if not path.startswith("/"):
        names = names[1:]
    return f"{quote}{names[-1] if names else A_FOLDER}{quote}"


def text_told(text: str) -> str:
    """A sentence, or a tool's own words, with each path in it by its last name alone."""
    return _IN_TEXT.sub(_own_name, text) if _OUTSIDE.get() else text
