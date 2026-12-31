# SPDX-License-Identifier: AGPL-3.0-or-later
"""The guest of a swap against a host written by hand to say the wrong thing, on loopback."""

from __future__ import annotations

import asyncio
import errno
import os
import threading
from contextlib import suppress
from pathlib import Path
from typing import Any, cast

import pytest
from blake3 import blake3
from structlog.testing import capture_logs

import sift.slices.swap.schema
import sift.slices.workbench.schema  # noqa: F401 (the ledger a swap's start and end go on)
from sift.kernel.db import Database
from sift.slices.swap import guest as guest_side
from sift.slices.swap import handshake, receipt, transfer
from sift.slices.swap import receiving as receiving_side
from sift.slices.swap import session as swap
from sift.slices.swap import token as token_module
from sift.slices.swap.handshake import HostJoining
from sift.slices.swap.models import Diff
from sift.slices.swap.session import (
    REDIAL_LIMIT,
    Ladder,
    Taken,
)
from sift.slices.swap.tests.test_session import (
    _ADDRESS,
    _HOST_SESSION,
    _MASTER,
    _PORT,
    VIEWER,
    WITHIN,
    _bad_chunk,
    _cut_row,
    _device,
    _dropped,
    _Egress,
    _guest_rig,
    _header,
    _keep_pinging,
    _needs_psk,
    _read_until,
    _refusing_proxy,
    _send_whole,
    _sessions,
    _until,
)
from sift.slices.swap.transfer import CHUNK_SIZE
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS
from sift.testing.logs import uncached_log


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize(
    ("way_out", "reason"),
    [
        ("no tunnel", handshake.TUNNEL_DOWN),
        ("a proxy that is gone", handshake.TUNNEL_DOWN),
        ("a tunnel that carries nothing", handshake.NOT_REACHED),
    ],
)
async def test_a_guest_that_never_got_through_says_which_side_to_look_at(
    tmp_path: Path, way_out: str, reason: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No connection was made, so none was lost: this device's tunnel, or the other person's Sift."""
    uncached_log(monkeypatch, swap)
    refusing = await _refusing_proxy()
    port = refusing.sockets[0].getsockname()[1]
    if way_out == "a proxy that is gone":
        refusing.close()
        await refusing.wait_closed()
    egress = _Egress(None if way_out == "no tunnel" else f"http://127.0.0.1:{port}")
    try:
        with capture_logs() as written:
            async with _guest_rig(tmp_path, egress=egress) as rig:
                row = await rig.ended()

                assert (row.state, row.end_reason) == ("failed", reason)
                assert rig.accepted.empty(), "nothing reached the host"
    finally:
        refusing.close()
    if way_out == "no tunnel":
        assert [line["event"] for line in written if line["event"] == "swap.no_tunnel"]
    else:
        reasons = [line["why"] for line in written if line["event"] == "swap.could_not_reach"]
        assert len(reasons) == 1 and reasons[0], "the failed dial is logged once, with its reason"
    joined = [line for line in written if line["event"] == "swap.joined"]
    assert joined and joined[0]["swap_row"] == rig.id, "the session id is beside the short one"


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize("answer", ["a chunk", "another session's signature", "a close"])
async def test_a_host_that_does_not_answer_the_hello_as_this_sessions_host_ends_it_as_lost(
    tmp_path: Path, answer: str
) -> None:
    async with _guest_rig(tmp_path) as rig:
        conn = await rig.conn()
        opening = await conn.read(WITHIN)
        assert isinstance(opening, dict)

        if answer == "a chunk":
            await conn.send_chunk(0, 0, b"a chunk for a hello")
        elif answer == "another session's signature":
            # The host's own key, signing an exchange under another secret: not this one.
            other = HostJoining(rig.host, os.urandom(32), {}, _HOST_SESSION)
            await conn.send(other.answer(opening))
            reveal = await conn.read(WITHIN)
            assert isinstance(reveal, dict)
            _device_id, guest_side, _says = handshake._side_of(reveal)
            digest = handshake._transcript(
                other.secret, bytes.fromhex(opening["commit"]), guest_side, other.side
            )
            signature = rig.host.signer.sign(handshake._signed("host", digest, _HOST_SESSION))
            await conn.send({"sig": signature.hex(), "session": _HOST_SESSION})
        else:
            conn.close()

        row = await rig.ended()
        assert (row.state, row.end_reason) == ("failed", swap.LOST)


@pytest.mark.integration
@_needs_psk
async def test_a_token_the_host_has_taken_already_ends_the_guest_as_used(tmp_path: Path) -> None:
    async with _guest_rig(tmp_path) as rig:
        conn = await rig.conn()
        await conn.read(WITHIN)

        await conn.send({"refused": "used"})

        row = await rig.ended()
        # Its own reason and words, never "lost": the host is there and said no.
        assert (row.state, row.end_reason) == ("ended", swap.USED)


@pytest.mark.integration
@_needs_psk
async def test_a_host_answering_with_another_devices_key_ends_it_as_the_wrong_device(
    tmp_path: Path,
) -> None:
    async with _guest_rig(tmp_path) as rig:
        conn = await rig.conn()
        opening = await conn.read(WITHIN)
        assert isinstance(opening, dict)

        await conn.send(HostJoining(_device(), rig.secret, {}, _HOST_SESSION).answer(opening))

        row = await rig.ended()
        assert (row.state, row.end_reason) == ("ended", swap.WRONG_DEVICE)
        assert row.offered_files == 0


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize(
    ("what", "state", "reason"),
    [("an end", "ended", swap.REFUSED), ("a close", "connected", swap.LOST)],
)
async def test_a_host_that_refuses_at_the_code_ends_the_guest_and_one_gone_cuts_it_off(
    tmp_path: Path, what: str, state: str, reason: str
) -> None:
    async with _guest_rig(tmp_path) as rig:
        control = await rig.connected()

        if what == "an end":
            await control.send({"end": "refused"})
            row = await rig.ended()
            assert (row.state, row.end_reason) == (state, reason)
            return
        assert rig.pinger is not None
        rig.pinger.cancel()
        control.close()

        # Gone away is a tunnel dropping: cut off at the code, and dialling again.
        cut = await _cut_row(rig.sessions, rig.id)
        assert (cut.state, cut.live) == (state, True)


@pytest.mark.integration
@_needs_psk
async def test_they_match_on_the_guest_releases_nothing_and_an_end_there_tells_the_host(
    tmp_path: Path,
) -> None:
    async with _guest_rig(tmp_path) as rig:
        control = await rig.connected()

        await rig.sessions.answer_code(rig.id, True)
        row = await rig.sessions.row(rig.id)
        assert row is not None and row.state == "connected", "only the host's press releases"
        await rig.sessions.end(rig.id)

        assert (await _read_until(control, "end"))["end"] == "ended"
        row = await rig.ended()
        assert (row.state, row.end_reason) == ("ended", swap.ENDED_BY_YOU)


@pytest.mark.integration
@_needs_psk
async def test_an_end_pressed_at_the_offer_screen_ends_the_guest_and_tells_the_host(
    tmp_path: Path,
) -> None:
    async with _guest_rig(tmp_path) as rig:
        control = await rig.connected()
        await rig.offer_to(control)

        await rig.sessions.end(rig.id)

        assert (await _read_until(control, "end"))["end"] == "ended"
        row = await rig.ended()
        assert (row.state, row.end_reason, row.offered_files) == ("ended", swap.ENDED_BY_YOU, 1)


@pytest.mark.integration
@_needs_psk
async def test_an_offer_that_does_not_read_as_one_ends_the_guest_as_lost(tmp_path: Path) -> None:
    async with _guest_rig(tmp_path) as rig:
        control = await rig.connected()
        await rig.matched()

        await control.send({"offer": {"files": "all of them"}})

        row = await rig.ended()
        assert (row.state, row.end_reason, row.offered_files) == ("failed", swap.LOST, 0)


@pytest.mark.integration
@_needs_psk
async def test_the_hosts_port_moving_sends_the_next_dial_there_and_a_bad_move_is_passed_over(
    tmp_path: Path,
) -> None:
    async with _guest_rig(tmp_path) as rig:
        control = await rig.connected()
        live = rig.live
        # Where no token could point, another address than the token's, and ports that are not
        # ones: none moves the next dial. A message the guest has no use for is passed over the
        # same way.
        await control.send({"what": "a message from a later Sift"})
        await control.send({"moved": {"address": "10.0.0.7", "port": _PORT + 3}})
        await control.send({"moved": {"address": "8.8.8.8", "port": _PORT + 3}})
        await control.send({"moved": {"address": _ADDRESS, "port": "the next one"}})
        await control.send({"moved": {"address": _ADDRESS, "port": 10**30}})
        await rig.offer_to(control)
        assert (live.address, live.port) == (_ADDRESS, _PORT)

        await control.send({"moved": {"address": _ADDRESS, "port": _PORT + 7}})
        await _until(lambda: live.port == _PORT + 7)
        await rig.take(control)
        stream, _ = await rig.stream()
        await stream.send({"file": 0, "cannot": True})

        row = await rig.ended()
        assert row.state == "done"
        moved = f"CONNECT {_ADDRESS}:{_PORT + 7} HTTP/1.1".encode()
        # The joining connection and the control went to the token's port, the stream after
        # the move to the new one.
        first = f"CONNECT {_ADDRESS}:{_PORT} HTTP/1.1".encode()
        assert rig.proxy.targets[:2] == [first, first]
        assert rig.proxy.targets[2:] and set(rig.proxy.targets[2:]) == {moved}


@pytest.mark.integration
@_needs_psk
async def test_an_answer_naming_a_file_the_offer_never_had_ends_the_guest_as_lost(
    tmp_path: Path,
) -> None:
    def ghost(taken: Taken) -> Diff:
        return Diff(wanted=["never-offered"], people={})

    async with _guest_rig(tmp_path, answer=ghost) as rig:
        control = await rig.connected()
        await rig.offer_to(control)

        await rig.sessions.take(rig.id, Taken())

        row = await rig.ended()
        assert (row.state, row.end_reason, row.wanted_files) == ("failed", swap.LOST, 0)


@pytest.mark.integration
@_needs_psk
async def test_the_answer_sent_names_none_of_this_library_s_people(tmp_path: Path) -> None:
    """The guest keeps its matches for the landing and the host reads none of them: the diff frame
    on the wire is the answer as `Diff.for_the_other_side` makes it."""

    def matched(taken: Taken) -> Diff:
        return Diff(wanted=["a"], people={0: "p-marked", 1: "p-plain"})

    async with _guest_rig(tmp_path, answer=matched) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        sent = await rig.take(control)

        assert sent["wanted"] == ["a"]
        assert not sent.get("people")
        assert "p-marked" not in str(sent) and "p-plain" not in str(sent)


@pytest.mark.integration
@_needs_psk
async def test_a_file_nobody_asked_for_is_turned_down_and_one_the_host_cannot_send_is_failed(
    tmp_path: Path,
) -> None:
    def only_a(taken: Taken) -> Diff:
        return Diff(wanted=["a"], people={})

    async with _guest_rig(tmp_path, {"a": b"wanted", "b": b"not asked for"}, answer=only_a) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        assert (await rig.take(control))["wanted"] == ["a"]
        live = rig.live
        stream, _ = await rig.stream()

        await stream.send(_header(1, b"not asked for"))
        assert await stream.read(WITHIN) == {"skip": 1}
        await stream.send({"file": 0, "cannot": True})

        row = await rig.ended()
        assert (row.state, row.end_reason) == ("done", swap.REASON_DONE)
        assert (live.unwanted, live.failed_files, rig.landed) == (1, {0}, {})


@pytest.mark.integration
@_needs_psk
async def test_a_chunk_sent_twice_is_written_once_and_a_verified_file_offered_again_is_confirmed(
    tmp_path: Path,
) -> None:
    first = os.urandom(CHUNK_SIZE + 5)
    async with _guest_rig(tmp_path, {"a": first, "b": b"the host lost this one"}) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        one, _ = await rig.stream()
        two, _ = await rig.stream()

        await one.send(_header(0, first))
        assert await one.read(WITHIN) == {"have": []}
        for _ in range(2):
            await one.send_chunk(0, 0, first[:CHUNK_SIZE])
            assert await one.read(WITHIN) == {"ack": 0, "file": 0}
        await one.send_chunk(0, 1, first[CHUNK_SIZE:])
        assert await one.read(WITHIN) == {"ack": 1, "file": 0}
        assert await one.read(WITHIN) == {"file_done": 0}
        # Offered again on another stream, as after a lost word: confirmed, not received again.
        await two.send(_header(0, first))
        assert await two.read(WITHIN) == {"file_done": 0}
        await two.send({"file": 1, "cannot": True})

        row = await rig.ended()
        assert row.state == "done"
        assert rig.landed == {"a": first}
        assert row.sent_bytes == len(first), "the chunk sent twice was counted once"


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize(
    "lie",
    [
        "a chunk before its file",
        "a file with no index",
        "a file larger than offered",
        "a chunk of another file",
    ],
)
async def test_a_stream_that_says_what_a_host_does_not_is_dropped_and_dialled_again(
    tmp_path: Path, lie: str
) -> None:
    data = b"a small file"
    async with _guest_rig(tmp_path, {"a": data}) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        stream, number = await rig.stream()

        if lie == "a chunk before its file":
            await stream.send_chunk(0, 0, data)
        elif lie == "a file with no index":
            await stream.send({"file": "the first"})
        elif lie == "a file larger than offered":
            await stream.send({**_header(0, data), "size": 10**12})
        else:
            await stream.send(_header(0, data))
            assert await stream.read(WITHIN) == {"have": []}
            await stream.send_chunk(1, 0, data)

        await _dropped(stream)
        again, _ = await rig.stream(number)
        await _send_whole(again, 0, data)
        row = await rig.ended()
        assert row.state == "done" and rig.landed == {"a": data}


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize("fault", ["a chunk past its retries", "a whole file that does not match"])
async def test_a_file_that_fails_its_check_is_skipped_and_forgotten(
    tmp_path: Path, fault: str
) -> None:
    data = b"a small file"
    async with _guest_rig(tmp_path, {"a": data}) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        stream, _ = await rig.stream()

        if fault == "a chunk past its retries":
            await stream.send(_header(0, data))
            assert await stream.read(WITHIN) == {"have": []}
            for _ in range(transfer.MAX_RETRIES):
                stream.writer.write(_bad_chunk(0, 0, data))
                assert await stream.read(WITHIN) == {"again": 0, "file": 0}
            stream.writer.write(_bad_chunk(0, 0, data))
        else:
            await stream.send(_header(0, data, digest="0" * 64))
            assert await stream.read(WITHIN) == {"have": []}
            await stream.send_chunk(0, 0, data)
            assert await stream.read(WITHIN) == {"ack": 0, "file": 0}
        assert await stream.read(WITHIN) == {"skip": 0}

        row = await rig.ended()
        assert row.state == "done" and rig.landed == {}
        assert await rig.sessions.store.manifest(rig.id, "a") is None
        assert not rig.staged("a").exists()


@pytest.mark.integration
@_needs_psk
async def test_a_file_an_earlier_swap_with_the_same_host_left_half_done_resumes_where_it_stopped(
    tmp_path: Path,
) -> None:
    whole = os.urandom(CHUNK_SIZE + 5)
    async with _guest_rig(tmp_path, {"a": whole}, run=False) as rig:
        store, earlier = rig.sessions.store, "01HEARLIERSWAP00000000001"
        await store.create(
            earlier, role="guest", started_at=1, started_by=VIEWER, peer_device=rig.host.id
        )
        await store.end(earlier, state="failed", reason=swap.LOST, now=2)
        staged = transfer.staged_path(rig.sessions.staging, earlier, "a")
        await asyncio.to_thread(transfer.write_chunk, staged, 0, whole[:CHUNK_SIZE])
        now = rig.sessions.now()
        await store.put_manifest(
            earlier,
            "a",
            size=len(whole),
            chunk_size=CHUNK_SIZE,
            digest=blake3(whole).hexdigest(),
            staged_path=str(staged),
            now=now,
        )
        await store.record_done(earlier, "a", [0], now)
        rig.task = asyncio.create_task(rig.sessions.run(rig.context))  # type: ignore[arg-type]
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        stream, _ = await rig.stream()

        await stream.send(_header(0, whole))

        assert await stream.read(WITHIN) == {"have": [0]}
        await stream.send_chunk(0, 1, whole[CHUNK_SIZE:])
        assert await stream.read(WITHIN) == {"ack": 1, "file": 0}
        assert await stream.read(WITHIN) == {"file_done": 0}
        row = await rig.ended()
        assert rig.landed == {"a": whole}
        assert row.sent_bytes == 5, "only what this swap moved"


@pytest.mark.integration
@_needs_psk
async def test_a_file_that_will_not_land_is_counted_failed_and_the_swap_finishes(
    tmp_path: Path,
) -> None:
    async def refuse(session: Any, received: Any, *, ctx: Any) -> None:
        raise RuntimeError("the library would not take it")

    data = b"a small file"
    async with _guest_rig(tmp_path, {"a": data}, land=refuse) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        live = rig.live
        stream, _ = await rig.stream()

        await _send_whole(stream, 0, data)

        row = await rig.ended()
        assert (row.state, row.end_reason) == ("done", swap.REASON_DONE)
        assert (live.done_files, live.failed_files) == (set(), {0})
        assert not rig.staged("a").exists()


@pytest.mark.integration
@_needs_psk
async def test_a_full_disk_while_landing_keeps_the_file_staged_and_ends_the_swap(
    tmp_path: Path,
) -> None:
    """Not the file's fault: it stays staged with its manifest for a later swap, nothing more is
    added, and the swap ends as a full disk instead of counting the file failed."""

    async def full(session: Any, received: Any, *, ctx: Any) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    data = b"a small file"
    async with _guest_rig(tmp_path, {"a": data}, land=full) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        live = rig.live
        stream, _ = await rig.stream()

        await _send_whole(stream, 0, data)

        row = await rig.ended()
        assert (row.state, row.end_reason) == ("failed", swap.DISK_FULL)
        assert (live.done_files, live.failed_files) == (set(), set())
        assert rig.staged("a").exists()
        assert await rig.sessions.store.manifest(rig.id, "a") is not None


@pytest.mark.integration
@_needs_psk
async def test_an_end_whose_adding_fails_still_ends_and_keeps_its_receipt(
    tmp_path: Path,
) -> None:
    """Whatever goes wrong adding what was received, the end goes on: the row and the receipt
    are written, and what was not added stays staged."""
    async with _guest_rig(tmp_path, {"a": b"a small file"}) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)

        async def breaks() -> None:
            raise RuntimeError("the library went away")

        cast(Any, rig.live).land_the_rest = breaks
        await rig.sessions.end(rig.id)
        row = await rig.ended()
        assert row.end_reason == swap.ENDED_BY_YOU
        assert await receipt.read(rig.sessions.store.database, rig.id) is not None


@pytest.mark.integration
@_needs_psk
async def test_an_end_while_a_file_lands_waits_for_it_to_be_added_then_ends(
    tmp_path: Path,
) -> None:
    """An end never stops a file between its copy and its lines: the landing goes on to its end,
    the end waits for it, and only then is the swap ended with the file added."""
    landing = asyncio.Event()
    let_on = asyncio.Event()
    added: list[str] = []

    async def slow(session: Any, received: Any, *, ctx: Any) -> None:
        landing.set()
        await let_on.wait()
        added.append("a")

    data = b"a small file"
    async with _guest_rig(tmp_path, {"a": data}, land=slow) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        live = rig.live
        stream, number = await rig.stream()
        await _send_whole(stream, 0, data)
        await asyncio.wait_for(landing.wait(), WITHIN)
        # Every file is in: a stream the host drops now is not dialled again.
        stream.close()
        await _until(live.streams[number].done)

        ending = asyncio.create_task(rig.sessions.end(rig.id))
        await _until(lambda: live.ending)
        row = await rig.sessions.row(rig.id)
        assert row is not None and row.live, "not ended while a file is landing"
        let_on.set()
        await ending

        row = await rig.ended()
        assert (row.state, row.end_reason) == ("ended", swap.ENDED_BY_YOU)
        assert added == ["a"] and live.done_files == {0}
        assert not rig.staged("a").exists()
        assert await rig.sessions.store.manifest(rig.id, "a") is None


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize("stopping", [False, True])
async def test_an_end_adds_every_file_received_whole_and_only_a_stop_leaves_them_staged(
    tmp_path: Path, stopping: bool
) -> None:
    """Two files received whole, one landing and one waiting its turn, when End is pressed: the
    end adds both before the receipt, which keeps nothing back. At a stop of Sift only the one
    already landing is finished; the other stays staged with its manifest for a later swap."""
    landing = asyncio.Event()
    let_on = asyncio.Event()
    added: list[str] = []

    async def slow(session: Any, received: Any, *, ctx: Any) -> None:
        landing.set()
        await let_on.wait()
        added.append(received.key)

    files = {"a": b"the first file", "b": b"the second file"}
    async with _guest_rig(tmp_path, files, land=slow) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        live = rig.live
        if stopping:
            cast(Any, live.context).called_off = lambda: True
        stream, number = await rig.stream()
        await _send_whole(stream, 0, files["a"])
        await asyncio.wait_for(landing.wait(), WITHIN)
        await _send_whole(stream, 1, files["b"])
        await _until(lambda: live.verified == {0, 1})
        stream.close()
        await _until(live.streams[number].done)

        ending = asyncio.create_task(rig.sessions.end(rig.id))
        await _until(lambda: live.ending)
        let_on.set()
        await ending
        await rig.ended()

        kept = await receipt.read(rig.sessions.store.database, rig.id)
        assert kept is not None
        if stopping:
            assert added == ["a"]
            assert rig.staged("b").exists()
            assert await rig.sessions.store.manifest(rig.id, "b") is not None
            assert kept.body["not_kept"] == 1
        else:
            assert sorted(added) == ["a", "b"] and live.done_files == {0, 1}
            assert not rig.staged("b").exists()
            assert kept.body["not_kept"] == 0


@pytest.mark.integration
@_needs_psk
async def test_a_token_its_host_turns_down_says_so_and_cannot_be_joined_again(
    tmp_path: Path,
) -> None:
    """The host answers and refuses the token's key (a token of a swap it ended, or of another
    one): the guest says their Sift didn't take it, not that the connection was lost. Pasted
    again, a token this device already joined with is refused before anything is dialled."""
    async with _guest_rig(tmp_path, run=False) as rig:
        rig.lock_with[0] = os.urandom(32)
        rig.task = asyncio.create_task(rig.sessions.run(rig.context))  # type: ignore[arg-type]
        row = await rig.ended()
        assert (row.state, row.end_reason) == ("failed", handshake.NOT_TAKEN)
        assert (
            "The other person's Sift didn't accept that token. It may be from a Swap "
            "that ended, so ask for a new one."
        ) in handshake.FAILED_WORDS[handshake.NOT_TAKEN]
        made = token_module.mint(
            _ADDRESS, _PORT, rig.host.id, rig.sessions.now(), secret=rig.secret
        )
        with pytest.raises(
            swap.SwapRefused,
            match=r"You already used this token, and that Swap has ended\. Ask the other person for a new one\.",
        ) as refused:
            await rig.sessions.join(
                viewer_id=VIEWER, token_text=made.text, dest_folder_id="folder", master_key=_MASTER
            )
        assert refused.value.field == handshake.PASTED_FIELD
        # Another token from the same host is a new swap, and joins as any does.
        other = token_module.mint(_ADDRESS, _PORT, rig.host.id, rig.sessions.now())
        assert await rig.sessions.join(
            viewer_id=VIEWER, token_text=other.text, dest_folder_id="folder", master_key=_MASTER
        )


@pytest.mark.unit
async def test_a_landing_is_never_split_by_a_cancel() -> None:
    """The task awaiting a landing is cancelled half-way: the landing runs to its end (the file
    and its lines are one unit), and only then is the cancel raised."""
    from sift.slices.swap.receiving import _whole

    started = asyncio.Event()
    let_on = asyncio.Event()
    finished: list[str] = []

    async def land() -> str:
        started.set()
        await let_on.wait()
        finished.append("lines written")
        return "landed"

    waiting = asyncio.create_task(_whole(land()))
    await asyncio.wait_for(started.wait(), WITHIN)
    waiting.cancel()
    await asyncio.sleep(0)
    assert not waiting.done(), "the cancel waits for the landing"
    let_on.set()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    assert finished == ["lines written"]
    assert await _whole(asyncio.sleep(0, "fine")) == "fine"


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize("how", ["no stream locks", "every stream drops"])
async def test_streams_that_cannot_be_kept_up_cut_the_swap_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    monkeypatch.setattr(guest_side, "REDIAL_LIMIT", 2)
    async with _guest_rig(tmp_path) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        if how == "no stream locks":
            rig.lock_with[0] = os.urandom(32)

        async def drop_every_stream() -> None:
            while True:
                conn, _ = await rig.stream()
                conn.close()

        dropper = asyncio.create_task(drop_every_stream())
        try:
            await rig.take(control)
            row = await _cut_row(rig.sessions, rig.id)
        finally:
            dropper.cancel()
        assert (row.state, row.live) == ("transferring", True)


@pytest.mark.integration
@_needs_psk
async def test_a_rising_rate_opens_another_stream_while_files_are_still_coming(
    tmp_path: Path,
) -> None:
    data = os.urandom(CHUNK_SIZE + 5)
    async with _guest_rig(tmp_path, {"a": data}, rate_window=0.1) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        # The ladder's own climb is proven above; here, any window reads as a rise.
        rig.live.ladder = Ladder(best=-1.0)
        await rig.take(control)

        fifth, number = await rig.stream(swap.STREAMS_START)

        assert number == swap.STREAMS_START
        await _send_whole(fifth, 0, data)
        row = await rig.ended()
        assert row.state == "done" and rig.landed == {"a": data}


@pytest.mark.integration
@_needs_psk
async def test_a_rising_rate_opens_no_stream_once_every_file_is_in(tmp_path: Path) -> None:
    release = asyncio.Event()

    async def held(session: Any, received: Any, *, ctx: Any) -> None:
        await release.wait()

    data = b"a small file"
    async with _guest_rig(tmp_path, {"a": data}, land=held, rate_window=0.2) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        live = rig.live
        stream, _ = await rig.stream()
        await _send_whole(stream, 0, data)
        # Sent is not received: the claim starts once the guest has verified every file.
        await _until(lambda: live.received_all)

        live.ladder = Ladder(best=-1.0)
        await _until(lambda: live.ladder.best != -1.0)

        assert live.ladder.streams == swap.STREAMS_START + 1
        assert len(live.streams) == swap.STREAMS_START, "nothing is left to open one for"
        release.set()
        row = await rig.ended()
        assert row.state == "done"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("part", "words"),
    [
        ("make_offer", "the offer"),
        ("assess", "the diff"),
        ("land", "the landing"),
        ("path_of", "the host's files"),
        ("weigh", "the weighing"),
    ],
)
async def test_a_part_the_sessions_were_not_given_fails_loudly_when_it_is_called(
    tmp_path: Path, part: str, words: str
) -> None:
    sessions = _sessions(Database(tmp_path / "never-opened.sqlite3"), tmp_path)

    with pytest.raises(RuntimeError, match=f"^{words} is not wired$"):
        await getattr(sessions, part)("anything")


@pytest.mark.integration
@_needs_psk
async def test_a_stream_that_finds_the_swap_ended_between_two_files_stops_without_a_word(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The host ends a stream by saying "none". A swap ended from this side (lost, or every file
    resolved) ends it too: the stream stops before asking for another header, and the dial loop
    stops with it rather than dialling again."""
    async with _guest_rig(tmp_path, {"a": b"a" * 200}) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        live = rig.live
        real_receive = live.receive

        async def ending(conn: swap.Conn, **how: Any) -> bool:
            live.ended.set()
            return await real_receive(conn, **how)

        monkeypatch.setattr(live, "receive", ending)
        _stream, number = await rig.stream()
        await asyncio.wait_for(live.streams[number], timeout=EVENTUALLY_SECONDS)
        assert live.conns == set()


async def test_a_stream_that_drops_after_each_file_it_received_keeps_going_past_the_redial_limit(
    tmp_path: Path,
) -> None:
    """The failures counted are dials that failed IN A ROW. A stream that delivers a file and then
    drops has not failed in a row: it worked, then the line went. Counted without the reset, the
    fifth such drop over a long swap would end the whole swap as lost with every file received."""
    files = {name: name.encode() * 200 for name in "abcdefg"}
    async with _guest_rig(tmp_path, files) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        stream, number = await rig.stream()
        for index in range(REDIAL_LIMIT + 1):
            await _send_whole(stream, index, files[chr(ord("a") + index)])
            # The line goes from the host's side, after a file landed: the guest dials again.
            stream.close()
            stream, _ = await rig.stream(number)
        await _send_whole(stream, REDIAL_LIMIT + 1, files["g"])
        row = await rig.ended()
        assert row.state == "done", row.state
        assert rig.landed == files


# --- the guest's own files, in a swap both ways ----------------------------------------------------


async def test_each_window_opens_streams_only_for_a_direction_whose_files_still_move(
    tmp_path: Path,
) -> None:
    """Sending back while nothing has come in yet: the window opens streams up this side's upload
    and none for files nobody is sending it, and none either way once its files are settled."""
    async with _guest_rig(tmp_path, run=False) as rig:
        live = rig.live
        opened: list[tuple[int, bool]] = []
        live._open_stream = lambda number, *, back=False: opened.append((number, back))  # type: ignore[method-assign]
        back = guest_side._BackSending(live)
        live.other_way = back
        back.wanted = [0]
        back.transferring = True

        await live.on_window()

        assert opened == [(number, True) for number in range(swap.STREAMS_START)]
        opened.clear()
        back.done_files = {0}
        await live.on_window()
        assert opened == [], "every file of this side's is settled"


async def test_this_sides_offer_opens_streams_only_when_the_host_wanted_something(
    tmp_path: Path,
) -> None:
    async with _guest_rig(tmp_path, run=False) as rig:
        live = rig.live
        opened: list[tuple[int, bool]] = []
        live._open_stream = lambda number, *, back=False: opened.append((number, back))  # type: ignore[method-assign]
        back = guest_side._BackSending(live)

        back._sending_started()
        assert opened == [], "the host wanted none of this side's files"
        back.wanted = [0]
        back._sending_started()
        assert opened == [(number, True) for number in range(swap.STREAMS_START)]


async def test_this_sides_they_match_says_what_it_offers_once_and_an_end_first_offers_nothing(
    tmp_path: Path,
) -> None:
    from sift.kernel.access import Role, Viewer
    from sift.slices.swap.models import Chosen

    async with _guest_rig(tmp_path, run=False) as rig:
        live = rig.live
        back = guest_side._BackSending(live)
        admin = Viewer(id="admin", role=Role.ADMIN)
        first = [Chosen(kind="person", id="p1")]

        back.choose(admin, first, False)
        back.choose(admin, [Chosen(kind="tag", id="t1")], True)

        assert (back.chosen, back.share_boxes) == (first, False), "the first They match stands"

        unanswered = guest_side._BackSending(live)
        await rig.sessions.end(rig.id)
        assert await unanswered.match_then_send() is False
        assert unanswered.offer is None


# --- receiving: what lands beside the files, and a file carried on several streams -----------------


@pytest.mark.integration
@_needs_psk
async def test_people_whose_fingerprints_will_not_land_cost_those_fingerprints_and_never_the_swap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def failing(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("the face feature is down")

    uncached_log(monkeypatch, receiving_side)
    data = b"a small file"
    with capture_logs() as written:
        async with _guest_rig(tmp_path, {"a": data}, land_fingerprints=failing) as rig:
            control = await rig.connected()
            await rig.offer_to(control)
            await rig.take(control)
            stream, _ = await rig.stream()
            await _send_whole(stream, 0, data)
            row = await rig.ended()
    assert (row.state, rig.landed) == ("done", {"a": data})
    said = [line for line in written if line["event"] == "swap.fingerprints_not_landed"]
    assert [line["error"] for line in said] == ["RuntimeError"], "the type alone"


@pytest.mark.integration
@_needs_psk
async def test_cancel_while_fingerprints_land_ends_the_swap_before_any_file_is_asked_for(
    tmp_path: Path,
) -> None:
    landing = asyncio.Event()

    async def held(*_args: Any, **_kwargs: Any) -> None:
        landing.set()
        await asyncio.Event().wait()

    async with _guest_rig(tmp_path, land_fingerprints=held) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        live = rig.live
        await asyncio.wait_for(landing.wait(), WITHIN)
        assert rig.task is not None

        rig.task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await rig.task

        assert not live.transferring and live.streams == {}
        row = await rig.sessions.row(rig.id)
        assert row is not None and row.end_reason == swap.ENDED_BY_YOU


@pytest.mark.integration
@_needs_psk
async def test_a_files_map_a_stopped_stream_left_in_this_session_is_taken_up_by_the_next(
    tmp_path: Path,
) -> None:
    """A cut stops a stream wherever it is, between writing the file's map and taking the file up
    included: the next stream to carry the file resumes from the map, not from nothing."""
    whole = os.urandom(CHUNK_SIZE + 5)
    async with _guest_rig(tmp_path, {"a": whole}) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        stream, _ = await rig.stream()
        store, staged, now = rig.sessions.store, rig.staged("a"), rig.sessions.now()
        await asyncio.to_thread(transfer.write_chunk, staged, 0, whole[:CHUNK_SIZE])
        await store.put_manifest(
            rig.id,
            "a",
            size=len(whole),
            chunk_size=CHUNK_SIZE,
            digest=blake3(whole).hexdigest(),
            staged_path=str(staged),
            now=now,
        )
        await store.record_done(rig.id, "a", [0], now)

        await stream.send(_header(0, whole))

        assert await stream.read(WITHIN) == {"have": [0]}
        await stream.send_chunk(0, 1, whole[CHUNK_SIZE:])
        assert await stream.read(WITHIN) == {"ack": 1, "file": 0}
        assert await stream.read(WITHIN) == {"file_done": 0}
        await rig.ended()
        assert rig.landed == {"a": whole}


#: A second file offered, so a swap whose first file fails is not over immediately.
_ANOTHER = b"another file"


async def _two_shares(rig: Any, data: bytes) -> tuple[swap.Conn, swap.Conn]:
    """Two streams, each opened on its half of a two-chunk file."""
    control = await rig.connected()
    await rig.offer_to(control)
    await rig.take(control)
    one, _ = await rig.stream()
    two, _ = await rig.stream()
    for stream, share in ((one, [0]), (two, [1])):
        await stream.send({**_header(0, data), "chunks": share})
        assert await stream.read(WITHIN) == {"have": []}
    return one, two


@pytest.mark.integration
@_needs_psk
async def test_a_second_header_for_a_file_that_disagrees_with_the_first_drops_that_stream(
    tmp_path: Path,
) -> None:
    data = os.urandom(CHUNK_SIZE + 5)
    async with _guest_rig(tmp_path, {"a": data}) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        one, _ = await rig.stream()
        two, _ = await rig.stream()
        await one.send({**_header(0, data), "chunks": [0]})
        assert await one.read(WITHIN) == {"have": []}

        await two.send({**_header(0, data, digest="0" * 64), "chunks": [1]})

        await _dropped(two)
        await one.send_chunk(0, 0, data[:CHUNK_SIZE])
        assert await one.read(WITHIN) == {"ack": 0, "file": 0}, "the file's first header stands"


@pytest.mark.integration
@_needs_psk
async def test_a_file_failed_on_another_stream_is_turned_down_on_this_one_at_its_next_chunk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(receiving_side, "MAX_RETRIES", 0)
    data = os.urandom(CHUNK_SIZE + 5)
    async with _guest_rig(tmp_path, {"a": data, "b": _ANOTHER}) as rig:
        one, two = await _two_shares(rig, data)

        two.writer.write(_bad_chunk(0, 1, data[CHUNK_SIZE:]))
        assert await two.read(WITHIN) == {"skip": 0}
        await one.send_chunk(0, 0, data[:CHUNK_SIZE])

        assert await one.read(WITHIN) == {"skip": 0}
        assert rig.live.failed_files == {0} and not rig.staged("a").exists()


@pytest.mark.integration
@_needs_psk
async def test_a_file_failed_on_another_stream_while_this_one_wrote_keeps_nothing_of_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(receiving_side, "MAX_RETRIES", 0)
    entered, release = threading.Event(), threading.Event()
    real = transfer.write_chunk

    def held(path: Path, index: int, chunk: bytes) -> None:
        if index == 0:
            entered.set()
            release.wait(HELD_SECONDS)
        real(path, index, chunk)

    monkeypatch.setattr(transfer, "write_chunk", held)
    data = os.urandom(CHUNK_SIZE + 5)
    async with _guest_rig(tmp_path, {"a": data, "b": _ANOTHER}) as rig:
        one, two = await _two_shares(rig, data)
        await one.send_chunk(0, 0, data[:CHUNK_SIZE])
        assert await asyncio.to_thread(entered.wait, EVENTUALLY_SECONDS)

        two.writer.write(_bad_chunk(0, 1, data[CHUNK_SIZE:]))
        assert await two.read(WITHIN) == {"skip": 0}
        release.set()

        assert await one.read(WITHIN) == {"skip": 0}
        assert not rig.staged("a").exists(), "the chunk written after the failure went with it"


@pytest.mark.integration
@_needs_psk
async def test_a_file_failed_on_another_stream_while_this_share_was_recorded_is_turned_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The share's last chunk is in, and the file failed elsewhere meanwhile: the share ends with
    the file turned down, not with a word that it is done."""
    monkeypatch.setattr(receiving_side, "MAX_RETRIES", 0)
    monkeypatch.setattr(receiving_side, "RECORD_EVERY", 1)
    data = os.urandom(CHUNK_SIZE + 5)
    async with _guest_rig(tmp_path, {"a": data, "b": _ANOTHER}) as rig:
        store = rig.sessions.store
        recording, release = asyncio.Event(), asyncio.Event()
        real = store.record_done

        async def held(session_id: str, key: str, done: Any, now: int) -> None:
            if list(done) == [0]:
                recording.set()
                await release.wait()
            await real(session_id, key, done, now)

        monkeypatch.setattr(store, "record_done", held)
        one, two = await _two_shares(rig, data)
        await one.send_chunk(0, 0, data[:CHUNK_SIZE])
        await asyncio.wait_for(recording.wait(), WITHIN)

        two.writer.write(_bad_chunk(0, 1, data[CHUNK_SIZE:]))
        assert await two.read(WITHIN) == {"skip": 0}
        release.set()

        assert await one.read(WITHIN) == {"ack": 0, "file": 0}
        assert await one.read(WITHIN) == {"skip": 0}


@pytest.mark.integration
@_needs_psk
async def test_a_chunk_two_streams_wrote_at_the_same_time_is_counted_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sender that sends whole files can send one chunk on two streams: it is written once,
    by whichever comes first, and the bytes are counted once."""
    entered, release = threading.Semaphore(0), threading.Event()
    real = transfer.write_chunk

    def held(path: Path, index: int, chunk: bytes) -> None:
        entered.release()
        release.wait(HELD_SECONDS)
        real(path, index, chunk)

    monkeypatch.setattr(transfer, "write_chunk", held)
    data = b"one chunk, sent twice"
    async with _guest_rig(tmp_path, {"a": data}) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        live = rig.live
        one, _ = await rig.stream()
        two, _ = await rig.stream()
        for stream in (one, two):
            await stream.send(_header(0, data))
            assert await stream.read(WITHIN) == {"have": []}
        for stream in (one, two):
            await stream.send_chunk(0, 0, data)
        assert await asyncio.to_thread(entered.acquire, True, 5)
        release.set()

        ends = set()
        for stream in (one, two):
            assert await stream.read(WITHIN) == {"ack": 0, "file": 0}
            said = await stream.read(WITHIN)
            assert isinstance(said, dict)
            ends.add(next(iter(said)))
        assert ends == {"file_done", "share_done"}
        assert live.moved_bytes == len(data)
        assert not entered.acquire(timeout=0.2), "the second copy was not written"


# --- a full disk, and a failure that repeats --------------------------------------------------------


class _WindowsDiskFull(OSError):
    """What Windows raises for a full disk: its own code beside the errno."""

    winerror = 112


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize(
    "full",
    [OSError(errno.ENOSPC, "No space left on device"), _WindowsDiskFull(0, "The disk is full")],
    ids=["errno", "winerror"],
)
async def test_a_full_disk_ends_the_swap_in_its_own_words_and_dials_no_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, full: OSError
) -> None:
    def write(path: Path, index: int, data: bytes, *rest: Any) -> None:
        raise full

    monkeypatch.setattr(transfer, "write_chunk", write)
    data = b"a small file"
    async with _guest_rig(tmp_path, {"a": data}) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        _first, number = await rig.stream()
        stream: swap.Conn | None = _first
        dials = 0

        async def answer_every_dial() -> None:
            nonlocal dials, stream
            while True:
                if stream is None:
                    stream, _ = await rig.stream(number)
                dials += 1
                with suppress(Exception):
                    await stream.send(_header(0, data))
                    await stream.read(WITHIN)
                    await stream.send_chunk(0, 0, data)
                stream = None

        host = asyncio.create_task(answer_every_dial())
        began = asyncio.get_running_loop().time()
        try:
            row = await rig.ended()
        except TimeoutError:
            seconds = asyncio.get_running_loop().time() - began
            raise AssertionError(f"{dials} dials in {seconds:.1f} s and still dialling") from None
        finally:
            host.cancel()

        assert (row.state, row.end_reason) == ("failed", swap.DISK_FULL)
        assert dials == 1, "nothing is dialled again on a full disk"
        assert "disk space" in swap.FAILED_WORDS[swap.DISK_FULL]


@pytest.mark.integration
@_needs_psk
async def test_a_stream_that_fails_the_same_way_each_time_waits_longer_and_is_cut_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A connection whose first chunk fails has moved nothing: it does not start the count of
    failures in a row again, and each dial after one waits longer than the last."""
    paused: list[float] = []

    async def sleep(seconds: float) -> None:
        paused.append(seconds)
        await asyncio.sleep(0)

    def write(path: Path, index: int, data: bytes, *rest: Any) -> None:
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(transfer, "write_chunk", write)
    data = b"a small file"
    async with _guest_rig(tmp_path, {"a": data}, sleep=sleep) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        rig.live.ladder = Ladder(streams=1, climbing=False)
        await rig.take(control)
        dials = 0

        async def answer_every_dial() -> None:
            nonlocal dials
            while True:
                stream, _ = await rig.stream(0)
                dials += 1
                with suppress(Exception):
                    await stream.send(_header(0, data))
                    await stream.read(WITHIN)
                    await stream.send_chunk(0, 0, data)

        host = asyncio.create_task(answer_every_dial())
        try:
            await _until(lambda: rig.live.cut_at or dials > 3 * REDIAL_LIMIT)
        finally:
            host.cancel()

        assert rig.live.cut_at is not None, f"{dials} dials and never cut off"
        assert dials == REDIAL_LIMIT
        assert paused == [0.5, 1.0, 2.0, 4.0]


@pytest.mark.unit
def test_the_pause_before_a_dial_again_doubles_and_stops_growing() -> None:
    assert [guest_side.redial_pause(n) for n in range(1, 8)] == [0.5, 1, 2, 4, 8, 8, 8]


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ({"refused": "version", "v": 1}, handshake.THEIRS_OLDER),
        ({"refused": "version", "v": 3}, handshake.MINE_OLDER),
        ({"v": 3, "device": "x"}, handshake.MINE_OLDER),
    ],
)
async def test_a_host_of_another_version_ends_the_guest_saying_which_side_to_update(
    tmp_path: Path, answer: dict[str, Any], reason: str
) -> None:
    async with _guest_rig(tmp_path) as rig:
        conn = await rig.conn()
        await conn.read(WITHIN)

        await conn.send(answer)

        row = await rig.ended()
        assert (row.state, row.end_reason) == ("ended", reason)
        assert row.offered_files == 0


@pytest.mark.integration
@_needs_psk
async def test_a_host_that_only_pings_is_let_go_but_never_while_this_side_decides(
    tmp_path: Path,
) -> None:
    async with _guest_rig(tmp_path, idle_seconds=0.6) as rig:
        await rig.connected()
        live = rig.live
        # The code not compared here yet: this side's person is the one being waited on.
        await asyncio.sleep(1.0)
        assert live.reason is None
        await rig.matched()
        row = await rig.ended()
        assert (row.state, row.end_reason) == ("failed", swap.LOST)


@pytest.mark.integration
@_needs_psk
async def test_a_guest_cut_off_is_not_let_go_by_the_idle_limit(tmp_path: Path) -> None:
    """Cut off, it waits for its token to run out: the idle limit is for a line that is open."""
    async with _guest_rig(tmp_path, idle_seconds=0.6) as rig:
        control = await rig.connected()
        await rig.matched()
        assert rig.pinger is not None
        rig.pinger.cancel()
        control.close()
        cut = await _cut_row(rig.sessions, rig.id)
        assert cut.live

        await asyncio.sleep(1.5)
        row = await rig.sessions.row(rig.id)
        assert row is not None and row.live and row.cut_off_at is not None
        assert rig.live.reason is None


@pytest.mark.integration
@_needs_psk
async def test_a_guest_a_swap_was_not_for_hears_only_that_its_token_was_not_taken(
    tmp_path: Path,
) -> None:
    """A swap started for another device refuses this guest after its signature: the guest ends
    as for any token not taken, with nothing joined and no code to show."""
    async with _guest_rig(tmp_path) as rig:
        conn = await rig.conn()
        joining = HostJoining(rig.host, rig.secret, {}, _HOST_SESSION)
        opening = await conn.read(WITHIN)
        assert isinstance(opening, dict)
        await conn.send(joining.answer(opening))
        assert isinstance(await conn.read(WITHIN), dict)
        await conn.send({"refused": handshake.NOT_TAKEN})
        row = await rig.ended()
        assert (row.state, row.end_reason) == ("failed", handshake.NOT_TAKEN)
        assert rig.session_key == []


@pytest.mark.integration
@_needs_psk
async def test_a_control_the_host_answers_for_another_session_ends_the_guest_as_lost(
    tmp_path: Path,
) -> None:
    async with _guest_rig(tmp_path) as rig:
        await rig.answer_joining(await rig.conn())
        control = await rig.conn()
        assert await control.read(WITHIN) == {"control": _HOST_SESSION}
        await control.send({"joined": "01HANOTHERSESSION00000001"})
        row = await rig.ended()
        assert (row.state, row.end_reason) == ("failed", swap.LOST)
        assert row.offered_files == 0


class _Opened(swap.Conn):
    """A connection that takes chunks from its first frame, as no joining connection does."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, **_: Any):
        super().__init__(reader, writer, small=False)


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize("where", ["for the host's values", "for its last frame"])
async def test_a_chunk_in_the_joining_exchange_ends_the_guest_past_the_frame_layer_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    """The frame layer refuses a chunk before the code; should it ever let one through, the
    guest's joining exchange still ends the session as lost, with nothing joined."""
    monkeypatch.setattr(guest_side, "Conn", _Opened)
    async with _guest_rig(tmp_path) as rig:
        conn = await rig.conn()
        opening = await conn.read(WITHIN)
        assert isinstance(opening, dict)
        if where == "for its last frame":
            joining = HostJoining(rig.host, rig.secret, {}, _HOST_SESSION)
            await conn.send(joining.answer(opening))
            assert isinstance(await conn.read(WITHIN), dict)
        await conn.send_chunk(0, 0, b"a chunk where a frame of words goes")
        row = await rig.ended()
        assert (row.state, row.end_reason) == ("failed", swap.LOST)
        assert rig.session_key == []


@pytest.mark.integration
@_needs_psk
async def test_a_dial_back_answered_with_a_chunk_is_failed_and_dialled_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Past the code a dial back takes chunks, so a host answering it with one instead of its
    word is a failed dial: closed, logged, and tried again, which then joins."""
    uncached_log(monkeypatch, guest_side)
    with capture_logs() as written:
        async with _guest_rig(tmp_path, retry_seconds=0.05) as rig:
            control = await rig.connected()
            await rig.matched()
            live = rig.live
            assert rig.pinger is not None
            rig.pinger.cancel()
            control.close()
            await _until(lambda: live.cut_at)

            first = await rig.conn()
            assert await first.read(WITHIN) == {"control": _HOST_SESSION, "matched": 1}
            await first.send_chunk(0, 0, b"not a word")
            await _dropped(first)

            again = await rig.conn()
            await rig.control_from(again)
            await _until(lambda: live.cut_at is None)
            rig.pinger = asyncio.create_task(_keep_pinging(again))
    failed = [one for one in written if one["event"] == "swap.rejoin_failed"]
    assert [(one["dials"], one["error"]) for one in failed] == [(1, "ProtocolError")]


@pytest.mark.integration
@_needs_psk
async def test_a_landing_cancelled_by_sift_stopping_is_finished_and_counted_neither_way(
    tmp_path: Path,
) -> None:
    """Sift stopping cancels every task, a landing's too: the file and its lines are still filed
    whole, and the landing ends cancelled, the file counted neither added nor failed."""
    landing = asyncio.Event()
    let_on = asyncio.Event()
    added: list[str] = []

    async def slow(session: Any, received: Any, *, ctx: Any) -> None:
        landing.set()
        await let_on.wait()
        added.append(received.key)

    data = b"a small file"
    async with _guest_rig(tmp_path, {"a": data}, land=slow) as rig:
        control = await rig.connected()
        await rig.offer_to(control)
        await rig.take(control)
        live = rig.live
        stream, _ = await rig.stream()
        await _send_whole(stream, 0, data)
        await asyncio.wait_for(landing.wait(), WITHIN)
        (task,) = live.landing_tasks
        task.cancel()
        await asyncio.sleep(0)
        let_on.set()
        await asyncio.wait({task}, timeout=EVENTUALLY_SECONDS)
        assert task.cancelled()
        assert added == ["a"]
        assert 0 not in live.done_files and 0 not in live.failed_files
        assert not rig.staged("a").exists()
