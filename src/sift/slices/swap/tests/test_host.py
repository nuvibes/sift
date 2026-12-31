# SPDX-License-Identifier: AGPL-3.0-or-later
"""The host of a swap against a guest written by hand to say the wrong thing, on loopback."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any, cast

import pytest
from structlog.testing import capture_logs

import sift.slices.swap.schema
import sift.slices.workbench.schema  # noqa: F401 (the ledger a swap's start and end go on)
from sift.kernel.tunnels import TunnelError
from sift.slices.swap import handshake as swap_handshake
from sift.slices.swap import host as swap_host
from sift.slices.swap import live as swap_live
from sift.slices.swap import lock, receipt, transfer
from sift.slices.swap import session as swap
from sift.slices.swap.frames import Conn
from sift.slices.swap.handshake import GuestJoining
from sift.slices.swap.session import Chunk
from sift.slices.swap.tests.test_session import (
    _ADDRESS,
    _PORT,
    VIEWER,
    WITHIN,
    _cut_row,
    _database,
    _device,
    _dropped,
    _ended_row,
    _host_rig,
    _Hosted,
    _Hoster,
    _joined_by_hand,
    _needs_psk,
    _read_until,
    _sessions,
    _until,
)
from sift.slices.swap.transfer import CHUNK_SIZE
from sift.testing.eventually import EVENTUALLY_SECONDS, until
from sift.testing.logs import uncached_log


@pytest.mark.integration
@_needs_psk
async def test_a_connection_that_cannot_lock_or_opens_with_no_hello_is_dropped_and_the_token_holds(
    tmp_path: Path,
) -> None:
    async with _host_rig(tmp_path) as rig:
        with pytest.raises(lock.LockFailed):
            await rig.dial_joining(os.urandom(32))
        chunk_first = await rig.dial_joining()
        await chunk_first.send_chunk(0, 0, b"bytes before any hello")
        await _dropped(chunk_first)
        neither = await rig.dial_joining()
        await neither.send({"hi": 1})
        await _dropped(neither)
        row = await rig.sessions.row(rig.id)
        assert row is not None and row.state == "waiting", "none of them used the token"

        await rig.join()

        row = await rig.sessions.row(rig.id)
        assert row is not None and row.state == "connected"


@pytest.mark.integration
@_needs_psk
async def test_a_hello_the_task_never_picks_up_ends_the_session_as_lost(tmp_path: Path) -> None:
    async with _host_rig(tmp_path, run=False, hello_wait=0.3) as rig:
        assert rig.hoster.target is not None
        secret = rig.started.token.secret
        conn = Conn(
            *await lock.dial("127.0.0.1", rig.hoster.target, None, lock.client_context(secret))
        )
        await conn.send(GuestJoining(_device(), secret, {}).opening())

        await _dropped(conn)

        row = await _ended_row(rig.sessions, rig.id)
        assert (row.state, row.end_reason) == ("failed", swap.LOST)
        assert rig.hoster.stopped == ["tunnel-host"]


@pytest.mark.integration
@_needs_psk
async def test_a_token_nobody_used_before_it_ran_out_ends_the_session_as_expired(
    tmp_path: Path,
) -> None:
    clock = [1_800_000_000.0]
    async with _host_rig(tmp_path, run=False, now=lambda: clock[0]) as rig:
        clock[0] = rig.started.token.expires + 1.0

        await asyncio.wait_for(rig.sessions.run(rig.context), EVENTUALLY_SECONDS)  # type: ignore[arg-type]

        row = await rig.sessions.row(rig.id)
        # Its own reason: nothing was ever connected, so no connection was lost.
        assert row is not None and (row.state, row.end_reason) == ("ended", swap.EXPIRED)
        assert rig.hoster.stopped == ["tunnel-host"]


@pytest.mark.integration
@_needs_psk
async def test_an_end_pressed_while_the_host_waits_for_its_guest_ends_the_task(
    tmp_path: Path,
) -> None:
    async with _host_rig(tmp_path) as rig:
        await _until(rig.live.attached.is_set)
        await asyncio.sleep(0.1)

        await rig.sessions.end(rig.id)

        row = await rig.ended()
        assert (row.state, row.end_reason) == ("ended", swap.ENDED_BY_YOU)


@pytest.mark.integration
@_needs_psk
async def test_an_end_pressed_at_the_offer_tells_the_guest_and_a_second_match_sends_nothing(
    tmp_path: Path,
) -> None:
    async with _host_rig(tmp_path) as rig:
        control = await rig.join()
        await rig.offer()
        await rig.sessions.answer_code(rig.id, True)
        row = await rig.sessions.row(rig.id)
        assert row is not None and row.state == "offered"

        await rig.sessions.end(rig.id)

        heard: list[dict[str, Any]] = []
        while True:
            frame = await control.read(WITHIN)
            assert isinstance(frame, dict)
            if "end" in frame:
                break
            heard.append(frame)
        assert frame == {"end": "ended"}
        assert not [one for one in heard if "offer" in one], "the second press offered nothing"
        row = await rig.ended()
        assert (row.state, row.end_reason) == ("ended", swap.ENDED_BY_YOU)


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize(
    ("word", "reason"),
    [("ended", swap.ENDED_BY_THEM), ("refused", swap.REFUSED), ("gone", swap.ENDED_BY_THEM)],
)
async def test_an_end_the_guest_sends_is_written_as_the_guest_said_it(
    tmp_path: Path, word: str, reason: str
) -> None:
    async with _host_rig(tmp_path) as rig:
        control = await rig.join()

        await control.send({"end": word})

        row = await rig.ended()
        assert (row.state, row.end_reason) == ("ended", reason)


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize("how", ["a chunk on it", "it closed"])
async def test_a_control_connection_that_lies_is_lost_and_one_gone_away_is_cut_off(
    tmp_path: Path, how: str
) -> None:
    async with _host_rig(tmp_path) as rig:
        control = await rig.join()

        if how == "a chunk on it":
            await control.send_chunk(0, 0, b"a chunk where only messages go")
            row = await rig.ended()
            assert (row.state, row.end_reason) == ("failed", swap.LOST)
            return
        assert rig.pinger is not None
        rig.pinger.cancel()
        control.close()

        # Gone away is a tunnel dropping, not a lie: cut off, and waiting to be joined again.
        cut = await _cut_row(rig.sessions, rig.id)
        assert cut.live


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize(
    "diff",
    [{"wanted": ["never-offered"], "people": {}}, {"wanted": 5}],
    ids=["a file never offered", "a diff that does not read"],
)
async def test_a_diff_that_asks_for_what_was_not_offered_ends_the_session_as_lost(
    tmp_path: Path, diff: dict[str, Any]
) -> None:
    async with _host_rig(tmp_path) as rig:
        control = await rig.join()
        await rig.offer()
        # A message the host has no use for, and a diff that is not an object, are passed over.
        await control.send({"hello again": 1})
        await control.send({"diff": "everything"})
        await asyncio.sleep(0.1)
        row = await rig.sessions.row(rig.id)
        assert row is not None and row.state == "offered"

        await control.send({"diff": diff})

        row = await rig.ended()
        assert (row.state, row.end_reason) == ("failed", swap.LOST)
        assert row.wanted_files == 0


@pytest.mark.integration
@_needs_psk
async def test_a_stream_before_the_transfer_or_for_another_session_is_turned_away(
    tmp_path: Path,
) -> None:
    async with _host_rig(tmp_path) as rig:
        await rig.join()
        early = await rig.stream()
        await _dropped(early)
        await rig.transferring("a")
        stranger = await rig.stream(session="01HNOTTHISSESSION00000001")
        await _dropped(stranger)

        stream = await rig.stream()

        header = await stream.read(WITHIN)
        assert isinstance(header, dict) and header["file"] == 0


@pytest.mark.integration
@_needs_psk
async def test_a_file_gone_from_the_host_is_said_so_and_one_the_guest_has_moves_no_bytes(
    tmp_path: Path,
) -> None:
    async with _host_rig(tmp_path, {"a": b"gone", "b": b"here"}, gone=("a",)) as rig:
        await rig.join()
        await rig.transferring("a", "b")
        stream = await rig.stream()

        assert await stream.read(WITHIN) == {"file": 0, "cannot": True}
        header = await stream.read(WITHIN)
        assert isinstance(header, dict) and header["file"] == 1
        # The guest verified this one in a session before, and the word was lost: it says so now.
        await stream.send({"file_done": 1})
        assert await stream.read(WITHIN) == {"none": True}

        row = await rig.finish()
        assert (row.state, row.sent_files, row.sent_bytes) == ("done", 1, 0)
        assert rig.stripped() == []


@pytest.mark.integration
@_needs_psk
async def test_a_file_the_guest_turns_down_is_failed_and_its_stripped_copy_removed(
    tmp_path: Path,
) -> None:
    async with _host_rig(tmp_path) as rig:
        await rig.join()
        await rig.transferring("a", "a")  # named twice, wanted once
        stream = await rig.stream()
        header = await stream.read(WITHIN)
        assert isinstance(header, dict) and header["file"] == 0
        assert rig.stripped(), "the copy the header describes is on disk"

        await stream.send({"skip": 0})

        assert await stream.read(WITHIN) == {"none": True}
        row = await rig.finish()
        assert (row.state, row.wanted_files, row.sent_files, row.sent_bytes) == ("done", 1, 0, 0)
        assert rig.stripped() == []


@pytest.mark.integration
@_needs_psk
async def test_a_resumed_file_counts_only_what_this_session_sent_and_each_window_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = os.urandom(CHUNK_SIZE + 10)
    async with _host_rig(tmp_path, {"a": data}, rate_window=0.1) as rig:
        rates: list[int] = []
        set_rate = rig.sessions.store.set_rate

        async def recording(session_id: str, rate: int) -> None:
            rates.append(rate)
            await set_rate(session_id, rate)

        monkeypatch.setattr(rig.sessions.store, "set_rate", recording)
        await rig.join()
        await rig.transferring("a")
        stream = await rig.stream()
        await stream.read(WITHIN)

        # Chunk 0 arrived in an earlier session: only chunk 1 is sent, and only it is counted.
        await stream.send({"have": [0]})
        chunk = await stream.read(WITHIN)
        assert isinstance(chunk, Chunk) and (chunk.index, len(chunk.data)) == (1, 10)
        await stream.send({"ack": 1, "file": 0})
        await _until(lambda: any(rates) and rig.context.progress)
        mid = await rig.sessions.row(rig.id)
        assert mid is not None and mid.sent_bytes == 10, "written at the window, not at the end"
        # A second word about a chunk already acknowledged changes nothing.
        await stream.send({"ack": 1, "file": 0})
        await stream.send({"file_done": 0})
        assert await stream.read(WITHIN) == {"none": True}

        row = await rig.finish()
        assert (row.state, row.sent_files, row.sent_bytes) == ("done", 1, 10)
        assert max(rates) == 800  # 10 bytes in a tenth of a second
        assert 0 < max(rig.context.progress) < 0.01


@pytest.mark.integration
@_needs_psk
async def test_a_transfer_of_nothing_measures_its_windows_and_reports_no_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _host_rig(tmp_path, rate_window=0.1) as rig:
        rates: list[int] = []
        set_rate = rig.sessions.store.set_rate

        async def recording(session_id: str, rate: int) -> None:
            rates.append(rate)
            await set_rate(session_id, rate)

        monkeypatch.setattr(rig.sessions.store, "set_rate", recording)
        await rig.join()

        await rig.transferring()
        await _until(lambda: len(rates) >= 2)

        stream = await rig.stream()
        assert await stream.read(WITHIN) == {"none": True}
        row = await rig.finish()
        assert (row.state, row.wanted_files, row.sent_bytes) == ("done", 0, 0)
        assert set(rates) == {0}
        assert rig.context.progress == [], "no fraction of nothing"


@pytest.mark.integration
@_needs_psk
async def test_a_chunk_asked_for_again_past_the_limit_fails_the_file(tmp_path: Path) -> None:
    async with _host_rig(tmp_path) as rig:
        await rig.join()
        await rig.transferring("a")
        stream = await rig.stream()
        await stream.read(WITHIN)
        await stream.send({"have": []})

        sent = 0
        for _ in range(transfer.MAX_RETRIES + 1):
            chunk = await stream.read(WITHIN)
            assert isinstance(chunk, Chunk) and chunk.index == 0
            sent += 1
            await stream.send({"again": 0, "file": 0})

        assert await stream.read(WITHIN) == {"none": True}
        assert sent == transfer.MAX_RETRIES + 1
        row = await rig.finish()
        assert (row.state, row.sent_files) == ("done", 0)


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize("when", ["in flight", "after every ack"])
async def test_a_skip_from_the_guest_fails_the_file_at_any_point(tmp_path: Path, when: str) -> None:
    async with _host_rig(tmp_path) as rig:
        await rig.join()
        await rig.transferring("a")
        stream = await rig.stream()
        await stream.read(WITHIN)
        await stream.send({"have": []})
        assert isinstance(await stream.read(WITHIN), Chunk)
        if when == "after every ack":
            await stream.send({"ack": 0, "file": 0})

        await stream.send({"skip": 0})

        assert await stream.read(WITHIN) == {"none": True}
        row = await rig.finish()
        assert (row.state, row.sent_files) == ("done", 0)
        assert rig.stripped() == []


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize(
    "answer",
    [
        "a chunk for a header",
        "a have that is not a list",
        "a have past the file's chunks",
        "a chunk for a chunk",
        "an ack for a chunk not sent",
        "a chunk after the acks",
        "another file after the acks",
    ],
)
async def test_a_stream_answer_not_about_the_file_in_hand_drops_it_and_the_file_goes_back(
    tmp_path: Path, answer: str
) -> None:
    async with _host_rig(tmp_path) as rig:
        await rig.join()
        await rig.transferring("a")
        stream = await rig.stream()
        await stream.read(WITHIN)
        if answer == "a chunk for a header":
            await stream.send_chunk(0, 0, b"a guest sends no chunks")
        elif answer == "a have that is not a list":
            await stream.send({"have": "all of it"})
        elif answer == "a have past the file's chunks":
            await stream.send({"have": [9]})
        else:
            await stream.send({"have": []})
            assert isinstance(await stream.read(WITHIN), Chunk)
            if answer == "a chunk for a chunk":
                await stream.send_chunk(0, 0, b"a guest sends no chunks")
            elif answer == "an ack for a chunk not sent":
                await stream.send({"ack": 5, "file": 0})
            else:
                await stream.send({"ack": 0, "file": 0})
                if answer == "a chunk after the acks":
                    await stream.send_chunk(0, 0, b"a guest sends no chunks")
                else:
                    await stream.send({"file_done": 7})

        await _dropped(stream)

        again = await rig.stream()
        header = await again.read(WITHIN)
        assert isinstance(header, dict) and header["file"] == 0, "the file went back to the queue"


@pytest.mark.integration
@_needs_psk
async def test_a_file_confirmed_just_after_the_guests_done_is_still_counted(
    tmp_path: Path,
) -> None:
    data = b"the last file"
    async with _host_rig(tmp_path, {"a": data}) as rig:
        control = await rig.join()
        await rig.transferring("a")
        stream = await rig.stream()
        await stream.read(WITHIN)
        await stream.send({"have": []})
        assert isinstance(await stream.read(WITHIN), Chunk)

        await control.send({"done": {"received": 1}})
        await asyncio.sleep(0.2)
        await stream.send({"ack": 0, "file": 0})
        await stream.send({"file_done": 0})

        assert await stream.read(WITHIN) == {"none": True}
        row = await rig.ended()
        assert (row.state, row.sent_files, row.sent_bytes) == ("done", 1, len(data))


@pytest.mark.integration
@_needs_psk
async def test_every_file_sent_is_not_finished_until_the_guest_says_each_is_added(
    tmp_path: Path,
) -> None:
    """The host's screen and receipt count what the guest ADDED beside what it sent, and call the
    swap finished only on the guest's `done`, after its last file is added. A guest that says no
    count (an older Sift) leaves it unknown, never claimed."""
    from sift.slices.swap.router import _session_view

    data = b"the only file"
    async with _host_rig(tmp_path, {"a": data}) as rig:
        control = await rig.join()
        await rig.transferring("a")
        stream = await rig.stream()
        await stream.read(WITHIN)
        await stream.send({"have": []})
        assert isinstance(await stream.read(WITHIN), Chunk)
        await stream.send({"ack": 0, "file": 0})
        await stream.send({"file_done": 0})
        assert await stream.read(WITHIN) == {"none": True}
        live = rig.sessions.live(rig.id)
        assert live is not None
        await _until(lambda: live.done_files == {0})

        sent = await _session_view(rig.sessions, rig.id)
        assert (sent.finished, sent.added_files) == (False, None), "sent, not yet added"
        await control.send({"busy": 1, "added": "one"})
        await control.send({"busy": 1, "added": 0})
        await _until(lambda: cast(Any, live).peer_added == 0)
        assert (await _session_view(rig.sessions, rig.id)).added_files == 0
        assert rig.sessions.live(rig.id) is not None, "the host waits for the guest's done"

        await control.send({"done": {"received": 1, "added": 1}})
        row = await rig.ended()
        assert (row.state, row.sent_files) == ("done", 1)
        kept = await receipt.read(rig.sessions.store.database, rig.id)
        assert kept is not None and kept.body["added"] == 1


@pytest.mark.integration
@_needs_psk
async def test_an_end_mid_transfer_closes_the_streams_and_removes_the_stripped_copy(
    tmp_path: Path,
) -> None:
    async with _host_rig(tmp_path) as rig:
        control = await rig.join()
        await rig.transferring("a")
        stream = await rig.stream()
        await stream.read(WITHIN)
        assert rig.stripped()

        await rig.sessions.end(rig.id)

        await _dropped(stream)
        assert (await _read_until(control, "end"))["end"] == "ended"
        row = await rig.ended()
        assert (row.state, row.end_reason) == ("ended", swap.ENDED_BY_YOU)
        assert rig.stripped() == []


@pytest.mark.integration
@_needs_psk
async def test_a_port_moved_after_the_guest_joined_is_told_to_the_guest(tmp_path: Path) -> None:
    async with _host_rig(tmp_path) as rig:
        control = await rig.join()

        await rig.hoster.on_moved(_Hosted(_ADDRESS, _PORT + 1))

        moved = await _read_until(control, "moved")
        assert moved["moved"] == {"address": _ADDRESS, "port": _PORT + 1}


@pytest.mark.integration
@_needs_psk
async def test_a_port_moved_to_an_address_no_token_can_hold_ends_the_session(
    tmp_path: Path,
) -> None:
    async with _host_rig(tmp_path) as rig:
        live = rig.live

        await rig.hoster.on_moved(_Hosted("10.0.0.7", _PORT))

        row = await rig.ended()
        assert (row.state, row.end_reason) == ("failed", swap.LOST)
        # A renewal reported after the end remakes nothing.
        await rig.hoster.on_moved(_Hosted(_ADDRESS, _PORT + 2))
        assert live.token is not None and live.token.port == _PORT


@pytest.mark.integration
@_needs_psk
async def test_a_hosting_the_tunnel_lost_cuts_the_session_off_and_hosts_again(
    tmp_path: Path,
) -> None:
    async with _host_rig(tmp_path, retry_seconds=0.1) as rig:
        await rig.join()
        listening = rig.hoster.target
        rig.hoster.target = None

        await rig.hoster.on_lost(TunnelError("the renewal was refused"))

        cut = await rig.sessions.row(rig.id)
        assert cut is not None and cut.live and cut.cut_off_at is not None
        assert rig.hoster.stopped == [], (
            "the hoster ended the hosting itself; it is not asked again"
        )
        # Hosted again on the same tunnel, onto the listener that never closed.
        await _until(lambda: rig.hoster.target is not None)
        assert rig.hoster.target == listening and rig.live.hosting
        assert rig.live.cut_at is not None, "hosting again is not the guest joining again"
        # Any port at the start; the token's own when hosting again, so the token stays good.
        assert rig.hoster.preferred == [0, _PORT]
        assert await _said(rig, 1) == [("swap_port", True)]
        assert rig.live.token is not None and rig.live.token.text == rig.started.token.text


@pytest.mark.integration
@_needs_psk
async def test_a_tunnel_that_will_not_stop_hosting_does_not_hold_the_end_up(
    tmp_path: Path,
) -> None:
    class _WillNotStop(_Hoster):
        async def stop_hosting(self, tunnel_id: str) -> None:
            raise TunnelError("the client did not answer")

    async with _host_rig(tmp_path, run=False, hoster=_WillNotStop()) as rig:
        await rig.sessions.end(rig.id)

        row = await rig.sessions.row(rig.id)
        assert row is not None and (row.state, row.end_reason) == ("ended", swap.ENDED_BY_YOU)
        assert not rig.sessions.any_live()


class _Writer:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


@pytest.mark.integration
@_needs_psk
async def test_a_connection_taken_between_the_end_and_the_listener_closing_is_closed_unread(
    tmp_path: Path,
) -> None:
    """The end is set before the listener is closed, so a connection can arrive between them."""
    async with _host_rig(tmp_path, run=False) as rig:
        live = rig.live
        await rig.sessions.end(rig.id)
        reader = asyncio.StreamReader()
        reader.feed_data(b"a hello")
        reader.feed_eof()
        writer = _Writer()

        await live.on_connection(reader, writer)  # type: ignore[arg-type]

        assert writer.closed
        assert await reader.read() == b"a hello"


@pytest.mark.integration
@_needs_psk
async def test_a_session_ends_once_for_the_first_reason_and_never_for_an_unknown_one(
    tmp_path: Path,
) -> None:
    async with _host_rig(tmp_path, run=False) as rig:
        live = rig.live
        with pytest.raises(ValueError, match="not a reason"):
            await live.end("bored")

        await live.end(swap.ENDED_BY_YOU)
        await live.end(swap.LOST)

        row = await rig.sessions.row(rig.id)
        assert row is not None and (row.state, row.end_reason) == ("ended", swap.ENDED_BY_YOU)


@pytest.mark.integration
async def test_a_row_ended_by_something_else_during_the_restart_sweep_is_not_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path)
    try:
        await sessions.store.create(
            "01HRACEDTOTHEEND000000001", role="guest", started_at=1, started_by=VIEWER
        )

        async def already_ended(session_id: str, **_kwargs: Any) -> bool:
            return False

        monkeypatch.setattr(sessions.store, "end", already_ended)

        assert await sessions.settle_after_restart() == []
    finally:
        await database.close()


@pytest.mark.integration
@_needs_psk
async def test_the_same_guest_joining_again_on_a_new_connection_closes_the_old_and_an_end_there_ends(
    tmp_path: Path,
) -> None:
    """The guest dialled again before this side noticed the first connection go: the new one is
    the session's, the old one is closed, and the guest's end said on the new one ends it."""
    async with _host_rig(tmp_path) as rig:
        first = await rig.join()
        await first.send({"matched": 1})
        await rig.sessions.answer_code(rig.id, True)

        again = await rig.dial()
        await again.send({"control": rig.session, "matched": 1})
        assert await again.read(WITHIN) == {"joined": rig.id}
        with pytest.raises((asyncio.IncompleteReadError, OSError)):
            while True:
                await first.read(WITHIN)

        await again.send({"end": "ended"})
        row = await rig.ended()
        assert row.end_reason == swap.ENDED_BY_THEM


async def _hold_unlocked(
    port: int, count: int
) -> list[tuple[asyncio.StreamReader, asyncio.StreamWriter]]:
    """Connections that never begin the lock, held open as one without the key would hold them."""
    return [await asyncio.open_connection("127.0.0.1", port) for _ in range(count)]


@pytest.mark.integration
@_needs_psk
async def test_connections_held_open_without_the_key_are_capped_and_the_guest_still_gets_in(
    tmp_path: Path,
) -> None:
    """The listener holds at most `UNLOCKED_CAP` connections that have not locked, dropping the
    one that waited longest: a flood is bounded, and the guest's hello, every stream of both
    directions dialled together and its hello again after a cut all lock with the cap full."""
    async with _host_rig(tmp_path) as rig:
        assert rig.hoster.target is not None
        port, cap = rig.hoster.target, swap_handshake.UNLOCKED_CAP
        held = await _hold_unlocked(port, cap + 8)
        await _until(lambda: len(rig.live.unlocked) == cap)

        first = await rig.join()
        # Long before the lock's own time runs out: they went to make room.
        for reader, _writer in held[:9]:
            assert await asyncio.wait_for(reader.read(), EVENTUALLY_SECONDS) == b"", (
                "the longest waiting go"
            )

        held += await _hold_unlocked(port, cap)
        both_ways = 2 * swap_handshake.STREAMS_CAP
        streams = await asyncio.gather(*(rig.dial() for _ in range(both_ways)))
        assert len(streams) == both_ways

        await first.send({"matched": 1})
        await rig.sessions.answer_code(rig.id, True)
        held += await _hold_unlocked(port, cap)
        again = await rig.dial()
        await again.send({"control": rig.session, "matched": 1})
        assert await again.read(WITHIN) == {"joined": rig.id}
        assert len(rig.live.unlocked) <= cap
        for _reader, writer in held:
            writer.close()


@pytest.mark.integration
@_needs_psk
async def test_a_stream_offering_files_back_in_a_swap_one_way_is_turned_away(
    tmp_path: Path,
) -> None:
    async with _host_rig(tmp_path) as rig:
        await rig.join()
        stream = await rig.dial()

        await stream.send({"stream": 0, "session": rig.session, "send": 1})

        await _dropped(stream)
        assert rig.live.streams_in == set() and rig.live.reason is None


async def _said(rig: Any, lines: int = 0) -> list[tuple[str, object]]:
    """What History was told of a running swap: the verb, and whether the port was the same.
    Read once `lines` of them are written: a line is written after the change it tells of."""
    rows: list[Any] = []
    for _ in range(100):
        rows = await rig.sessions.store.database.fetch_all(
            "SELECT verb, payload FROM workbench_decisions"
            " WHERE verb IN ('swap_waiting', 'swap_port') ORDER BY rowid",
            (),
        )
        if len(rows) >= lines:
            break
        await asyncio.sleep(0.05)
    return [(str(one["verb"]), json.loads(one["payload"]).get("same")) for one in rows]


class _Renewing(_Hoster):
    """Refuses to host on the calls `refusals` counts, from one, and hosts on the rest."""

    def __init__(self, refusals: set[int]) -> None:
        super().__init__()
        self.calls = 0
        self.refusals = refusals

    async def host_on(self, tunnel_id: str, **kwargs: Any) -> _Hosted:
        self.calls += 1
        if self.calls in self.refusals:
            raise TunnelError("the provider refused the port")
        return await super().host_on(tunnel_id, **kwargs)


@pytest.mark.integration
@_needs_psk
async def test_a_hosting_lost_again_while_cut_off_is_tried_again_and_hosted_once(
    tmp_path: Path,
) -> None:
    """A refusal is tried again after the wait. A second loss while cut off starts another try,
    and once either hosts, the other stops rather than host a second time."""
    hoster = _Renewing(refusals={2})
    async with _host_rig(tmp_path, retry_seconds=0.1, hoster=hoster) as rig:
        await rig.join()
        live = rig.live

        await hoster.on_lost(TunnelError("the renewal was refused"))
        await hoster.on_lost(TunnelError("and again"))

        await _until(lambda: live.hosting)
        await asyncio.sleep(0.4)
        assert hoster.calls == 3, "the start, the refusal, and the one that hosted"
        assert live.cut_at is not None


@pytest.mark.integration
@_needs_psk
async def test_a_hosting_lost_before_the_task_has_the_key_waits_for_the_key_to_host_again(
    tmp_path: Path,
) -> None:
    """The saved keys are what a hosting is asked for with; until the task has them, nothing is."""
    async with _host_rig(tmp_path, run=False, retry_seconds=0.05) as rig:
        live = rig.live
        rig.hoster.target = None

        await live.hosting_lost(TunnelError("the renewal was refused"))
        await asyncio.sleep(0.3)

        assert rig.hoster.target is None and not live.hosting
        live.context = rig.context  # type: ignore[assignment]
        await _until(lambda: live.hosting)
        assert rig.hoster.target == live.port


async def test_a_full_disk_on_a_stream_carrying_the_guests_files_ends_the_swap() -> None:
    from types import SimpleNamespace

    from sift.slices.swap.host import HostSession
    from sift.slices.swap.transfer import DiskFull

    ended: list[str] = []

    async def receive(_conn: object) -> None:
        raise DiskFull

    async def end(reason: str, *, tell: bool = True) -> None:
        ended.append(reason)

    host = HostSession.__new__(HostSession)
    host.other_way = None
    host.receiving_half = lambda: SimpleNamespace(diff=object(), receive=receive)  # type: ignore[method-assign,assignment,return-value]
    host.control = cast(Any, object())
    host.id = "session-1"
    host.short_id = "ession-1"
    host.ended = asyncio.Event()
    host.streams_in = set()
    host.watchdog = cast(Any, SimpleNamespace(heard=lambda: None))
    host.end = end  # type: ignore[method-assign]
    task = cast("asyncio.Task[Any]", asyncio.current_task())

    await host._stream_in(cast(Any, object()), {"session": "session-1"}, task)

    assert ended == [swap.DISK_FULL]


@pytest.mark.integration
@_needs_psk
async def test_the_token_opens_the_joining_once_and_never_a_stream_or_a_join_again(
    tmp_path: Path,
) -> None:
    """Once the two have joined, the token's secret locks nothing, under either name; and the
    session's own key joins again only once both people have said the code matches."""
    async with _host_rig(tmp_path, {"a": b"a file"}) as rig:
        control = await rig.join()
        secret = rig.started.token.secret
        with pytest.raises(lock.LockFailed):
            await rig.dial_joining()
        with pytest.raises(lock.LockFailed):
            await rig.dial(secret)

        # Joining again before both have compared the code is refused.
        early = await rig.dial()
        await early.send({"control": rig.session})
        assert await early.read(WITHIN) == {"refused": "unmatched"}, "neither has said it"
        await rig.sessions.answer_code(rig.id, True)
        early = await rig.dial()
        await early.send({"control": rig.session})
        assert await early.read(WITHIN) == {"refused": "unmatched"}, "the guest has not said it"

        # A stream before the offer is answered opens nothing either.
        stream = await rig.dial()
        await stream.send({"stream": 0, "session": rig.session})
        await _dropped(stream)

        await control.send({"matched": 1})
        await _until(lambda: rig.live.peer_matched.done())
        again = await rig.dial()
        await again.send({"control": rig.session})
        assert await again.read(WITHIN) == {"joined": rig.id}


@pytest.mark.integration
@_needs_psk
async def test_the_offer_waits_for_both_people_to_say_the_code_matches(tmp_path: Path) -> None:
    """Nothing about the library is named until both have compared the code: the host's They
    match alone sends nothing, and the guest's word releases it."""
    async with _host_rig(tmp_path, {"a": b"a file"}) as rig:
        control = await rig.join()
        await rig.sessions.answer_code(rig.id, True)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(_read_until(control, "offer"), 0.5)
        assert rig.live.offer is None
        await control.send({"matched": 1})
        offer = await _read_until(control, "offer")
        assert [one["key"] for one in offer["offer"]["files"]] == ["a"]


@pytest.mark.integration
@_needs_psk
async def test_a_connection_holds_little_until_it_locks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    limits: list[object] = []
    real = swap.HostSession.on_connection

    async def seen(self: Any, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        limits.append(getattr(reader, "_limit", None))
        await real(self, reader, writer)

    monkeypatch.setattr(swap.HostSession, "on_connection", seen)
    async with _host_rig(tmp_path) as rig:
        await rig.join()
    assert limits and set(limits) == {lock.UNLOCKED_BUFFER}


async def _guess(rig: Any) -> dict[str, Any]:
    """A joining that stops once it has the host's values: enough for a guess at the code."""
    conn = await rig.dial_joining()
    guest = GuestJoining(_device(), rig.started.token.secret, {})
    await conn.send(guest.opening())
    said = await conn.read(WITHIN)
    conn.close()
    assert isinstance(said, dict)
    return said


@pytest.mark.integration
@_needs_psk
async def test_a_token_tried_by_too_many_joinings_ends_the_swap(tmp_path: Path) -> None:
    """Each joining that reached the host's values is a guess at the code. The eighth is still
    answered, for a connection that drops half way; the ninth ends the swap with words."""
    async with _host_rig(tmp_path, {"a": b"a file"}) as rig:
        for _ in range(swap_handshake.JOININGS_MOST):
            assert "nonce" in await _guess(rig)
        assert await _guess(rig) == {"refused": swap_handshake.TRIED}
        row = await rig.ended()
        assert (row.state, row.end_reason) == ("ended", swap_handshake.TRIED)
        assert (
            "There were too many attempts to use this token. Start a new Swap."
            in swap_handshake.FAILED_WORDS[swap_handshake.TRIED]
        )


@pytest.mark.integration
@_needs_psk
async def test_joinings_are_taken_one_at_a_time(tmp_path: Path) -> None:
    """A second joining while one is under way is refused: two side by side would be two guesses
    in the time of one. The first, taken, goes on to join."""
    async with _host_rig(tmp_path, {"a": b"a file"}) as rig:
        secret = rig.started.token.secret
        first = await rig.dial_joining()
        guest = GuestJoining(_device(), secret, {})
        await first.send(guest.opening())
        answer = await first.read(WITHIN)
        assert isinstance(answer, dict)
        second = await rig.dial_joining()
        await second.send(GuestJoining(_device(), secret, {}).opening())
        assert await second.read(WITHIN) == {"refused": "busy"}
        await first.send(guest.reveal(answer))
        final = await first.read(WITHIN)
        assert isinstance(final, dict)
        joined = guest.finish(final)
        assert joined.peer.session == rig.id
        assert rig.live.joinings == 1


@pytest.mark.integration
@_needs_psk
async def test_a_device_is_remembered_only_once_both_people_said_the_code_matches(
    tmp_path: Path,
) -> None:
    """Joined is not met: the token alone keeps nothing. This side's They match alone keeps
    nothing either; the other's word as well keeps the device, by its id and nothing else."""
    async with _host_rig(tmp_path, {"a": b"a file"}) as rig:
        control = await rig.join()
        await rig.sessions.answer_code(rig.id, True)
        await asyncio.sleep(0.2)
        assert await rig.sessions.store.partners() == []
        await control.send({"matched": 1})
        await _until(lambda: rig.live.peer_matched.done())
        kept = await until(rig.sessions.store.partners, "the device kept")
        assert [(row["device"], row["name"], row["swaps"]) for row in kept] == [
            (rig.live.peer, None, 1)
        ]


# --- Swap again: a swap for one device ------------------------------------------------------------


async def _join_as(rig: Any, me: Any) -> list[dict[str, Any]]:
    """A whole joining as `me`, signed with its own key: every frame the host sent back."""
    conn = await rig.dial_joining()
    guest = GuestJoining(me, rig.started.token.secret, {})
    heard: list[dict[str, Any]] = []
    try:
        await conn.send(guest.opening())
        answer = await conn.read(WITHIN)
        assert isinstance(answer, dict)
        heard.append(answer)
        await conn.send(guest.reveal(answer))
        final = await conn.read(WITHIN)
        assert isinstance(final, dict)
        heard.append(final)
        if "refused" in final:
            with pytest.raises((asyncio.IncompleteReadError, ConnectionError, TimeoutError)):
                heard.append(cast("dict[str, Any]", await conn.read(WITHIN)))
    finally:
        conn.close()
    return heard


@pytest.mark.integration
@_needs_psk
async def test_a_swap_for_one_device_refuses_another_before_anything_about_the_library(
    tmp_path: Path,
) -> None:
    """Started for a device met before, the swap is joined by another, whose signature proves it
    is another: the host refuses it after the check and before its last frame, so no session key,
    no offer and no names go, and the other side hears only that the token was not taken."""
    async with _host_rig(tmp_path, {"a": b"a file"}) as rig:
        meant, other = _device(), _device()
        await rig.sessions.store.remember_partner(meant.id, "01KZEARLIERSWAP0000000001", 1)
        rig.live.for_device = meant.id
        heard = await _join_as(rig, other)
        assert "nonce" in heard[0] and "offer" not in heard[0] and "manifest" not in heard[0]
        assert heard[1:] == [{"refused": swap_handshake.NOT_TAKEN}]
        row = await rig.ended()
        assert (row.state, row.end_reason) == ("ended", swap_handshake.OTHER_GUEST)
        assert row.peer_device is None and row.offered_files == 0
        assert (
            "A different device tried to join"
            in swap_handshake.FAILED_WORDS[swap_handshake.OTHER_GUEST]
        )


@pytest.mark.integration
@_needs_psk
async def test_a_swap_for_a_forgotten_device_takes_it_no_more(tmp_path: Path) -> None:
    """Forgetting the device while its swap waits takes the swap back from it too."""
    async with _host_rig(tmp_path, {"a": b"a file"}) as rig:
        meant = _device()
        await rig.sessions.store.remember_partner(meant.id, "01KZEARLIERSWAP0000000001", 1)
        rig.live.for_device = meant.id
        assert await rig.sessions.store.forget_partner(meant.id)
        heard = await _join_as(rig, meant)
        assert heard[1:] == [{"refused": swap_handshake.NOT_TAKEN}]
        row = await rig.ended()
        assert row.end_reason == swap_handshake.OTHER_GUEST


@pytest.mark.integration
@_needs_psk
async def test_a_swap_for_one_device_is_joined_by_that_device(tmp_path: Path) -> None:
    async with _host_rig(tmp_path, {"a": b"a file"}) as rig:
        meant = _device()
        await rig.sessions.store.remember_partner(meant.id, "01KZEARLIERSWAP0000000001", 1)
        rig.live.for_device = meant.id
        heard = await _join_as(rig, meant)
        assert heard[1]["session"] == rig.id and "sig" in heard[1]
        assert rig.live.joined is not None and rig.live.joined.peer.device == meant.id


# --- connections that name nothing the session has ------------------------------------------------


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize("first", ["a chunk", "no known word", "another session's control"])
async def test_a_connection_under_the_sessions_key_naming_nothing_it_has_is_dropped(
    tmp_path: Path, first: str
) -> None:
    """Past the code a connection may carry chunks, so one that opens with a chunk, with a word
    no Sift sends first, or with a control for another session, is closed unanswered, and the
    session it reached goes on."""
    async with _host_rig(tmp_path, {"a": b"a file"}) as rig:
        await rig.join()
        await rig.offer()
        conn = await rig.dial()
        if first == "a chunk":
            await conn.send_chunk(0, 0, b"bytes nobody asked for")
        elif first == "no known word":
            await conn.send({"hi": 1})
        else:
            await conn.send({"control": "01HANOTHERSESSION00000001"})
        await _dropped(conn)
        row = await rig.sessions.row(rig.id)
        assert row is not None and row.live and row.state == "offered"


@pytest.mark.integration
@_needs_psk
async def test_a_joining_locked_before_the_token_was_used_is_refused_once_it_speaks(
    tmp_path: Path,
) -> None:
    """A connection that locked with the token's secret while it was still good, and only says
    its opening once another has joined, is told the token is used and joins nothing."""
    async with _host_rig(tmp_path) as rig:
        early = await rig.dial_joining()
        await rig.join()
        await early.send(GuestJoining(_device(), rig.started.token.secret, {}).opening())
        assert await early.read(WITHIN) == {"refused": "used"}
        await _dropped(early)
        row = await rig.sessions.row(rig.id)
        assert row is not None and row.state == "connected"


@pytest.mark.integration
@_needs_psk
async def test_a_token_that_leaks_after_the_joining_opens_nothing_while_the_swap_is_cut_off(
    tmp_path: Path,
) -> None:
    """Cut off, the host waits for the device that joined, by the session's key. The token's
    secret was spent at the joining: another device holding the token cannot lock a connection."""
    async with _host_rig(tmp_path) as rig:
        control = await rig.join()
        assert rig.pinger is not None
        rig.pinger.cancel()
        control.close()
        await _until(lambda: rig.live.cut_at)

        with pytest.raises((lock.LockFailed, OSError, asyncio.IncompleteReadError, TimeoutError)):
            late = await rig.dial_joining()
            await late.send(GuestJoining(_device(), rig.started.token.secret, {}).opening())
            await late.read(WITHIN)
        row = await rig.sessions.row(rig.id)
        assert row is not None and row.live and row.cut_off_at is not None
        assert rig.live.joined is not None and rig.live.joinings == 1
        assert rig.live.joinings == 1


class _Opened(Conn):
    """A connection that takes chunks from its first frame, as no joining connection does."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, **_: Any):
        super().__init__(reader, writer, small=False)


@pytest.mark.integration
@_needs_psk
async def test_a_chunk_in_the_joining_exchange_is_refused_past_the_frame_layer_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The frame layer refuses a chunk before the code; should it ever let one through, the
    joining exchange still drops the connection, the guess is counted and the token holds."""
    monkeypatch.setattr(swap_host, "Conn", _Opened)
    async with _host_rig(tmp_path) as rig:
        conn = await rig.dial_joining()
        await conn.send(GuestJoining(_device(), rig.started.token.secret, {}).opening())
        answer = await conn.read(WITHIN)
        assert isinstance(answer, dict) and "nonce" in answer
        await conn.send_chunk(0, 0, b"a chunk for a reveal")
        await _dropped(conn)
        assert rig.live.joinings == 1 and rig.live.joined is None
        row = await rig.sessions.row(rig.id)
        assert row is not None and row.state == "waiting"


@pytest.mark.integration
@_needs_psk
async def test_a_guest_that_joins_and_never_dials_the_control_is_lost(tmp_path: Path) -> None:
    async with _host_rig(tmp_path, hello_wait=1.0) as rig:
        assert rig.hoster.target is not None
        joined = await _joined_by_hand(rig.hoster.target, rig.started.token.secret)
        assert joined.peer.session == rig.id
        row = await rig.ended()
        assert (row.state, row.end_reason) == ("failed", swap.LOST)
        assert rig.hoster.stopped == ["tunnel-host"]


@pytest.mark.integration
@_needs_psk
async def test_a_chunk_on_the_control_connection_is_a_lie_and_the_session_is_lost(
    tmp_path: Path,
) -> None:
    async with _host_rig(tmp_path, {"a": b"a file"}) as rig:
        control = await rig.join()
        await rig.offer()
        await control.send_chunk(0, 0, b"a chunk where words go")
        row = await rig.ended()
        assert (row.state, row.end_reason) == ("failed", swap.LOST)


@pytest.mark.integration
@_needs_psk
async def test_a_device_that_cannot_be_written_down_is_logged_and_the_swap_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uncached_log(monkeypatch, swap_live)
    async with _host_rig(tmp_path, {"a": b"a file"}) as rig:

        async def broken(*_: Any) -> None:
            raise RuntimeError("the library is read only")

        monkeypatch.setattr(rig.sessions.store, "remember_partner", broken)
        control = await rig.join()
        with capture_logs() as written:
            await rig.sessions.answer_code(rig.id, True)
            await control.send({"matched": 1})
            await _until(lambda: any(one["event"] == "swap.partner_not_kept" for one in written))
        (line,) = [one for one in written if one["event"] == "swap.partner_not_kept"]
        assert line["error"] == "RuntimeError"
        assert await rig.sessions.store.partners() == []
        row = await rig.sessions.row(rig.id)
        assert row is not None and row.live


@pytest.mark.integration
@_needs_psk
async def test_a_session_ended_before_both_said_the_code_matches_keeps_no_device(
    tmp_path: Path,
) -> None:
    async with _host_rig(tmp_path, {"a": b"a file"}) as rig:
        await rig.join()
        live = rig.live
        await rig.sessions.end(rig.id)
        await rig.ended()
        await asyncio.wait_for(
            live._remember_when_matched("a device met by token"), EVENTUALLY_SECONDS
        )
        assert await rig.sessions.store.partners() == []
