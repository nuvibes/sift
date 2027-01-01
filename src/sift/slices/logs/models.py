# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pydantic import Field

from sift.kernel.wire import Wire


class LogLine(Wire):
    """One record, already taken apart so a screen does not have to read JSON.

    `raw` is kept beside the parsed fields rather than instead of them, because the fields a record
    carries are whatever the line that wrote it passed (there is no fixed set) and the ones that
    matter on a bad day are usually the ones nothing thought to name.
    """

    at: str | None = None
    level: str | None = None
    event: str | None = None
    raw: str


class LogPage(Wire):
    """The end of the log, oldest first, and where it came from."""

    lines: list[LogLine] = Field(default=[])
    path: str
    size_bytes: int = 0
    present: bool = False
    searched_bytes: int = 0
    whole: bool = True
