# SPDX-License-Identifier: AGPL-3.0-or-later
"""The few facts about the queue every admin's page draws, whatever it shows: small enough to travel
with the live connection's word that the queue moved, so no page asks for them as tasks run."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from sift.kernel.attention import Cause
from sift.kernel.budget import STEP_BACK_SHARE
from sift.kernel.wire import Wire


class Importing(Wire):
    """What is on its way into the library now."""

    files: int = Field(
        default=0,
        description="How many files are being imported: those the scans have still to read, and "
        "those whose pictures are not created yet, each once.",
    )
    asset_id: str | None = Field(
        default=None, description="The file, where it is one this user may be shown."
    )
    name: str | None = Field(default=None, description="That file's name.")


class QueueGlance(Wire):
    """What the shell and the line over a wall say of the queue."""

    importing: Importing = Field(
        default_factory=lambda: Importing(), description="What the line over a wall says."
    )
    arriving: int = Field(
        default=0,
        description="How many tasks that end in something new on a wall (an import, a download, "
        "reading a file, creating its pictures) are waiting for now or running.",
    )
    scanning: int = Field(default=0, description="How many scans are waiting for now or running.")
    followed: dict[str, dict[str, int]] = Field(
        default={},
        description="How many tasks of a kind the shell follows apart (a download, the benchmark) "
        "are in each state: only when a kind's moves is anything asked about it.",
    )
    running: int = Field(
        default=0,
        description="How many of the tasks Activity lists are running: the leaf and the bolt are "
        "drawn beside running work only.",
    )
    working: int = Field(
        default=0,
        description="How many tasks, over the whole queue, are waiting for now or running, "
        "downloads and the upkeep no list shows left out: what turns the rail's gear.",
    )
    password_wanted: int = Field(
        default=0,
        description="How many tasks, over the whole queue, are parked until somebody gives the "
        "password: a saved key sealed since Sift started. What the unlock bar at the top of every "
        "screen follows, so a window told Not now asks again when work stops for the key.",
    )
    checking_database: bool = Field(default=False, description="As on the jobs page.")
    stepping_back: bool = Field(default=False, description="As on the jobs page.")
    turbo_mode: bool = Field(default=False, description="As on the jobs page.")
    step_back_share: int = Field(default=STEP_BACK_SHARE, description="As on the jobs page.")
    step_back_for: Cause | None = Field(default=None, description="As on the jobs page.")
    step_back_over: list[Literal["processor", "graphics", "memory"]] = Field(
        default_factory=list, description="As on the jobs page."
    )
