# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.db import Database
from sift.kernel.secret_store import SecretStore
from sift.slices.auth import MasterKeyStore

_FIRST_ADMIN = "SELECT id FROM users WHERE role = 'admin' AND disabled = 0 ORDER BY id"


class AdminMasterKey:
    def __init__(self, database: Database, master_keys: MasterKeyStore) -> None:
        self._db = database
        self._master_keys = master_keys

    async def master_key(self) -> bytes | None:
        row = await self._db.fetch_one(_FIRST_ADMIN)
        if row is None:
            return None
        return self._master_keys.get(str(row["id"]))


__all__ = ["AdminMasterKey", "SecretStore"]
