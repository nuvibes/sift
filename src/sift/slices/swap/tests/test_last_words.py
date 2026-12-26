# SPDX-License-Identifier: AGPL-3.0-or-later
"""What two Sifts still say once a swap is over: after an End, the side that sent hears which files
the other kept, so both receipts say the same; and a side that finished holds its tunnel until the
other has heard so."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from sift.slices.swap import last_words, receipt
from sift.slices.swap import session as swap
from sift.slices.swap.models import Chosen
from sift.slices.swap.session import Taken
from sift.slices.swap.tests.test_both_ways import _both_ways, _CuttingProxy, _Rig, _Side
from sift.slices.swap.tests.test_session import _needs_psk, _until

pytestmark = pytest.mark.integration

_FILES = 12
#: Files whose `file_done` never reaches the side that sent them.
_UNSAID = {3, 7}


def _files(folder: Path, letter: str, count: int) -> dict[str, Path]:
    folder.mkdir()
    made = {}
    for number in range(count):
        path = folder / f"{letter}{number}"
        path.write_bytes(f"{letter}{number}".encode() * 40)
        made[path.name] = path
    return made


def _held_after(side: _Side, most: int, let_on: asyncio.Event) -> None:
    """The side adds `most` files, and the rest only once let on."""
    real = side.sessions.land

    async def land(session: Any, received: Any, *, ctx: Any) -> Any:
        if len(side.landed) >= most:
            await let_on.wait()
        return await real(session, received, ctx=ctx)

    side.sessions.land = cast(Any, land)


async def _receipt_of(side: _Side) -> Any:
    kept = await receipt.read(side.sessions.store.database, side.id)
    return receipt.view(await side.row(), kept, folder=None, tunnel=None)


def _count(said: Any, way: str) -> int:
    return sum(group.files for group in said.groups if group.way == way)


async def _moving(rig: _Rig) -> None:
    await rig.connected()
    await rig.both_match([Chosen(kind="person", id="guest-person")])
    await _until(lambda: all(_live(side).words.known for side in (rig.host, rig.guest)))
    await rig.host.sessions.take(rig.host.id, Taken())
    await rig.guest.sessions.take(rig.guest.id, Taken())


def _live(side: _Side) -> Any:
    return side.sessions.live(side.id)


@_needs_psk
@pytest.mark.parametrize("ender", ["host", "guest"])
async def test_after_an_end_the_receipt_counts_what_the_other_side_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ender: str
) -> None:
    real = swap.Conn.send

    async def send(self: swap.Conn, message: Any) -> None:
        if message.get("file_done") not in _UNSAID:
            await real(self, message)

    monkeypatch.setattr(swap.Conn, "send", send)
    let_on = asyncio.Event()
    async with _both_ways(
        tmp_path, _files(tmp_path / "h-files", "h", _FILES), _files(tmp_path / "g-files", "g", 2)
    ) as rig:
        _held_after(rig.guest, 1, let_on)
        await _moving(rig)
        await _until(lambda: len(_live(rig.guest).verified) == _FILES)
        await _until(lambda: len(rig.host.landed) == 2)
        # Far less is added than was received when either person presses End.
        assert len(rig.guest.landed) < _FILES
        side = rig.host if ender == "host" else rig.guest
        ending = asyncio.create_task(side.sessions.end(side.id))
        await _until(lambda: all(_live(one).ending for one in (rig.host, rig.guest)))
        let_on.set()
        await ending
        await rig.finished()

        assert len(rig.guest.landed) == _FILES
        said, theirs = await _receipt_of(rig.host), await _receipt_of(rig.guest)
        assert (said.added, said.files, _count(said, "sent")) == (_FILES, _FILES, _FILES)
        assert (theirs.files, _count(theirs, "landed")) == (_FILES, _FILES)
        assert (said.back_files, theirs.back_files) == (2, 2)
        assert said.bytes == theirs.bytes


@_needs_psk
async def test_a_done_lost_with_the_connection_is_said_again_before_the_guest_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lost: list[str] = []
    let_on = asyncio.Event()
    real = swap.Conn.send
    async with _both_ways(
        tmp_path,
        _files(tmp_path / "h-files", "h", 2),
        _files(tmp_path / "g-files", "g", 1),
        proxy_of=_CuttingProxy,
        retry_seconds=0.2,
    ) as rig:
        proxy = cast(_CuttingProxy, rig.proxy)

        async def send(self: swap.Conn, message: Any) -> None:
            if "done" in message and self is _live(rig.guest).control and not lost:
                # Written, and the tunnel gone before it was carried.
                lost.append("done")
                proxy.cut()
                return
            await real(self, message)

        monkeypatch.setattr(swap.Conn, "send", send)
        # The host has finished with the guest's files, so the guest's word is the last one owed.
        _held_after(rig.guest, 0, let_on)
        await _moving(rig)
        await _until(lambda: _live(rig.guest).other_way.done_in.done())
        let_on.set()
        await rig.finished()

        assert lost == ["done"]
        for side in (rig.host, rig.guest):
            row = await side.row()
            assert (row.state, row.end_reason, row.cut_off_at) == ("done", "done", None)


@_needs_psk
async def test_the_guest_holds_its_tunnel_until_the_host_has_heard_that_it_finished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hear = asyncio.Event()
    async with _both_ways(
        tmp_path, _files(tmp_path / "h-files", "h", 1), _files(tmp_path / "g-files", "g", 1)
    ) as rig:
        host = rig.host.sessions.live(rig.host.id)
        assert host is not None
        real = host.on_message

        async def late(frame: Any) -> None:
            if "done" in frame:
                await hear.wait()
            await real(frame)

        monkeypatch.setattr(host, "on_message", late)
        await _moving(rig)
        guest = _live(rig.guest)
        await _until(lambda: guest.words.finishing)
        await asyncio.sleep(0.5)
        assert not guest.words.over.is_set() and guest.reason is None
        hear.set()
        await rig.finished()
        assert [(await side.row()).state for side in (rig.host, rig.guest)] == ["done", "done"]


class _Words:
    """A session's part in the last words, with nobody at the other end."""

    def __init__(self, listener: Callable[[], bool]) -> None:
        self.said: list[Any] = []
        self.live: Any = SimpleNamespace(
            control=SimpleNamespace(send=self._send),
            ended=asyncio.Event(),
            context=None,
            short_id="S",
            owner=SimpleNamespace(watchdog_seconds=1.0),
            watchdog=SimpleNamespace(silent=lambda: False),
            receiving_half=lambda: None,
            sending_half=lambda: SimpleNamespace(answered=True),
        )
        self.words = last_words.LastWords(cast(Any, self.live))
        self.words.listener = cast(Any, SimpleNamespace(done=listener))

    async def _send(self, word: Any) -> None:
        self.said.append(word)


async def test_a_side_that_goes_silent_or_closes_is_not_waited_for_after_the_end() -> None:
    for closed, silent in ((True, False), (False, True)):
        one = _Words(lambda closed=closed: closed)  # type: ignore[misc]
        one.live.ended.set()
        one.live.watchdog.silent = lambda silent=silent: silent
        await asyncio.wait_for(one.words.part(), 2.0)
        assert one.said == [{"bye": 1}] and not one.words.last_in.is_set()
