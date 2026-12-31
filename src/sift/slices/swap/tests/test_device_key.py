# SPDX-License-Identifier: AGPL-3.0-or-later
"""This device's own key, opened at both presses: one that will not open refuses them and says what
to press, and one lost after the press fails the swap naming the key."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sift.kernel.jobs import JobFailedPermanently
from sift.slices.swap import lock
from sift.slices.swap import session as swap
from sift.slices.swap import token as token_module
from sift.slices.swap.device import device_id_of, device_of, ensure_device, reset
from sift.slices.swap.handshake import DEVICE_KEY
from sift.slices.swap.session import SwapSessions
from sift.slices.swap.tests.test_session import (
    _ADDRESS,
    _MASTER,
    _PORT,
    VIEWER,
    _Context,
    _database,
    _Hoster,
    _sessions,
    _start_host,
)


class _OtherKey(_Context):
    """A task whose keys are locked again, or whose key is not the one the device's is under."""

    def __init__(self, session_id: str, workspace: Path, key: bytes | None) -> None:
        super().__init__(session_id, workspace)
        self._key = key

    async def master_key(self) -> bytes | None:  # type: ignore[override]
        return self._key


async def _join(sessions: SwapSessions) -> str:
    token = token_module.mint(_ADDRESS, _PORT, device_id_of(b"\x01" * 32), sessions.now())
    return await sessions.join(
        viewer_id=VIEWER,
        token_text=token.text,
        dest_folder_id="f",
        master_key=_MASTER,
        tunnel_id="tunnel-guest",
    )


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
@pytest.mark.parametrize("how", ["forgotten", "sealed by another", "another id's"])
async def test_a_device_key_that_will_not_open_refuses_both_presses_until_the_id_is_reset(
    tmp_path: Path, how: str
) -> None:
    database = await _database(tmp_path / "s.sqlite3")
    hoster = _Hoster()
    sessions = _sessions(database, tmp_path, hoster=hoster)
    store, secrets = sessions.store, sessions.secrets
    try:
        if how == "sealed by another":
            await ensure_device(store, secrets, b"\x08" * 32)
        else:
            await ensure_device(store, secrets, _MASTER)
            row = await store.device()
            assert row is not None
            if how == "forgotten":
                # What a password reset does to every saved key.
                await secrets.forget(row.key_secret_id)
            else:
                await store.replace_device(device_id_of(bytes(32)), row.key_secret_id, 1)

        for press in (_start_host, _join):
            with pytest.raises(
                swap.SwapRefused,
                match=(
                    r"Sift can't open the key for your device ID. In Settings > Swaps, open the "
                    r"three dots next to your device ID and click Reset device ID, then try "
                    r"again."
                ),
            ) as refused:
                await press(sessions)
            assert refused.value.field is None
        # Refused before anything began: no listener asked for, no session, no row.
        assert hoster.target is None and not sessions.any_live()
        assert await database.fetch_all("SELECT id FROM swap_sessions") == []

        fresh = await reset(store, secrets, _MASTER)
        started = await _start_host(sessions)
        assert started.token.host_device == fresh
        await sessions.end(started.session_id)
    finally:
        await database.close()


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
@pytest.mark.parametrize("press", [_start_host, _join])
async def test_the_first_swap_of_a_library_makes_its_device_key(tmp_path: Path, press: Any) -> None:
    """No id and no key at all is nothing to refuse."""
    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path)
    try:
        assert await sessions.store.device() is None
        begun = await press(sessions)
        assert sessions.any_live()
        made = await sessions.store.device()
        assert made is not None
        assert (await device_of(sessions.store, sessions.secrets, _MASTER)).id == made.device_id
        await sessions.end(begun if isinstance(begun, str) else begun.session_id)
    finally:
        await database.close()


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
@pytest.mark.parametrize("key", [None, b"\x08" * 32])
async def test_a_task_whose_device_key_will_not_open_fails_naming_the_key(
    tmp_path: Path, key: bytes | None
) -> None:
    database = await _database(tmp_path / "s.sqlite3")
    hoster = _Hoster()
    sessions = _sessions(database, tmp_path, hoster=hoster)
    try:
        started = await _start_host(sessions)

        with pytest.raises(
            JobFailedPermanently, match=r"Sift couldn't open the key for your device ID. Try again."
        ):
            await sessions.task(_OtherKey(started.session_id, tmp_path / "ws", key))  # type: ignore[arg-type]

        row = await sessions.row(started.session_id)
        assert row is not None and (row.state, row.end_reason) == ("failed", DEVICE_KEY)
        assert hoster.stopped == ["tunnel-host"] and not sessions.any_live()
    finally:
        await database.close()
