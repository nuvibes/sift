# SPDX-License-Identifier: AGPL-3.0-or-later
"""Users and sessions."""

from __future__ import annotations

import threading
from concurrent.futures import Future

from fastapi import FastAPI
from starlette.requests import HTTPConnection

from sift.kernel.access import Viewer
from sift.kernel.body_cap import SIGNED_IN
from sift.kernel.config import Settings
from sift.kernel.front_door import FRONT_DOOR, PUBLIC_ADDRESS_KEY, FrontDoor
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobQueue
from sift.kernel.tunnels import TunnelStore
from sift.kernel.wiring import part_of_app_or_none, provide
from sift.slices import auth, settings_hub, vault
from sift.wiring.built import Storage


class DecoyAhead(auth.Hasher):
    """The machine's hasher, its decoy hash begun on a thread the moment it is made.

    The decoy costs what a password check does, and the first sign-in waits for it; begun as the
    start begins, it is made while the library opens rather than after the server listens.
    """

    def __init__(self, params: auth.Argon2Params) -> None:
        super().__init__(params)
        self._decoy: Future[str] = Future()
        threading.Thread(target=self._make_decoy, name="auth.decoy_ahead", daemon=True).start()

    def _make_decoy(self) -> None:
        try:
            self._decoy.set_result(super().dummy_hash())
        except BaseException as failure:
            self._decoy.set_exception(failure)

    def dummy_hash(self) -> str:
        return self._decoy.result()


def hasher_for(hardware: HardwareReport) -> auth.Hasher:
    """A hasher tuned to this machine, its decoy already being made."""
    return DecoyAhead(auth.resolve_argon2_params(hardware.total_ram_bytes))


async def signed_in(connection: HTTPConnection) -> Viewer | None:
    """Who a request's open session belongs to, asked before its body is read."""
    found = await auth.viewer_on(connection)
    return None if found.locked else found.viewer


def build_auth(
    app: FastAPI,
    settings: Settings,
    hardware: HardwareReport,
    store: Storage,
    queue: JobQueue,
    hub: settings_hub.SettingsService,
    master_keys: auth.MasterKeyStore,
    tunnels: TunnelStore,
    *,
    hasher: auth.Hasher | None = None,
) -> None:
    """Users and sessions, with a hasher tuned to this machine."""
    if hasher is None:
        hasher = hasher_for(hardware)
    provide(app, auth.MASTER_KEYS, master_keys)
    provide(app, SIGNED_IN, signed_in)

    async def may_reopen_with_pin(user_id: str) -> bool:
        """Has this user asked for its PIN to reopen a locked session? Asked across two features."""
        return bool(await hub.get_user(user_id, vault.APP_LOCK_ENABLED_KEY))

    provide(
        app,
        auth.SERVICE,
        auth.AuthService(
            store.database,
            hasher=hasher,
            master_keys=master_keys,
            # In memory only, so a restart locks every session: what lets the PIN be short.
            vault_unlocks=auth.VaultUnlockStore(),
            queue=queue,
            # The shipped length, only a fallback for the Privacy screen's setting.
            session_ttl_seconds=auth.DEFAULT_SESSION_DAYS * 24 * 60 * 60,
            may_reopen_with_pin=may_reopen_with_pin,
            # A password login can open sealed things, so running tunnels start here.
            on_key_available=tunnels.start_enabled,
        ),
    )


async def open_front_door(app: FastAPI, hub: settings_hub.SettingsService) -> None:
    """Answer the public address an admin named, at a start and whenever it changes."""
    door = part_of_app_or_none(app, FRONT_DOOR)
    if door is None:
        door = FrontDoor()
        provide(app, FRONT_DOOR, door)
    door.host = str(await hub.get_app(PUBLIC_ADDRESS_KEY))
