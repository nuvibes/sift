# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shapes the subscription endpoints send and accept. The address goes in once and never comes
back out: a row carries its host alone."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from sift.kernel.wire import Wire


class FingerprintSubscription(Wire):
    """One subscription as its row shows it."""

    id: str
    name: str
    #: Where it comes from: the host of the address, never the address.
    host: str
    paused: bool = False
    created_at: int = 0
    #: When it was last asked, in milliseconds, or None before the first check.
    checked_at: int | None = None
    #: What the last check did, or None before the first.
    outcome: Literal["unchanged", "updated", "refused"] | None = None
    #: Why the last check took nothing in, in one sentence, or None.
    said: str | None = None
    #: How many people the file it brought holds now.
    people: int = 0
    #: How many of them the last file taken in brought new.
    fresh: int = 0
    #: What removing the file it brought takes out: faces given to People, people waiting.
    faces: int = 0
    waiting: int = 0


class FingerprintSubscriptions(Wire):
    """Every subscription, newest first."""

    items: list[FingerprintSubscription] = Field(default=[])


class FingerprintSubscribe(Wire):
    """A name and the https address of one facial fingerprints file."""

    name: str = Field(min_length=1, max_length=120)
    address: str = Field(min_length=1, max_length=2048)


class FingerprintSubscriptionWrite(Wire):
    """Pause a subscription, or resume it."""

    paused: bool


class FingerprintSubscriptionAsked(Wire):
    """The check queued, for a screen to follow; None where faces are off and nothing is asked."""

    job_id: str | None = None


class FingerprintUnsubscribed(Wire):
    """What removing a subscription took out with it, and the History line whose Undo puts the
    file back; zeros and no line where its people were kept."""

    faces: int = 0
    waiting: int = 0
    decision_id: str | None = None
