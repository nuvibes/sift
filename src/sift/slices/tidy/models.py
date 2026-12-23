# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the tidy-up section of Maintenance is sent."""

from __future__ import annotations

from pydantic import Field

from sift.kernel.wire import HistoryLink, Wire


class LeftoverPlaceView(Wire):
    """How many of one kind of leftover a library folder held."""

    name: str = Field(description="The library folder's name.")
    count: int
    folder_id: str | None = Field(default=None, description="The folder to open, or null.")


class LeftoversView(Wire):
    """One kind of leftover, counted."""

    name: str = Field(description="What to name in a request to run this one.")
    title: str
    detail: str = Field(description="What these are.")
    lost: str = Field(description="What deleting them loses, in one sentence.")
    noun: str = Field(description='What one of the things counted is called ("job").')
    nouns: str = Field(description='What more than one is called ("jobs"), for the count\'s noun.')
    count: int | None = Field(
        description=(
            "How many, or null for a count that reads the disk and has never been taken. Ask for "
            "a survey to take one."
        )
    )
    frees_bytes: int | None = Field(
        default=None,
        description=(
            "Disk this would free, or null when the answer is not about disk. Rows in a table "
            "take no space worth quoting."
        ),
    )
    surveyed_at: int | None = Field(
        default=None,
        description=(
            "When a kept count was taken, as a unix time, or null for one taken just now. Only a "
            "count that reads the disk is kept."
        ),
    )
    stale: bool = Field(
        default=False,
        description=(
            "Whether the kept count is too old to delete from: the delete is refused until a "
            "survey takes it again."
        ),
    )
    places: list[LeftoverPlaceView] = Field(
        default_factory=list,
        description="The library folders these were in, most first, or empty where that is unknown.",
    )
    running: bool = Field(
        default=False,
        description="Whether a task removing these is waiting or under way.",
    )
    job: str | None = Field(
        default=None,
        description="The kind of task that removes these, to follow its progress; null for none.",
    )
    listed: bool = Field(
        default=False,
        description="Whether these can be read one by one before they go, from "
        "`/tidy/{name}/files`.",
    )


class LeftoverFiles(Wire):
    """A page of the files one tidying would delete, those this admin may be shown."""

    files: list[HistoryLink]
    next: str | None = Field(
        default=None, description="What to send as `after` for the next page, or null at the end."
    )
    unlisted: int = Field(
        default=0,
        description="How many on this page are in Hidden while Hidden is locked, so not named.",
    )
    needs_unlock: bool = Field(
        default=False,
        description="Whether no file is named until Hidden is unlocked, because Sift no longer "
        "knows which of these files were in Hidden.",
    )


class TidyView(Wire):
    """Everything that could be tidied, having looked and removed nothing."""

    leftovers: list[LeftoversView]
    surveying: bool = Field(
        description="Whether a survey of the counts that read the disk is waiting or under way."
    )


class SurveyStarted(Wire):
    """A survey has been asked for. It runs in the background like every other long pass."""

    queued: bool = Field(
        description="False when one was already waiting or under way, which is not an error."
    )


class TidyResult(Wire):
    """What one run removed, and where everything stands afterwards.

    The fresh survey comes back with the result rather than being asked for separately: removing
    rows strands the files they named, so the counts genuinely do move in ways a client could not
    predict, and a screen that showed its old numbers after a run would be wrong every time.
    """

    removed: int
    queued: bool = Field(
        default=False,
        description="Whether the removing was handed to a task, so nothing is removed yet.",
    )
    leftovers: list[LeftoversView]
    surveying: bool


class OptimizeResult(Wire):
    """What settling the database down actually did.

    Sizes rather than a "done", because this is the one control on the screen whose effect nobody
    can see: the database still works exactly as it did, and the only honest report is a number that
    moved. A run that freed nothing says so with two equal figures rather than with a tick.
    """

    was_bytes: int = Field(description="How large the database file was before.")
    now_bytes: int = Field(description="How large it is now.")
    freed_bytes: int = Field(
        description="The difference, never below zero: a database can legitimately grow slightly."
    )
