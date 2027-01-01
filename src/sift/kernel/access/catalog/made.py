# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass

from sift.kernel.text import clean_token_text


@dataclass(frozen=True, slots=True)
class Made:
    kind: str
    via: str | None = None
    user_id: str | None = None


def by_sift(via: str) -> Made:
    return Made("sift", via)


def by_user(user_id: str | None = None) -> Made:
    return Made("user", None, user_id)


MADE_UNSAID = Made("sift", None)

MADE_BY_A_PERSON = Made("user", None, None)


_USERNAME_MARKERS = "@ \t"


def _clean_username(name: str) -> str:
    cleaned = clean_token_text(name).strip().lstrip(_USERNAME_MARKERS)
    if not cleaned:
        raise ValueError("a username cannot be empty")
    return cleaned
