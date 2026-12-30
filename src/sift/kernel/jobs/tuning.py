# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every number the queue is paced by; some must agree with each other, which a test asserts."""

from __future__ import annotations

HEARTBEAT_SECONDS = 15.0

#: Several heartbeats, so a slow disk never gets a healthy job reclaimed and run twice.
STALE_AFTER_SECONDS = 120

SWEEP_INTERVAL_SECONDS = 30

SETTLED_RETENTION_SECONDS = 7 * 24 * 60 * 60

#: This discards work, so it is far longer than a login or a fetch takes.
PARKED_RETENTION_SECONDS = 30 * 24 * 60 * 60

#: Bounded because the writer is single: a whole-table delete stalls every job's progress.
PRUNE_BATCH = 500

#: The desktop's `STOP_TIMEOUT_MS` must allow longer; a test asserts it.
SHUTDOWN_GRACE_SECONDS = 30.0

PROGRESS_INTERVAL_SECONDS = 1.0

RECONFIGURE_SECONDS = 3.0


BATCH_SETTLE_SECONDS = 60

SETTLE_LONGEST_SECONDS = 15 * 60


DEFAULT_PRIORITY = 100

#: The files a pressed pass hands out: ahead of the passes Sift starts, oldest first among them.
WAITED_ON_PRIORITY = 50

#: One file a person chose: ahead of the files any pass hands out, a pressed pass's included.
PRESSED_FILE_PRIORITY = WAITED_ON_PRIORITY - 1

#: The scan of what just changed on the disk: one row brings a whole folder in, so it never waits out
#: the per-file work of a press. What it hands out waits as Sift's own (`JobContext.hands_out_at`).
JUST_CHANGED_PRIORITY = WAITED_ON_PRIORITY - 2

#: One task a person pressed: it takes the next free worker, ahead of everything Sift started. The
#: files it hands out wait at `WAITED_ON_PRIORITY` (`JobContext.hands_out_at`).
PRESSED_PRIORITY = JUST_CHANGED_PRIORITY - 1

#: The check for what changed while Sift was off, and its scans: ahead of the passes' per-file
#: work, behind a person's.
CATCH_UP_PRIORITY = 75

BACKGROUND_PRIORITY = 200

DEFAULT_MAX_ATTEMPTS = 3


MAX_ATTEMPTS_CEILING = 10

PRIORITY_MIN = 0
PRIORITY_MAX = 1000

MAX_ERROR_CHARACTERS = 2000

#: How a stored error whose start was cut off begins.
CUT = "(truncated) ..."
