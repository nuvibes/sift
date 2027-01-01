# SPDX-License-Identifier: AGPL-3.0-or-later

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
    return DecoyAhead(auth.resolve_argon2_params(hardware.total_ram_bytes))


async def signed_in(connection: HTTPConnection) -> Viewer | None:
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
    if hasher is None:
        hasher = hasher_for(hardware)
    provide(app, auth.MASTER_KEYS, master_keys)
    provide(app, SIGNED_IN, signed_in)

    async def may_reopen_with_pin(user_id: str) -> bool:
        return bool(await hub.get_user(user_id, vault.APP_LOCK_ENABLED_KEY))

    provide(
        app,
        auth.SERVICE,
        auth.AuthService(
            store.database,
            hasher=hasher,
            master_keys=master_keys,
            vault_unlocks=auth.VaultUnlockStore(),
            queue=queue,
            session_ttl_seconds=auth.DEFAULT_SESSION_DAYS * 24 * 60 * 60,
            may_reopen_with_pin=may_reopen_with_pin,
            on_key_available=tunnels.start_enabled,
        ),
    )


async def open_front_door(app: FastAPI, hub: settings_hub.SettingsService) -> None:
    door = part_of_app_or_none(app, FRONT_DOOR)
    if door is None:
        door = FrontDoor()
        provide(app, FRONT_DOOR, door)
    door.host = str(await hub.get_app(PUBLIC_ADDRESS_KEY))
