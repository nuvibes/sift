# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

DOWNLOAD = "download"

PAUSED_KEY = "download.paused"

PEOPLE_FROM_USERNAMES_KEY = "download.people_from_usernames"

PHOTO_SETS_REMOVED_KEY = "download.photo_sets"

REMEMBER_KEY = "download.remember"

_TERMINAL_LEDGER_STATES = frozenset(
    {"done", "duplicate", "failed", "skipped", "canceled", "quarantined"}
)

_PAUSABLE_LEDGER_STATES = frozenset({"queued", "running"})

_INTERRUPTED = "Sift closed before this download finished. Try again."


@dataclass(frozen=True, slots=True)
class SiteCount:
    name: str
    count: int


@dataclass(frozen=True, slots=True)
class PasteChoices:
    remember: bool | None = None


FOLLOW_THE_SETTINGS = PasteChoices()


@dataclass(frozen=True, slots=True)
class JobInput:
    url: str
    dest_folder_id: str | None
    choices: PasteChoices = FOLLOW_THE_SETTINGS


UsernameFrom = Literal["address", "resolver", "page"]
