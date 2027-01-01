# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.wiring import Part


class MasterKeyStore:
    def __init__(self) -> None:
        self._keys: dict[str, bytes] = {}

    def store(self, user_id: str, master_key: bytes) -> None:
        self._keys[user_id] = master_key

    def get(self, user_id: str) -> bytes | None:
        return self._keys.get(user_id)

    def forget(self, user_id: str) -> None:
        self._keys.pop(user_id, None)

    def keep_only(self, user_id: str) -> None:
        kept = self._keys.get(user_id)
        self._keys.clear()
        if kept is not None:
            self._keys[user_id] = kept

    def has(self, user_id: str) -> bool:
        return user_id in self._keys


MASTER_KEYS: Part[MasterKeyStore] = Part("master_keys")
