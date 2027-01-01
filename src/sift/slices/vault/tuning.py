# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.slices.auth import VAULT_IDLE_KEY

LOCK_AFTER_IDLE_KEY = VAULT_IDLE_KEY
LOCK_ON_BLUR_KEY = "vault.lock_on_blur"
LOCK_ON_LAUNCH_KEY = "vault.lock_on_launch"
LOCK_ON_CLOSE_KEY = "vault.lock_on_close"

APP_LOCK_ENABLED_KEY = "vault.app_lock_enabled"
APP_LOCK_AFTER_IDLE_KEY = "vault.app_lock_after_idle_minutes"

MAX_IDLE_MINUTES = 24 * 60
