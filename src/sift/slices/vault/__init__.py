# SPDX-License-Identifier: AGPL-3.0-or-later
"""The vault: it conceals from the screen and does not encrypt; the access layer applies it."""

from __future__ import annotations

from sift.kernel.settings_registry import ReadBy, register_setting
from sift.slices.auth import (
    DEFAULT_SESSION_DAYS,
    SESSION_DAYS_KEY,
    VAULT_CONCEALMENT_KEY,
)
from sift.slices.vault.router import router
from sift.slices.vault.tuning import (
    APP_LOCK_AFTER_IDLE_KEY,
    APP_LOCK_ENABLED_KEY,
    LOCK_AFTER_IDLE_KEY,
    LOCK_ON_BLUR_KEY,
    LOCK_ON_CLOSE_KEY,
    LOCK_ON_LAUNCH_KEY,
    MAX_IDLE_MINUTES,
)
from sift.slices.vault.whole_selection import register_actions

# Drawn in Privacy though auth owns the key. App-wide, so a guest cannot choose their own security.
register_setting(
    key=SESSION_DAYS_KEY,
    scope="app",
    default=DEFAULT_SESSION_DAYS,
    minimum=1,
    maximum=365,
    unit="days",
    section="Privacy and Security",
    label="Stay signed in for",
    disclosure="This applies the next time you sign in.",
    help="Choose how long you stay signed in to a browser.",
)

# Show nothing is the safer default: a gap on a screen still says something is hidden.
register_setting(
    key=VAULT_CONCEALMENT_KEY,
    scope="user",
    default="fully_gone",
    choices=["fully_gone", "placeholder"],
    choice_labels=("Show nothing", "Show a locked tile"),
    choice_notes={
        "fully_gone": "Removes hidden files from every page, count and search",
        "placeholder": "Shows that a hidden file is there, but not what it is",
    },
    section="Privacy and Security",
    # It changes what a scoped read returns, so placeholders already drawn must be read again.
    changes_visibility=True,
    label="How Hidden hides files",
    disclosure=(
        "With either option, Sift doesn't send hidden files to your browser until you"
        " unlock Hidden."
    ),
    help="Choose what you see while Hidden is locked.",
)

# The triggers default to soon and often. They run in the browser, the only place that sees them.
register_setting(
    key=LOCK_AFTER_IDLE_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default=15,
    minimum=0,
    maximum=MAX_IDLE_MINUTES,
    section="Privacy and Security",
    label="Lock Hidden after",
    automatic_label="Never",
    unit="min",
    disclosure="You need your PIN to unlock Hidden again.",
    help=(
        "Lock Hidden when you haven't used Sift for this long. Leave this empty to never"
        " lock it automatically."
    ),
)
register_setting(
    key=LOCK_ON_BLUR_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default=False,
    section="Privacy and Security",
    label="Lock Hidden when you leave Sift",
    help="Lock Hidden when you switch to another tab, window or app, or your screen locks.",
)
register_setting(
    key=LOCK_ON_LAUNCH_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default=True,
    section="Privacy and Security",
    label="Lock Hidden when Sift opens",
    disclosure="Restarting Sift always locks Hidden.",
    help="Lock Hidden each time you open Sift.",
)
register_setting(
    key=LOCK_ON_CLOSE_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default=True,
    section="Privacy and Security",
    label="Lock Hidden when you quit Sift",
    help=(
        "Lock Hidden when you quit Sift, so it's locked for the next person who opens it"
        " on this device."
    ),
)

# Off by default: a PIN in place of the password is a trade nobody should get unasked.
register_setting(
    key=APP_LOCK_ENABLED_KEY,
    scope="user",
    default=False,
    section="Privacy and Security",
    label="Unlock Sift with your PIN",
    disclosure=(
        "Locking Sift doesn't sign you out. From outside your network, Sift always asks"
        " for your password."
    ),
    help="Use your PIN instead of your password to unlock Sift on your own network.",
)
register_setting(
    key=APP_LOCK_AFTER_IDLE_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default=0,
    minimum=0,
    maximum=MAX_IDLE_MINUTES,
    section="Privacy and Security",
    label="Lock Sift after",
    automatic_label="Never",
    unit="min",
    disclosure=(
        "Leave this empty to never lock Sift automatically. To only lock your hidden"
        " files, use Lock Hidden after."
    ),
    help="Lock Sift when you haven't used it for this long.",
)

__all__ = [
    # For the composition root: auth owns the lock and does not import this slice.
    "APP_LOCK_ENABLED_KEY",
    "register_actions",
    "router",
]
