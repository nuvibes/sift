# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the exact duplicates panel is sent about removing extra copies by themselves."""

from __future__ import annotations

from typing import Literal

from sift.kernel.wire import Wire
from sift.slices.dedup.models import ChoiceView

ModeWord = Literal["off", "sift", "disk"]


class ReasonCount(Wire):
    """How many copies stayed for one reason."""

    reason: str
    count: int


class LastPassView(Wire):
    """What the last run that judged anything did."""

    ended_at: int
    mode: Literal["sift", "disk"]
    removed: int
    files: int
    freed_bytes: int
    left: list[ReasonCount]


class LeftCopyView(Wire):
    """One copy the last pass left, where it is and why it stayed."""

    location_id: str
    asset_id: str
    reason: str
    #: The whole path as this admin is shown it; null where it cannot be said.
    path: str | None


class ExtraCopiesView(Wire):
    """The setting as it stands, what the last pass did, and a page of what it left."""

    mode: ModeWord
    choices: list[ChoiceView]
    last: LastPassView | None
    left: list[LeftCopyView]
    left_total: int


class ExtraCopiesCount(Wire):
    """What a pass would remove now by the rule among one page of files, before any file is
    looked at; `after` asks for the next page, None once every file is counted."""

    copies: int
    files: int
    size_bytes: int
    after: str | None = None


class ExtraCopiesChoice(Wire):
    mode: ModeWord


class ExtraCopiesChosen(Wire):
    """The mode now, and the pass that started, if one did."""

    mode: ModeWord
    job_id: str | None
