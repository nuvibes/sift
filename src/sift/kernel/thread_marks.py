# SPDX-License-Identifier: AGPL-3.0-or-later
"""The mark of a function that waits, apart from `kernel.threads`: the tool runner uses it, and a
bare interpreter with no logging installed loads that."""

from __future__ import annotations

from collections.abc import Callable


def waits_on_storage[**P, T](work: Callable[P, T]) -> Callable[P, T]:
    """Mark a function that waits on storage someone else owns, or on another process, so it is
    never called on the loop and needs no turn (`threads.in_turn`)."""
    return work
