# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.slices.auth import schema
from sift.slices.auth.crypto import Argon2Params, Hasher, resolve_argon2_params
from sift.slices.auth.door_router import router as door_router
from sift.slices.auth.errors import LockedOut
from sift.slices.auth.keys import MASTER_KEYS, MasterKeyStore
from sift.slices.auth.router import router
from sift.slices.auth.service import SERVICE, AuthService
from sift.slices.auth.sessions import (
    SessionViewer,
    csrf_protect,
    current_viewer,
    master_key,
    optional_viewer,
    recent_password,
    require_admin,
    require_vault_pin,
    session_key,
    token_from,
    viewer_on,
)
from sift.slices.auth.tuning import (
    DEFAULT_SESSION_DAYS,
    SESSION_DAYS_KEY,
    VAULT_CONCEALMENT_KEY,
    VAULT_IDLE_KEY,
    session_seconds_from,
)
from sift.slices.auth.unlocks import VaultUnlockStore

__all__ = [
    "DEFAULT_SESSION_DAYS",
    "MASTER_KEYS",
    "SERVICE",
    "SESSION_DAYS_KEY",
    "VAULT_CONCEALMENT_KEY",
    "VAULT_IDLE_KEY",
    "Argon2Params",
    "AuthService",
    "Hasher",
    "LockedOut",
    "MasterKeyStore",
    "SessionViewer",
    "VaultUnlockStore",
    "csrf_protect",
    "current_viewer",
    "door_router",
    "master_key",
    "optional_viewer",
    "recent_password",
    "require_admin",
    "require_vault_pin",
    "resolve_argon2_params",
    "router",
    "schema",
    "session_key",
    "session_seconds_from",
    "token_from",
    "viewer_on",
]
