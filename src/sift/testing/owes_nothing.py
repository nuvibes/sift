# SPDX-License-Identifier: AGPL-3.0-or-later
"""A start on a library the test was just given looks for nothing the library is owed.

Every start asks, a moment after it is ready, which rows an earlier version or a stop left behind:
files never read, sets under the floor, pictures nobody has made. A new library has none. Asked
beside a running test, the answer is the rows the test has put in by then, and the application
works on them while the test does. What a start looks for in the data folder is looked for still,
and every later start on the same library asks everything, as does one marked `starts_empty`.
"""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import pytest

Step = Callable[..., Awaitable[None]]

#: The catch-up's steps that ask about the library's own rows.
ABOUT_ROWS = ("_files_owed_a_read", "_recognition_owed", "_rows_owed")

_NEW: ContextVar[bool] = ContextVar("_NEW", default=False)


def _unless_new(step: Step) -> Step:
    @functools.wraps(step)
    async def asked(*args: Any) -> None:
        if not _NEW.get():
            await step(*args)

    return asked


def install(patch: pytest.MonkeyPatch, new: Callable[[Path], bool]) -> None:
    """Put this in front of the application's catch-up. `new` says whether the library in a data
    folder was given to the start that asks."""
    from sift.wiring import catch_up, lifespan

    whole = catch_up.catch_up

    @functools.wraps(whole)
    async def caught_up(*args: Any, **named: Any) -> None:
        data_dir = next(one for one in args if isinstance(one, Path))
        given = new(data_dir)
        said = _NEW.set(given)
        try:
            await whole(*args, **named | ({"older_files": False} if given else {}))
        finally:
            _NEW.reset(said)

    for name in ABOUT_ROWS:
        patch.setattr(catch_up, name, _unless_new(getattr(catch_up, name)))
    patch.setattr(lifespan, "catch_up", caught_up)
