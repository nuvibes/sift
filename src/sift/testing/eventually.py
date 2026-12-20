# SPDX-License-Identifier: AGPL-3.0-or-later
"""How long a test waits for something that will happen."""

from __future__ import annotations

#: Only ends a hang: what a test waits for takes milliseconds on a quiet machine, and a machine
#: running the whole suite beside it may be many times slower.
EVENTUALLY_SECONDS = 30.0
