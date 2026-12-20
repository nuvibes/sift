# SPDX-License-Identifier: AGPL-3.0-or-later
"""The side that sends ends the swap while the side that receives is still adding: every file
received whole is added before the end is written, and the receipt keeps none back."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

import sift.slices.swap.schema
import sift.slices.workbench.schema  # noqa: F401 (the ledger a swap's start and end go on)
from sift.slices.swap import receipt
from sift.slices.swap import session as swap
from sift.slices.swap.tests.test_session import (
    WITHIN,
    _guest_rig,
    _needs_psk,
    _send_whole,
    _until,
)


@pytest.mark.integration
@_needs_psk
async def test_their_end_adds_every_file_received_whole_before_it_is_written(
    tmp_path: Path,
) -> None:
    landing = asyncio.Event()
    let_on = asyncio.Event()
    added: list[str] = []

    async def slow(session: Any, received: Any, *, ctx: Any) -> None:
        landing.set()
        await let_on.wait()
        added.append(received.key)

    files = {"a": b"the first file", "b": b"the second file", "c": b"the third file"}
    async with _guest_rig(tmp_path, files, land=slow) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        live = rig.live
        stream, number = await rig.stream()
        await _send_whole(stream, 0, files["a"])
        await asyncio.wait_for(landing.wait(), WITHIN)
        await _send_whole(stream, 1, files["b"])
        await _send_whole(stream, 2, files["c"])
        await _until(lambda: live.verified == {0, 1, 2})
        stream.close()
        await _until(live.streams[number].done)

        # Every file sent, one being added and two waiting their turn: the sender ends it.
        await control.send({"end": "ended"})
        await _until(lambda: live.ending)
        row = await rig.sessions.row(rig.id)
        assert row is not None and row.live, "not ended while what was received is being added"
        assert added == []
        let_on.set()

        row = await rig.ended()
        assert (row.state, row.end_reason) == ("ended", swap.ENDED_BY_THEM)
        assert sorted(added) == ["a", "b", "c"] and live.done_files == {0, 1, 2}
        for key in files:
            assert not rig.staged(key).exists()
            assert await rig.sessions.store.manifest(rig.id, key) is None
        kept = await receipt.read(rig.sessions.store.database, rig.id)
        assert kept is not None and kept.body["not_kept"] == 0
