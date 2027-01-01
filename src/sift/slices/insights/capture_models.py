# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Literal

from pydantic import Field

from sift.kernel.wire import Wire

VisitPlace = Literal[
    "person",
    "tag",
    "site",
    "collection",
    "photo_set",
    "song",
    "folder",
    "wall",
    "settings",
    "organize",
    "insights",
]


class VisitReport(Wire):
    """One page opened, as the client kept it. Every time is how long AGO, in milliseconds."""

    id: str = Field(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    place: VisitPlace
    ref: str = Field(default="", max_length=64, pattern=r"^[A-Za-z0-9_.-]*$")
    opened_ago_ms: int = Field(ge=0)
    last_ago_ms: int = Field(ge=0)
    front_ms: int = Field(ge=0)


class VisitsReport(Wire):
    """A batch of visits."""

    visits: list[VisitReport] = Field(max_length=240)


class VisitsKept(Wire):
    """How many of a batch were written: fewer where a page was not the person's to be shown, and
    none while their history is paused."""

    kept: int
