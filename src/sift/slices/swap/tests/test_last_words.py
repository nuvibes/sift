# SPDX-License-Identifier: AGPL-3.0-or-later
"""What two Sifts still say once a swap is over: after an End, the side that sent hears which files
the other kept, so both receipts say the same; and a side that finished holds its tunnel until the
other has heard so."""

from __future__ import annotations

import asyncio
import ssl
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from structlog.testing import capture_logs

from sift.slices.swap import last_words, receipt
from sift.slices.swap import session as swap
from sift.slices.swap.handshake import ENDED_BY_YOU, REASON_DONE
from sift.slices.swap.live import _Outgoing
from sift.slices.swap.models import Chosen
from sift.slices.swap.session import Taken
from sift.slices.swap.tests.test_both_ways import _both_ways, _CuttingProxy, _Rig, _Side
from sift.slices.swap.tests.test_session import _guest_rig, _host_rig, _needs_psk, _until
from sift.testing.eventually import EVENTUALLY_SECONDS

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


class _LosingProxy(_CuttingProxy):
    """The guest's tunnel, which once lost refuses every dial."""

    lost = False

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self.lost:
            writer.close()
            return
        await super()._handle(reader, writer)

    def lose(self) -> None:
        self.lost = True
        self.cut()


@_needs_psk
async def test_a_finished_guest_that_never_reaches_the_host_again_ends_as_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hear = asyncio.Event()
    async with _both_ways(
        tmp_path,
        _files(tmp_path / "h-files", "h", 1),
        _files(tmp_path / "g-files", "g", 1),
        proxy_of=_LosingProxy,
        retry_seconds=0.05,
    ) as rig:
        host = _live(rig.host)
        real = host.on_message

        async def late(frame: Any) -> None:
            if "done" in frame:
                await hear.wait()
            await real(frame)

        monkeypatch.setattr(host, "on_message", late)
        await _moving(rig)
        guest = _live(rig.guest)
        await _until(lambda: guest.words.finishing)
        cast(_LosingProxy, rig.proxy).lose()
        assert rig.guest.task is not None
        # Neither a new token nor the host's `bye` is waited for.
        await asyncio.wait_for(asyncio.shield(rig.guest.task), EVENTUALLY_SECONDS)
        row = await rig.guest.row()
        assert guest.cut_offs == 1 and not guest.words.bye_in.is_set()
        assert (row.state, row.end_reason) == ("done", "done")
        assert len(rig.guest.landed) == 1
        hear.set()


def _hears_no_ping_word(live: Any, monkeypatch: pytest.MonkeyPatch, *, known: bool) -> None:
    """Whether the side has heard that the other knows the words, whatever its pings say."""
    monkeypatch.setattr(live, "_heard_ping", lambda _frame: live.watchdog.pinged())
    live.words.known = known


async def _finished_soon(rig: _Rig, within: float) -> None:
    """Both sides done, the second `within` seconds of the first, and neither ever cut off."""
    lives = [_live(side) for side in (rig.host, rig.guest)]
    tasks = {side.task for side in (rig.host, rig.guest) if side.task is not None}
    with capture_logs() as written:
        for side in (rig.host, rig.guest):
            await side.sessions.take(side.id, Taken())
        _, left = await asyncio.wait(
            tasks, timeout=EVENTUALLY_SECONDS, return_when=asyncio.FIRST_COMPLETED
        )
        assert len(left) < 2, "one side is done"
        if left:
            await asyncio.wait(left, timeout=within)
        assert all(task.done() for task in tasks), "the other is done soon after"
    assert [live.cut_offs for live in lives] == [0, 0]
    assert not [line for line in written if line["event"] == "swap.cut_off"]
    for side in (rig.host, rig.guest):
        row = await side.row()
        assert (row.state, row.end_reason, row.cut_off_at) == ("done", "done", None)


@_needs_psk
@pytest.mark.parametrize(
    ("host_knows", "guest_knows"), [(False, True), (True, False), (False, False)]
)
async def test_a_swap_over_before_both_heard_a_ping_ends_as_done_on_both_sides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host_knows: bool, guest_knows: bool
) -> None:
    said: list[Any] = []
    real = swap.Conn.send

    async def send(self: swap.Conn, message: Any) -> None:
        if "bye" in message:
            said.append(self)
        await real(self, message)

    monkeypatch.setattr(swap.Conn, "send", send)
    async with _both_ways(
        tmp_path, _files(tmp_path / "h-files", "h", 1), _files(tmp_path / "g-files", "g", 1)
    ) as rig:
        await rig.connected()
        await rig.both_match([Chosen(kind="person", id="guest-person")])
        host, guest = _live(rig.host), _live(rig.guest)
        _hears_no_ping_word(host, monkeypatch, known=host_knows)
        _hears_no_ping_word(guest, monkeypatch, known=guest_knows)
        controls = {host.control, guest.control}
        await _finished_soon(rig, 2.0)
        assert set(said) == controls, "each side said its `bye`, whatever it had heard"


@_needs_psk
@pytest.mark.parametrize("older", ["host", "guest"])
async def test_a_swap_with_an_older_sift_ends_as_done_and_waits_for_no_bye(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, older: str
) -> None:
    async with _both_ways(
        tmp_path, _files(tmp_path / "h-files", "h", 1), _files(tmp_path / "g-files", "g", 1)
    ) as rig:
        await rig.connected()
        # The older side: no `last` in its pings, no word said, and any heard is passed over.
        old, new = _live(rig.host), _live(rig.guest)
        if older == "guest":
            old, new = new, old
        pinged = old.ping_frame

        def ping_frame() -> dict[str, int]:
            return {key: value for key, value in pinged().items() if key != "last"}

        async def finish() -> None:
            await old.end(REASON_DONE)

        monkeypatch.setattr(old, "ping_frame", ping_frame)
        _hears_no_ping_word(old, monkeypatch, known=False)
        monkeypatch.setattr(old.words, "hear", lambda _frame: False)
        monkeypatch.setattr(old.words, "finish", finish)
        new.words.known = False
        await rig.both_match([Chosen(kind="person", id="guest-person")])
        await _finished_soon(rig, 2.0)
        assert not new.words.known and not new.words.bye_in.is_set()


async def test_an_end_pressed_while_bye_is_being_said_leaves_the_swap_done(tmp_path: Path) -> None:
    async with _host_rig(tmp_path, run=False) as rig:
        live = rig.live
        saying, let_on = asyncio.Event(), asyncio.Event()

        async def send(_word: Any) -> None:
            saying.set()
            await let_on.wait()

        live.control = cast(Any, SimpleNamespace(send=send, close=lambda: None))
        assert not live.words.known
        finishing = asyncio.create_task(live.words.finish())
        await asyncio.wait_for(saying.wait(), 2.0)
        ending = asyncio.create_task(live.end(ENDED_BY_YOU, tell=False))
        await _until(lambda: live.reason is not None)
        assert live.reason == REASON_DONE
        let_on.set()
        await asyncio.gather(finishing, ending)


async def test_a_last_word_that_says_nothing_readable_changes_no_figure(tmp_path: Path) -> None:
    async with _host_rig(tmp_path, {"a": b"a", "b": b"b"}, run=False) as rig:
        live = rig.live
        live.wanted = [0, 1]
        for index in (0, 1):
            live.outgoing[index] = _Outgoing(index, cast(Any, None), 1, set())
            live.put[index] = {0: 1}
        for said in (1, ["files"], None, {"files": 7}, {}):
            live.words.last_in.clear()
            assert live.words.hear({"last": said})
            assert live.words.last_in.is_set(), "it is still their last word"
        assert (live.peer_added, live.done_files, live.moved_bytes) == (None, set(), 0)
        assert set(live.outgoing) == {0, 1}


async def test_only_a_number_in_a_last_word_names_a_file(tmp_path: Path) -> None:
    async with _host_rig(tmp_path, {"a": b"a", "b": b"b"}, run=False) as rig:
        live = rig.live
        live.wanted = [0, 1]
        for index in (0, 1):
            live.outgoing[index] = _Outgoing(index, cast(Any, None), 1, set())
            live.put[index] = {0: 5}
        # True equals 1, and is not the second file; a list cannot be looked up at all.
        live.words.hear({"last": {"added": 1, "files": [True, "1", [1], 0]}})
        assert (live.peer_added, live.done_files, live.moved_bytes) == (1, {0}, 5)
        assert set(live.outgoing) == {1}, "the second file is still unsaid"


async def test_a_last_word_to_a_side_that_sent_nothing_is_heard_and_counts_nothing(
    tmp_path: Path,
) -> None:
    async with _guest_rig(tmp_path, run=False) as rig:
        words = rig.live.words
        assert rig.live.sending_half() is None
        assert words.hear({"last": {"added": 1, "files": [0]}})
        assert words.last_in.is_set() and rig.live.done_files == set()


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


@pytest.mark.parametrize("sending", [None, SimpleNamespace(answered=False)])
async def test_a_side_with_no_files_sent_says_what_it_kept_and_waits_for_no_last_word(
    monkeypatch: pytest.MonkeyPatch, sending: Any
) -> None:
    monkeypatch.setattr(last_words, "BYE_SECONDS", 0.05)
    one = _Words(lambda: False)
    receiving = SimpleNamespace(diff=object(), verified={2, 0}, done_files={0})
    one.live.receiving_half = lambda: receiving
    one.live.sending_half = lambda: sending
    one.live.ended.set()
    await asyncio.wait_for(one.words.part(), 2.0)
    assert one.said == [{"last": {"added": 1, "files": [0, 2]}}, {"bye": 1}]


class _Finishing(_Words):
    """A side with everything landed, and the reasons it ended with."""

    def __init__(self) -> None:
        super().__init__(lambda: False)
        self.reasons: list[str] = []
        self.live.end = self._end
        self.live.receiving_half = lambda: object()
        self.words.known = True

    async def _end(self, reason: str) -> None:
        await asyncio.sleep(0.05)
        self.reasons.append(reason)
        self.live.ended.set()


async def test_a_finished_side_whose_task_is_cancelled_ends_as_done_before_it_stops() -> None:
    one = _Finishing()
    finishing = asyncio.create_task(one.words.finish())
    await _until(lambda: one.said)
    finishing.cancel()
    with pytest.raises(asyncio.CancelledError):
        await finishing
    assert one.reasons == [REASON_DONE]


async def test_a_finished_side_stops_waiting_for_bye_once_the_swap_has_ended() -> None:
    one = _Finishing()
    finishing = asyncio.create_task(one.words.finish())
    await _until(lambda: one.said)
    await asyncio.sleep(0.3)
    assert not finishing.done(), "no `bye` yet, and the swap goes on"
    one.live.ended.set()
    await asyncio.wait_for(finishing, 2.0)
    assert not one.words.bye_in.is_set()


async def test_a_side_that_finishes_while_cut_off_says_nothing_and_still_waits_for_bye() -> None:
    one = _Finishing()
    one.live.control = None
    finishing = asyncio.create_task(one.words.finish())
    await asyncio.sleep(0.3)
    assert one.words.finishing, "so joining again says it"
    assert one.said == [] and one.reasons == [] and not finishing.done()
    one.words.bye_in.set()
    await asyncio.wait_for(finishing, 2.0)
    assert one.reasons == [REASON_DONE]


@pytest.mark.parametrize("error", [ConnectionResetError, ssl.SSLError, TimeoutError])
async def test_a_bye_the_connection_does_not_carry_still_ends_the_swap_as_done(
    error: type[Exception],
) -> None:
    one = _Finishing()
    one.words.known = False

    async def send(_word: Any) -> None:
        raise error

    one.live.control.send = send
    await asyncio.wait_for(one.words.finish(), 2.0)
    assert one.reasons == [REASON_DONE]
