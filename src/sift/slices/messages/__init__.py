# SPDX-License-Identifier: AGPL-3.0-or-later
"""The message center: what happened that is addressed to one User, in that User's own list.

Anything may write one, through the kernel (`kernel.messages`); this feature reads a User's list
back in words and keeps the table small. A message is never the state of a task or a download:
those keep their own screens.
"""

from __future__ import annotations

from sift.slices.messages.jobs import MESSAGES_ADDED, MESSAGES_PRUNE, register_handlers
from sift.slices.messages.router import ANSWERS, router
from sift.slices.messages.sentences import ACTIONS, SENTENCES, Action

__all__ = [
    "ACTIONS",
    "ANSWERS",
    "MESSAGES_ADDED",
    "MESSAGES_PRUNE",
    "SENTENCES",
    "Action",
    "register_handlers",
    "router",
]
