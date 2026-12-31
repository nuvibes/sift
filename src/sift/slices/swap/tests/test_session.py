# SPDX-License-Identifier: AGPL-3.0-or-later
"""A swap session, on loopback: the frames, the hello and the code, one use, the watchdog, the
stream ladder, and a whole session with a dropped stream and a bad chunk.

Nothing leaves this machine. The host's "tunnel" is a fake that hands back a public-looking
address nobody dials; the guest's tunnel is a CONNECT proxy on loopback that sends every
connection to the host's listener whatever address the token names.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import time
from collections import Counter
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from blake3 import blake3
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import sift.slices.swap.schema
import sift.slices.workbench.schema  # noqa: F401 (the ledger a swap's start and end go on)
from sift.kernel.db import Database
from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.secret_store import SecretStore
from sift.slices.swap import frames, handshake, lock, transfer
from sift.slices.swap import session as swap
from sift.slices.swap import token as token_module
from sift.slices.swap.device import Device, device_id_of, public_bytes
from sift.slices.swap.frames import encode_chunk, encode_json
from sift.slices.swap.handshake import GuestJoining, HostJoining, Joined
from sift.slices.swap.models import Chosen, Diff, Offer, OfferedFile, OfferScreen
from sift.slices.swap.session import (
    Chunk,
    Conn,
    Ladder,
    ProtocolError,
    SwapSessions,
    Taken,
    Watchdog,
)
from sift.slices.swap.store import SessionRow, SessionStore
from sift.slices.swap.token import parse
from sift.slices.swap.transfer import CHUNK_SIZE, Prepared
from sift.testing.eventually import EVENTUALLY_SECONDS

_MASTER = b"\x07" * 32
_ADDRESS, _PORT = "8.8.4.4", 40000


def _device() -> Device:
    key = Ed25519PrivateKey.generate()
    return Device(device_id_of(public_bytes(key.public_key())), key)


async def _joined_by_hand(
    port: int, secret: bytes, me: Device | None = None, **says: int
) -> Joined:
    """The joining exchange written by hand, a guest's side, on a connection of its own."""
    joining = GuestJoining(me or _device(), secret, says)
    conn = Conn(*await lock.dial("127.0.0.1", port, None, lock.client_context(secret)))
    try:
        await conn.send(joining.opening())
        answer = await conn.read(WITHIN)
        assert isinstance(answer, dict), answer
        await conn.send(joining.reveal(answer))
        final = await conn.read(WITHIN)
        assert isinstance(final, dict), final
        return joining.finish(final)
    finally:
        conn.close()


async def _session_conn(port: int, joined: Joined) -> Conn:
    """A connection locked by the session's key, as every one after the joining is."""
    context = lock.client_context(joined.key, lock.SESSION)
    return Conn(*await lock.dial("127.0.0.1", port, None, context))


async def _join_host(
    port: int, secret: bytes, me: Device | None = None, **says: int
) -> tuple[Conn, Joined]:
    """A guest written by hand joined to a real host: the joining exchange, then the control."""
    joined = await _joined_by_hand(port, secret, me, **says)
    control = await _session_conn(port, joined)
    await control.send({"control": joined.peer.session})
    assert await control.read(WITHIN) == {"joined": joined.peer.session}
    return control, joined


# --- frames, the hello, the code ---------------------------------------------------------------


class _Pipe:
    """A reader fed with whatever frames a test hands it."""

    def __init__(self, *frames: bytes) -> None:
        self.reader = asyncio.StreamReader()
        for frame in frames:
            self.reader.feed_data(frame)
        self.reader.feed_eof()


@pytest.mark.unit
async def test_frames_come_back_as_they_went() -> None:
    big = {"offer": {"files": [{"key": f"k{n}", "note": "x" * 50} for n in range(40_000)]}}
    frames = encode_json(big)
    assert len(frames) > 1, "a message past one frame's cap travels in parts"
    data = b"\x00\x01" * 1000
    pipe = _Pipe(*encode_json({"ping": 1}), *frames, encode_chunk(3, 7, data))
    conn = Conn(pipe.reader, None)  # type: ignore[arg-type]
    assert await conn.read() == {"ping": 1}
    assert await conn.read() == big
    chunk = await conn.read()
    assert isinstance(chunk, Chunk)
    assert (chunk.file, chunk.index, chunk.data) == (3, 7, data)
    assert chunk.digest == transfer.chunk_digest(data)


@pytest.mark.unit
async def test_a_frame_of_no_kind_or_past_the_cap_is_refused() -> None:
    for body in (b"[1]", b"\x05abc", b"{not json"):
        conn = Conn(_Pipe(len(body).to_bytes(4, "big") + body).reader, None)  # type: ignore[arg-type]
        with pytest.raises(ProtocolError):
            await conn.read()
    huge = (frames.JSON_CAP + 1).to_bytes(4, "big") + b"{" + b" " * frames.JSON_CAP
    with pytest.raises(ProtocolError):
        await Conn(_Pipe(huge).reader, None).read()  # type: ignore[arg-type]


@pytest.mark.unit
def test_the_watchdog_bites_at_ten_seconds() -> None:
    now = [100.0]
    dog = Watchdog(clock=lambda: now[0])
    assert dog.seconds == 10.0
    now[0] += 9.9
    assert not dog.silent()
    dog.heard()
    now[0] += 9.9
    assert not dog.silent()
    now[0] += 0.1
    assert dog.silent()


@pytest.mark.unit
def test_a_side_landing_keeps_the_session_alive_only_up_to_its_own_ceiling() -> None:
    """Pings are no work; `busy` is, up to `busy_most` past the last frame that moved something;
    a frame that moves something starts the count again. Busy says nothing of silence."""
    now = [0.0]
    dog = Watchdog(clock=lambda: now[0], busy_most=100.0)
    now[0] = 50.0
    dog.pinged()
    assert dog.idle(50.0), "a ping is no work"
    dog.busy()
    assert not dog.idle(1.0)
    now[0] = 50.5
    assert dog.idle(0.5)
    for at in (90.0, 140.0):
        now[0] = at
        dog.busy()
    # Busy at 140 counts only up to 100 past the last that moved (0): idle since 100.
    assert dog.idle(40.0) and not dog.idle(40.1)
    assert dog.silent(), "busy alone is not heard"
    dog.heard()
    now[0] = 145.0
    dog.busy()
    assert not dog.idle(0.5) and not dog.silent()


@pytest.mark.unit
async def test_a_side_says_busy_while_it_lands_and_the_other_counts_it() -> None:
    """The ping says busy while this side has every file and is landing them; heard, a busy
    is a ping that counts as work."""
    from sift.slices.swap.live import _Live

    receiving = SimpleNamespace(all_resolved=asyncio.get_running_loop().create_future())
    receiving.said_done = False
    fake = SimpleNamespace(receiving_half=lambda: receiving)
    assert not _Live.landing_now(fake)  # type: ignore[arg-type]
    receiving.all_resolved.set_result(None)
    assert _Live.landing_now(fake)  # type: ignore[arg-type]
    receiving.said_done = True
    assert not _Live.landing_now(fake)  # type: ignore[arg-type]
    assert not _Live.landing_now(SimpleNamespace(receiving_half=lambda: None))  # type: ignore[arg-type]

    sent: list[dict[str, int]] = []
    busy = [True]
    two = asyncio.Event()

    async def send(frame: dict[str, int]) -> None:
        sent.append(frame)
        busy[0] = False
        if len(sent) >= 2:
            two.set()

    pinger = SimpleNamespace(owner=SimpleNamespace(ping_seconds=0.001), landing_now=lambda: busy[0])
    pinger.ping_frame = lambda: _Live.ping_frame(pinger)
    pinger.receiving_half = lambda: None
    task = asyncio.create_task(_Live.ping(pinger, SimpleNamespace(send=send)))  # type: ignore[arg-type]
    await asyncio.wait_for(two.wait(), EVENTUALLY_SECONDS)
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    assert sent[:2] == [{"busy": 1, "last": 1}, {"ping": 1, "last": 1}]

    said = iter([{"busy": 1}, {"ping": 1}])
    calls: list[str] = []
    dog = SimpleNamespace(
        pinged=lambda: calls.append("pinged"),
        busy=lambda: calls.append("busy"),
        heard=lambda: calls.append("heard"),
    )

    async def read() -> dict[str, int]:
        try:
            return next(said)
        except StopIteration:
            raise frames.ProtocolError("done") from None

    async def end(*_args: object, **_kwargs: object) -> None:
        calls.append("end")

    words = SimpleNamespace(known=False)
    listener = SimpleNamespace(watchdog=dog, end=end, heard_added=lambda _said: None, words=words)
    listener._heard_ping = lambda frame: _Live._heard_ping(listener, frame)  # type: ignore[arg-type]
    await _Live.listen(listener, SimpleNamespace(read=read))  # type: ignore[arg-type]
    assert calls == ["pinged", "busy", "pinged", "end"]


@pytest.mark.unit
async def test_a_receiving_side_says_how_many_it_has_added_and_the_sender_keeps_it() -> None:
    """Every ping from a side that receives carries its count of files added; the sending side
    keeps the highest count it heard within what was wanted, and passes over anything else."""
    from sift.slices.swap.live import _Live

    receiving = SimpleNamespace(diff=object(), done_files={0, 1, 2})
    side = SimpleNamespace(landing_now=lambda: False, receiving_half=lambda: receiving)
    assert _Live.ping_frame(side) == {"ping": 1, "last": 1, "added": 3}
    receiving.diff = None
    assert _Live.ping_frame(side) == {"ping": 1, "last": 1}
    side.receiving_half = lambda: None
    assert _Live.ping_frame(side) == {"ping": 1, "last": 1}

    sending = SimpleNamespace(wanted=["a", "b", "c", "d"], peer_added=None)
    told = SimpleNamespace(sending_half=lambda: sending)
    for said in ("3", True, -1, 5, None, 2.0):
        _Live.heard_added(told, said)
        assert sending.peer_added is None, said
    _Live.heard_added(told, 2)
    _Live.heard_added(told, 1)
    assert sending.peer_added == 2
    _Live.heard_added(told, 4)
    assert sending.peer_added == 4
    _Live.heard_added(SimpleNamespace(sending_half=lambda: None), 1)


@pytest.mark.unit
async def test_this_sides_own_landing_is_work_and_never_its_idle() -> None:
    """A side landing a large swap waits on nobody's frames: its own landing counts as work, so
    its idle limit is not spent while it lands."""
    from sift.slices.swap.live import _Live

    now = [0.0]
    ended: list[str] = []
    landing = [True]

    async def end(reason: str, **_kwargs: object) -> None:
        ended.append(reason)

    side = SimpleNamespace(
        armed=False,
        cut_at=None,
        watchdog=Watchdog(seconds=0.4, clock=lambda: now[0]),
        landing_now=lambda: landing[0],
        waiting_on_them=lambda: True,
        owner=SimpleNamespace(idle_seconds=5.0),
        short_id="S",
        end=end,
    )
    task = asyncio.create_task(_Live.watch(side))  # type: ignore[arg-type]
    for _ in range(4):
        now[0] += 3.0
        await asyncio.sleep(0.12)
    assert ended == [], "twelve seconds of landing, idle limit five"
    landing[0] = False
    now[0] += 6.0
    await asyncio.wait_for(task, EVENTUALLY_SECONDS)
    assert ended == [swap.LOST]


@pytest.mark.unit
def test_a_swap_cut_off_waits_a_day_from_the_cut_under_a_ceiling_from_its_start() -> None:
    day, start = handshake.REJOIN_SECONDS, 1_800_000_000
    until = handshake.rejoin_until
    token_end = start + token_module.LIFETIME_SECONDS
    # Nobody joined yet: the token still opens the joining, and its end is never moved.
    assert (
        until(joined=False, started_at=start, cut_at=start + 9, token_expires=token_end)
        == token_end
    )
    # Joined and cut in its twenty-third hour: a day from the cut, not an hour.
    late = start + 23 * 3600
    assert until(joined=True, started_at=start, cut_at=late, token_expires=token_end) == late + day
    # Cut on its seventh day: the ceiling, which no cut moves.
    last = start + 7 * day - 60
    assert (
        until(joined=True, started_at=start, cut_at=last, token_expires=token_end)
        == start + 7 * day
    )
    assert day == token_module.LIFETIME_SECONDS
    # The Swaps page reads the same from a row: nobody joined while it is `waiting`.
    from sift.slices.swap.router import _rejoin_until

    assert _rejoin_until("waiting", start, start + 9, token_end) == token_end
    assert _rejoin_until("transferring", start, late, token_end) == late + day
    assert _rejoin_until("transferring", start, None, token_end) is None
    assert _rejoin_until("transferring", start, late, None) is None
    assert handshake.REJOIN_CEILING_SECONDS == swap.MANIFEST_KEPT_SECONDS


@pytest.mark.unit
async def test_a_cut_off_swap_waits_for_its_token_and_never_for_the_idle_limit() -> None:
    """Nothing moves while a swap is cut off, so the idle limit would end it an hour in, while the
    screen says the other person can rejoin until the token runs out."""
    from sift.slices.swap.live import _Live

    now = [0.0]
    ended: list[str] = []

    async def end(reason: str, **_kwargs: object) -> None:
        ended.append(reason)

    dog = Watchdog(seconds=0.4, clock=lambda: now[0])
    side = SimpleNamespace(
        armed=False,
        cut_at=100,
        watchdog=dog,
        landing_now=lambda: False,
        waiting_on_them=lambda: True,
        owner=SimpleNamespace(idle_seconds=5.0),
        short_id="S",
        end=end,
    )
    task = asyncio.create_task(_Live.watch(side))  # type: ignore[arg-type]
    for _ in range(4):
        now[0] += 30.0
        await asyncio.sleep(0.12)
    assert ended == [], "two minutes cut off, idle limit five seconds"
    # Joined again: the limit counts from there, as `resume` hears the other side.
    dog.heard()
    side.cut_at = None
    now[0] += 4.0
    await asyncio.sleep(0.25)
    assert ended == []
    now[0] += 2.0
    await asyncio.wait_for(task, EVENTUALLY_SECONDS)
    assert ended == [swap.LOST]


@pytest.mark.unit
def test_the_streams_start_at_eight_climb_while_the_rate_holds_and_stop_at_sixteen() -> None:
    ladder = Ladder()
    assert ladder.streams == 8
    assert ladder.window(10.0) == 8  # the first window has nothing to compare with
    rising = [ladder.window(rate) for rate in range(20, 20 + 10 * 26, 10)]
    assert rising[:3] == [9, 10, 11] and rising[7:] == [16] * 19
    assert not ladder.climbing


@pytest.mark.unit
def test_a_rise_at_sixteen_streams_adds_none_and_the_climb_stops_again() -> None:
    """A line that gives more after the climb ended starts it again, but never past the cap."""
    ladder = Ladder(streams=16, climbing=False, best=100.0)
    assert ladder.window(200.0) == 16
    assert not ladder.climbing
    assert ladder.best == 200.0


# --- fakes for a session on loopback -------------------------------------------------------------


@dataclass(frozen=True)
class _Hosted:
    public_ipv4: str
    external_port: int


class _Hoster:
    def __init__(self) -> None:
        self.target: int | None = None
        self.stopped: list[str] = []
        self.on_moved: Any = None
        self.on_lost: Any = None
        #: The public port each hosting asked the provider for; 0 is any.
        self.preferred: list[int] = []

    async def host_on(
        self,
        tunnel_id: str,
        *,
        target_port: int,
        master_key: bytes,
        on_moved: Any = None,
        on_lost: Any = None,
        prefer_port: int = 0,
    ) -> _Hosted:
        self.target = target_port
        self.preferred.append(prefer_port)
        self.on_moved = on_moved
        self.on_lost = on_lost
        return _Hosted(_ADDRESS, _PORT)

    async def stop_hosting(self, tunnel_id: str) -> None:
        self.stopped.append(tunnel_id)


class _Proxy:
    """The guest's tunnel, on loopback: every CONNECT goes to the host's listener."""

    def __init__(self, hoster: _Hoster) -> None:
        self.hoster = hoster
        self.targets: list[bytes] = []
        self.server: asyncio.Server | None = None
        self.url = ""

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}"

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except asyncio.IncompleteReadError:
            # A dial dropped before it named its target (a cut, or a session ending while one of
            # its streams was still being opened): a tunnel closes it and carries nothing.
            writer.close()
            return
        self.targets.append(head.split(b"\r\n", 1)[0])
        assert self.hoster.target is not None
        up_reader, up_writer = await asyncio.open_connection("127.0.0.1", self.hoster.target)
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()

        async def pump(source: asyncio.StreamReader, sink: asyncio.StreamWriter) -> None:
            with suppress(Exception):
                while data := await source.read(1 << 16):
                    sink.write(data)
                    await sink.drain()
            with suppress(Exception):
                sink.close()

        await asyncio.gather(pump(reader, up_writer), pump(up_reader, writer))


class _Egress:
    def __init__(self, url: str | None) -> None:
        self.url = url

    @asynccontextmanager
    async def through(self, route: str | None) -> AsyncIterator[str | None]:
        yield self.url


class _Jobs:
    def __init__(self) -> None:
        self.queued: list[tuple[str, dict[str, Any], dict[str, Any]]] = []

    async def enqueue(self, job_type: str, payload: Any = None, **options: Any) -> str:
        self.queued.append((job_type, dict(payload or {}), options))
        return f"job-{len(self.queued)}"


class _Context:
    """The part of a job's context a session reads."""

    def __init__(self, session_id: str, workspace: Path) -> None:
        self.payload = {"session_id": session_id}
        self._workspace = workspace
        self.notes: list[str] = []
        self.progress: list[float] = []

    def require_str(self, key: str, message: str) -> str:
        value = self.payload.get(key)
        if not value:
            raise ValueError(message)
        return value

    async def master_key(self) -> bytes:
        return _MASTER

    @property
    def workspace(self) -> Path:
        self._workspace.mkdir(parents=True, exist_ok=True)
        return self._workspace

    async def report_progress(self, fraction: float) -> None:
        self.progress.append(fraction)

    async def set_note(self, note: str) -> None:
        self.notes.append(note)


async def _copy_prepare(source: Path, workdir: Path) -> Prepared:
    """The strip stands aside here (it is proven in test_transfer.py), so the bytes are known."""

    def run() -> Prepared:
        workdir.mkdir(parents=True, exist_ok=True)
        target = workdir / (source.name + ".strip")
        shutil.copyfile(source, target)
        return Prepared(target, target.stat().st_size, transfer.digest_file(target))

    return await asyncio.to_thread(run)


async def _read_route() -> str:
    return "tunnel-guest"


#: The two people the tests press as. Real rows, because the session's start and end go on the
#: ledger under the user who pressed, and that column is a foreign key the database enforces.
VIEWER = "viewer"
ADMIN = "admin"


async def _database(path: Path) -> Database:
    database = Database(path)
    await database.connect()
    await database.initialize_schema()
    for user_id in (VIEWER, ADMIN):
        await database.execute(
            "INSERT INTO users (id, username, password_hash, role, created_at)"
            " VALUES (?, ?, 'not-a-hash', 'admin', 1)",
            (user_id, user_id),
        )
    return database


def _sessions(database: Database, root: Path, **kwargs: Any) -> SwapSessions:
    defaults: dict[str, Any] = {
        "jobs": _Jobs(),
        "hoster": _Hoster(),
        "egress": _Egress(None),
        "read_route": _read_route,
        "staging": root / "staging",
        "prepare": _copy_prepare,
        "watchdog_seconds": 2.0,
        "ping_seconds": 0.2,
        "rate_window": 0.5,
        "hello_wait": 5.0,
    }
    defaults.update(kwargs)
    if "retry_seconds" in defaults:
        # A rig that shortens the retry shortens the waits counted from a cut with it.
        retry = defaults["retry_seconds"]
        defaults.setdefault("rehost_after", 6 * retry)
        defaults.setdefault("rejoin_after", 8 * retry)
        defaults.setdefault("redial_gap_most", retry)
    return SwapSessions(SessionStore(database), SecretStore(database), **defaults)


#: How long a rig waits for one frame: milliseconds here, and a loaded runner's share.
WITHIN = 15.0


async def _until(check: Callable[[], object], seconds: float = EVENTUALLY_SECONDS) -> None:
    loop = asyncio.get_running_loop()
    began = loop.time()
    while not check():
        if loop.time() - began > seconds:
            raise AssertionError("waited too long")
        await asyncio.sleep(0.02)


async def _start_host(host: SwapSessions) -> swap.Started:
    return await host.start(
        viewer=SimpleNamespace(id="viewer"),  # type: ignore[arg-type]
        chosen=[Chosen(kind="person", id="p1")],
        tunnel_id="tunnel-host",
        share_boxes=True,
        master_key=_MASTER,
    )


async def _read_until(conn: Conn, key: str) -> dict[str, Any]:
    while True:
        frame = await conn.read(WITHIN)
        assert isinstance(frame, dict)
        if key in frame:
            return frame


# --- the host against a guest written by hand --------------------------------------------------


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
async def test_one_hello_one_code_and_they_dont_match_ends_it(tmp_path: Path) -> None:
    database = await _database(tmp_path / "host.sqlite3")
    hoster = _Hoster()
    host = _sessions(database, tmp_path, hoster=hoster)
    try:
        started = await _start_host(host)
        assert started.token.address == _ADDRESS and started.token.port == _PORT
        # The provider moves the port before anybody joins: the token is made again for it, with
        # the same secret and the same expiry, and the screen answers the new one.
        await hoster.on_moved(_Hosted(_ADDRESS, _PORT + 1))
        remade = host.facts(started.session_id)
        assert remade is not None and remade.token is not None
        assert remade.token != started.token.text
        again_token = parse(remade.token, host.now())
        assert again_token.port == _PORT + 1 and again_token.secret == started.token.secret
        assert again_token.expires == started.token.expires
        task = asyncio.create_task(host.run(_Context(started.session_id, tmp_path / "ws")))  # type: ignore[arg-type]
        assert hoster.target is not None
        secret = started.token.secret

        me = _device()
        conn, joined = await _join_host(hoster.target, secret, me)
        assert joined.peer.device == started.token.host_device
        mine = joined.code
        await _until(
            lambda: (
                (
                    host.facts(started.session_id)
                    or swap.LiveFacts(None, None, 0, 0, None, None, 0)
                ).code
            )
        )
        facts = host.facts(started.session_id)
        assert facts is not None
        assert facts.code == mine
        assert facts.token is None, "the token is not answered once somebody has joined"
        row = await host.row(started.session_id)
        assert row is not None and (row.state, row.peer_device) == ("connected", me.id)

        # ONE USE: the token's secret opens nothing once the two have joined, for anybody.
        with pytest.raises(lock.LockFailed):
            await lock.dial("127.0.0.1", hoster.target, None, lock.client_context(secret))

        await host.answer_code(started.session_id, False)
        assert (await _read_until(conn, "end"))["end"] == "refused"
        await asyncio.wait_for(task, EVENTUALLY_SECONDS)
        row = await host.row(started.session_id)
        assert row is not None and (row.state, row.end_reason) == ("ended", "refused")
        assert hoster.stopped == ["tunnel-host"]
        assert host.live(started.session_id) is None
        conn.close()
    finally:
        await database.close()


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
async def test_a_silent_guest_cuts_the_session_off_for_a_day_from_the_cut(
    tmp_path: Path,
) -> None:
    """Silence is a tunnel dropping, not anybody's End: the session is cut off, keeps its step,
    its listener and its hosting, and ends as lost only a day after the cut."""
    database = await _database(tmp_path / "host.sqlite3")
    hoster = _Hoster()
    clock = [time.time()]
    host = _sessions(
        database,
        tmp_path,
        hoster=hoster,
        watchdog_seconds=0.6,
        ping_seconds=0.1,
        retry_seconds=0.1,
        now=lambda: clock[0],
    )
    task: asyncio.Task[object] | None = None
    try:
        started = await _start_host(host)
        context = _Context(started.session_id, tmp_path / "ws")
        task = asyncio.create_task(host.run(context))  # type: ignore[arg-type]
        assert hoster.target is not None
        secret = started.token.secret
        conn, _joined = await _join_host(hoster.target, secret)
        # Its twenty-third hour, so a day from the cut is well past the token.
        clock[0] += 23 * 3600
        loop = asyncio.get_running_loop()
        began = loop.time()
        # And now nothing: no ping, no answer, the connection left open.
        await _until(lambda: (live := host.live(started.session_id)) and live.cut_at)
        # Not before the watchdog's silence; nothing else can cut it, so no later bound.
        assert loop.time() - began >= 0.5
        # The cut is decided in memory first and written after, and the note is said once the row
        # holds it: the row is read after the note, never between the two.
        await _until(lambda: swap.CUT_OFF_NOTE in context.notes)
        row = await host.row(started.session_id)
        assert row is not None and row.live and row.state == "connected"
        assert row.cut_off_at is not None
        assert not task.done(), "a session cut off waits to be joined again"
        assert hoster.stopped == [], "the listener and the hosting stay for them to come back"
        assert context.notes[-1] == swap.CUT_OFF_NOTE

        # Joined, it waits a day from the cut, whatever is left of the token.
        clock[0] = started.token.expires + 1
        await asyncio.sleep(0.4)
        assert not task.done()
        clock[0] = row.cut_off_at + handshake.REJOIN_SECONDS + 1
        await asyncio.wait_for(task, EVENTUALLY_SECONDS)
        row = await host.row(started.session_id)
        assert row is not None and (row.state, row.end_reason) == ("failed", "lost")
        assert hoster.stopped == ["tunnel-host"]
        conn.close()
    finally:
        # A session still running when an assertion above fails ends by writing its row, so it is
        # ended here while the database is still open.
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await database.close()


@pytest.mark.integration
async def test_a_restart_ends_what_it_interrupted(tmp_path: Path) -> None:
    database = await _database(tmp_path / "host.sqlite3")
    host = _sessions(database, tmp_path)
    try:
        await host.store.create(
            "01HRESTARTED0000000000001", role="guest", started_at=1, started_by=VIEWER
        )
        await host.store.create(
            "01HRESTARTED0000000000002", role="host", started_at=1, started_by=VIEWER
        )
        await host.store.end("01HRESTARTED0000000000002", state="done", reason="done", now=2)
        assert await host.settle_after_restart() == ["01HRESTARTED0000000000001"]
        row = await host.row("01HRESTARTED0000000000001")
        assert row is not None and (row.state, row.end_reason) == ("failed", "lost")
        done = await host.row("01HRESTARTED0000000000002")
        assert done is not None and done.state == "done"
    finally:
        await database.close()


# --- a whole session -------------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
async def test_a_whole_swap_with_a_dropped_stream_and_a_bad_chunk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources = tmp_path / "library"
    sources.mkdir()
    first = os.urandom(CHUNK_SIZE * 2 + CHUNK_SIZE // 2)
    second = os.urandom(CHUNK_SIZE + 1000)
    (sources / "a.bin").write_bytes(first)
    (sources / "b.bin").write_bytes(second)
    offer = Offer(
        files=[
            OfferedFile(
                key="key-a", size=len(first), identity="id-a", kind="video", title="clip 1 of 2"
            ),
            OfferedFile(
                key="key-b", size=len(second), identity="id-b", kind="video", title="clip 2 of 2"
            ),
        ]
    )

    models_heard: list[str | None] = []

    async def make_offer(
        viewer: object, chosen: object, share_boxes: bool, peer_model: str | None = None
    ) -> Offer:
        models_heard.append(peer_model)
        return offer

    async def path_of(viewer: object, key: str) -> Path:
        return sources / {"key-a": "a.bin", "key-b": "b.bin"}[key]

    async def assess(arrived: Offer, _device: str) -> tuple[OfferScreen, Callable[[Taken], Diff]]:
        assert arrived == offer
        return OfferScreen(layout="rows"), lambda taken: Diff(
            wanted=[one.key for one in arrived.files], people={}
        )

    landed: dict[str, bytes] = {}
    fingerprints_landed: list[Any] = []

    async def land(session: Any, received: Any, *, ctx: Any) -> None:
        assert received.key in session.wanted
        landed[received.key] = await asyncio.to_thread(received.staged.read_bytes)

    async def land_fingerprints(session: Any, arrived: Offer, **asked: Any) -> None:
        fingerprints_landed.append((arrived, asked))

    async def face_model() -> str:
        return "model-b"

    # THE FAULTS. The first chunk 1 of the first file is never written (the stream carrying it
    # drops), and the first chunk 0 of the second arrives with a byte changed under its digest.
    sent: Counter[tuple[int, int]] = Counter()
    original = frames.encode_chunk

    def faulty(file_index: int, chunk_index: int, data: bytes) -> bytes:
        sent[(file_index, chunk_index)] += 1
        if (file_index, chunk_index) == (0, 1) and sent[(0, 1)] == 1:
            raise ConnectionResetError("dropped")
        frame = original(file_index, chunk_index, data)
        if (file_index, chunk_index) == (1, 0) and sent[(1, 0)] == 1:
            frame = frame[:-1] + bytes([frame[-1] ^ 0xFF])
        return frame

    monkeypatch.setattr(frames, "encode_chunk", faulty)

    host_db = await _database(tmp_path / "host.sqlite3")
    guest_db = await _database(tmp_path / "guest.sqlite3")
    hoster = _Hoster()
    proxy = _Proxy(hoster)
    await proxy.start()
    host = _sessions(host_db, tmp_path / "h", hoster=hoster, make_offer=make_offer, path_of=path_of)
    guest = _sessions(
        guest_db,
        tmp_path / "g",
        egress=_Egress(proxy.url),
        assess=assess,
        land=land,
        land_fingerprints=land_fingerprints,
        face_model=face_model,
    )
    try:
        started = await _start_host(host)
        joined = await guest.join(
            viewer_id="viewer",
            token_text=started.token.text,
            dest_folder_id="folder",
            master_key=_MASTER,
        )
        host_task = asyncio.create_task(host.run(_Context(started.session_id, tmp_path / "hw")))  # type: ignore[arg-type]
        guest_context = _Context(joined, tmp_path / "gw")
        guest_task = asyncio.create_task(guest.run(guest_context))  # type: ignore[arg-type]

        def codes() -> tuple[str | None, str | None]:
            one, two = host.facts(started.session_id), guest.facts(joined)
            return (one.code if one else None, two.code if two else None)

        await _until(lambda: all(codes()))
        assert codes()[0] == codes()[1]
        await host.answer_code(started.session_id, True)
        await guest.answer_code(joined, True)
        await _until(
            lambda: (guest.facts(joined) or swap.LiveFacts(None, None, 0, 0, None, None, 0)).screen
        )
        await guest.take(joined, Taken())
        await asyncio.wait_for(asyncio.gather(host_task, guest_task), 30)

        assert landed == {"key-a": first, "key-b": second}
        # The guest's hello named its face model and the host's offer was made knowing it; the
        # people offered for their facial fingerprints alone were landed once, before the files.
        assert models_heard == ["model-b"]
        assert [(one[0], set(one[1]["skipped"])) for one in fingerprints_landed] == [(offer, set())]
        # Resumed from the manifest: chunk 0 of the first file went once, the dropped chunk twice.
        assert sent[(0, 0)] == 1 and sent[(0, 1)] == 2 and sent[(0, 2)] == 1
        # The bad chunk was asked for again, once.
        assert sent[(1, 0)] == 2 and sent[(1, 1)] == 1
        host_row, guest_row = await host.row(started.session_id), await guest.row(joined)
        assert host_row is not None and guest_row is not None
        assert (host_row.state, host_row.end_reason) == ("done", "done")
        assert (guest_row.state, guest_row.end_reason) == ("done", "done")
        assert (host_row.offered_files, host_row.wanted_files, host_row.sent_files) == (2, 2, 2)
        assert host_row.sent_bytes == guest_row.sent_bytes == len(first) + len(second)
        assert guest_row.peer_device == started.token.host_device
        # Waiting for them until the other side is there, then who it is with.
        assert guest_context.notes == [
            swap.WAITING_NOTE,
            f"Swap with device {started.token.host_device}",
        ]
        assert hoster.stopped == ["tunnel-host"]
        # Every CONNECT named the token's address; no manifest is left behind a finished file.
        assert set(proxy.targets) == {f"CONNECT {_ADDRESS}:{_PORT} HTTP/1.1".encode()}
        assert await guest.store.manifest(joined, "key-a") is None
    finally:
        if proxy.server is not None:
            proxy.server.close()
        await host_db.close()
        await guest_db.close()


@pytest.mark.unit
def test_every_reason_a_session_ends_with_has_a_state_and_words() -> None:
    """A reason the session writes is a word History has a sentence for, and a state the row can
    end in: the stranger answering a token included, which is not a refusal (no code was ever
    compared) and says so."""
    from sift.kernel.access.sentences import SWAP_ENDED
    from sift.slices.swap.session import _STATE_OF, REASONS, WRONG_DEVICE

    assert set(REASONS) == set(_STATE_OF)
    assert set(REASONS) <= set(SWAP_ENDED)
    assert WRONG_DEVICE in REASONS and _STATE_OF[WRONG_DEVICE] == "ended"
    assert "different device" in SWAP_ENDED[WRONG_DEVICE]


# --- the frames a peer may not send ------------------------------------------------------------


def _frame(body: bytes) -> bytes:
    return len(body).to_bytes(4, "big") + body


def _json_frame(value: object) -> bytes:
    import json

    return _frame(json.dumps(value).encode())


@pytest.mark.unit
def test_this_side_refuses_to_send_what_it_could_not_read_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(frames, "MESSAGE_CAP", 2 * frames.JSON_CAP)
    with pytest.raises(ValueError, match="too long"):
        encode_json({"text": "x" * (3 * frames.JSON_CAP)})
    with pytest.raises(ValueError, match="2\\*\\*56"):
        encode_chunk(1 << 56, 0, b"x")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("frames", "words"),
    [
        ((_frame(b""),), "an empty frame"),
        ((_frame(b"\x00" + bytes(3)),), "a chunk frame of the wrong size"),
        (((frames.JSON_CAP + transfer.CHUNK_SIZE + 64).to_bytes(4, "big"),), "past every cap"),
        ((_json_frame({"part": 0, "of": 1, "text": "{}"}),), "with no count"),
        (
            (
                _json_frame({"part": 0, "of": 2, "text": "{ab "}),
                _json_frame({"part": 2, "of": 2, "text": "}"}),
            ),
            "out of order",
        ),
        ((_json_frame({"part": 0, "of": 2, "text": 5}),), "with no text"),
        (
            (_json_frame({"part": 0, "of": 2, "text": "{ab "}), encode_chunk(0, 0, b"x")),
            "a chunk inside a message",
        ),
        (
            (
                _json_frame({"part": 0, "of": 2, "text": "{not"}),
                _json_frame({"part": 1, "of": 2, "text": " js"}),
            ),
            "isn't JSON",
        ),
        (
            (
                _json_frame({"part": 0, "of": 2, "text": "[1, "}),
                _json_frame({"part": 1, "of": 2, "text": "2]"}),
            ),
            "isn't an object",
        ),
        # A part short of full but the last, or a last part longer than one, is refused: so a
        # message comes in as few parts as it can, and many tiny parts cost nothing to refuse.
        (
            (
                _json_frame({"part": 0, "of": 3, "text": "{a"}),
                _json_frame({"part": 1, "of": 3, "text": "bcd "}),
            ),
            "part of the wrong length",
        ),
        (
            (
                _json_frame({"part": 0, "of": 2, "text": "{ab "}),
                _json_frame({"part": 1, "of": 2, "text": "cd}  "}),
            ),
            "last part of the wrong length",
        ),
        # Nested past what Python reads is a lie, never a crash.
        (
            (
                _json_frame({"part": 0, "of": 2, "text": "[[[["}),
                _json_frame({"part": 1, "of": 2, "text": "[" * 4}),
            ),
            "isn't JSON",
        ),
    ],
)
async def test_a_frame_a_peer_may_not_send_is_refused(
    frames: tuple[bytes, ...], words: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys.modules["sift.slices.swap.frames"], "PART_TEXT", 4)
    conn = Conn(_Pipe(*frames).reader, None)  # type: ignore[arg-type]
    with pytest.raises(ProtocolError, match=words):
        await conn.read()


@pytest.mark.unit
async def test_a_message_in_parts_past_the_cap_is_refused_before_it_is_joined(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(frames, "MESSAGE_CAP", 10_000)
    monkeypatch.setattr(frames, "PART_TEXT", 4_000)
    part = "x" * 4_000
    # Three full parts are more than the cap can hold: refused on the first, before any other
    # is read.
    conn = Conn(
        _Pipe(_json_frame({"part": 0, "of": 4, "text": part})).reader,
        None,  # type: ignore[arg-type]
    )
    with pytest.raises(ProtocolError, match="past the cap"):
        await conn.read()
    joined = Conn(
        _Pipe(
            _json_frame({"part": 0, "of": 3, "text": '{"a":"' + "x" * 3_994}),
            _json_frame({"part": 1, "of": 3, "text": part}),
            _json_frame({"part": 2, "of": 3, "text": '"}'}),
        ).reader,
        None,  # type: ignore[arg-type]
    )
    assert await joined.read() == {"a": "x" * 7_994}


@pytest.mark.unit
async def test_many_small_parts_are_refused_on_the_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """The cost a peer can make: forty thousand tiny parts were sixteen seconds of joining once.
    Every part but the last is full now, so the first short one ends it."""
    pieces = [_json_frame({"part": n, "of": 40_000, "text": "x"}) for n in range(40_000)]
    pipe = _Pipe(*pieces)
    conn = Conn(pipe.reader, None)  # type: ignore[arg-type]
    with pytest.raises(ProtocolError):
        await conn.read()
    assert await pipe.reader.read() == b"".join(pieces[1:]), "only the first part was read"


@pytest.mark.unit
async def test_before_the_code_a_connection_takes_one_small_message_at_a_time() -> None:
    small = frames.SMALL_CAP
    cases = [
        (_json_frame({"text": "x" * small}), "before the code"),
        (encode_chunk(0, 0, b"x"), "a chunk before the code"),
        (_json_frame({"part": 0, "of": 2, "text": "x"}), "in parts before the code"),
    ]
    for frame, words in cases:
        conn = Conn(_Pipe(frame).reader, None, small=True)  # type: ignore[arg-type]
        with pytest.raises(ProtocolError, match=words):
            await conn.read()
    opened = Conn(_Pipe(_json_frame({"text": "x" * small})).reader, None, small=True)  # type: ignore[arg-type]
    opened.open_up()
    assert await opened.read() == {"text": "x" * small}


# --- the presses and the task, with nobody on the other end -------------------------------------


class _NoQueue(_Jobs):
    async def enqueue(self, job_type: str, payload: Any = None, **options: Any) -> str:
        raise RuntimeError("the queue is closed")


@pytest.mark.integration
async def test_a_copy_of_sift_that_cannot_lock_a_swap_refuses_both_presses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path)
    try:
        monkeypatch.setattr(lock, "PSK_AVAILABLE", False)
        with pytest.raises(swap.SwapRefused, match="This copy of Sift can't lock a Swap"):
            await _start_host(sessions)
        with pytest.raises(swap.SwapRefused, match="This copy of Sift can't lock a Swap"):
            await sessions.join(
                viewer_id=VIEWER, token_text="x", dest_folder_id="f", master_key=_MASTER
            )
    finally:
        await database.close()


@pytest.mark.integration
async def test_with_the_keys_locked_neither_press_starts_anything(tmp_path: Path) -> None:
    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path)
    try:
        with pytest.raises(swap.SwapRefused, match=swap.LOCKED):
            await sessions.start(
                viewer=SimpleNamespace(id=VIEWER),  # type: ignore[arg-type]
                chosen=[Chosen(kind="person", id="p1")],
                tunnel_id="tunnel-host",
                share_boxes=True,
                master_key=None,
            )
        with pytest.raises(swap.SwapRefused, match=swap.LOCKED):
            await sessions.join(
                viewer_id=VIEWER, token_text="x", dest_folder_id="f", master_key=None
            )
        assert not sessions.any_live()
    finally:
        await database.close()


@pytest.mark.integration
async def test_a_hosting_that_fails_for_any_other_reason_takes_the_listener_down(
    tmp_path: Path,
) -> None:
    class _Broken(_Hoster):
        async def host_on(self, tunnel_id: str, **_kwargs: Any) -> Any:
            raise RuntimeError("the tunnel's process died")

    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path, hoster=_Broken())
    try:
        with pytest.raises(RuntimeError, match="process died"):
            await _start_host(sessions)
        assert not sessions.any_live()
    finally:
        await database.close()


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
async def test_a_provider_that_gives_no_public_address_is_refused_and_put_back(
    tmp_path: Path,
) -> None:
    class _Private(_Hoster):
        async def host_on(self, tunnel_id: str, **kwargs: Any) -> _Hosted:
            await super().host_on(tunnel_id, **kwargs)
            return _Hosted("10.0.0.7", _PORT)

    hoster = _Private()
    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path, hoster=hoster)
    try:
        with pytest.raises(swap.SwapRefused, match="This tunnel can't start a Swap"):
            await _start_host(sessions)
        assert not sessions.any_live()
        assert hoster.stopped == ["tunnel-host"], "the hosting is put back"
    finally:
        await database.close()


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
async def test_a_queue_that_will_not_take_the_task_ends_the_session_it_was_for(
    tmp_path: Path,
) -> None:
    import time

    database = await _database(tmp_path / "s.sqlite3")
    hoster = _Hoster()
    sessions = _sessions(database, tmp_path, hoster=hoster, jobs=_NoQueue())
    try:
        with pytest.raises(RuntimeError, match="queue is closed"):
            await _start_host(sessions)
        assert hoster.stopped == ["tunnel-host"]

        elsewhere = device_id_of(os.urandom(32))
        made = token_module.mint(_ADDRESS, _PORT, elsewhere, int(time.time()))
        with pytest.raises(RuntimeError, match="queue is closed"):
            await sessions.join(
                viewer_id=VIEWER, token_text=made.text, dest_folder_id="f", master_key=_MASTER
            )
        assert not sessions.any_live()
        states = {
            (row["role"], row["state"], row["end_reason"])
            for row in await database.fetch_all(
                "SELECT role, state, end_reason FROM swap_sessions", ()
            )
        }
        assert states == {("host", "failed", "lost"), ("guest", "failed", "lost")}
    finally:
        await database.close()


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
async def test_a_token_that_does_not_read_or_was_made_here_is_refused_with_words(
    tmp_path: Path,
) -> None:
    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path)
    try:
        with pytest.raises(swap.SwapRefused, match="That isn't a Swap token"):
            await sessions.join(
                viewer_id=VIEWER, token_text="nonsense", dest_folder_id="f", master_key=_MASTER
            )
        started = await _start_host(sessions)
        with pytest.raises(swap.SwapRefused, match="This is your own token"):
            await sessions.join(
                viewer_id=VIEWER,
                token_text=started.token.text,
                dest_folder_id="f",
                master_key=_MASTER,
            )
        await sessions.end(started.session_id)
    finally:
        await database.close()


@pytest.mark.integration
async def test_ending_a_swap_nothing_is_holding_writes_the_end_on_its_row(tmp_path: Path) -> None:
    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path)
    try:
        await sessions.store.create(
            "01HENDNOTLIVE000000000001", role="guest", started_at=1, started_by=VIEWER
        )

        await sessions.end("01HENDNOTLIVE000000000001")

        row = await sessions.row("01HENDNOTLIVE000000000001")
        assert row is not None and (row.state, row.end_reason) == ("ended", swap.ENDED_BY_YOU)
        assert sessions.facts("01HENDNOTLIVE000000000001") is None
    finally:
        await database.close()


@pytest.mark.integration
async def test_a_task_for_a_session_that_is_over_or_was_lost_to_a_restart_ends_immediately(
    tmp_path: Path,
) -> None:
    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path)
    try:
        # No such row: nothing to do.
        await sessions.run(_Context("01HNOSUCHSESSION000000001", tmp_path / "ws"))  # type: ignore[arg-type]
        # A live row with nothing in memory: the token's secret went with the restart.
        await sessions.store.create(
            "01HRESTARTEDTASK000000001", role="host", started_at=1, started_by=VIEWER
        )
        await sessions.run(_Context("01HRESTARTEDTASK000000001", tmp_path / "ws"))  # type: ignore[arg-type]

        row = await sessions.row("01HRESTARTEDTASK000000001")
        assert row is not None and (row.state, row.end_reason) == ("failed", swap.LOST)
    finally:
        await database.close()


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
@pytest.mark.parametrize("how", ["fails", "returns"])
async def test_a_session_whose_drive_fails_or_stops_without_an_end_is_lost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    """The task never leaves a live row behind it: a drive that raised, or one that returned
    without ending the session, is written down as lost."""
    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path)
    try:
        started = await _start_host(sessions)
        live = sessions.live(started.session_id)
        assert live is not None

        async def drive() -> None:
            if how == "fails":
                raise OSError("the listener's socket went")

        monkeypatch.setattr(live, "drive", drive)

        await sessions.run(_Context(started.session_id, tmp_path / "ws"))  # type: ignore[arg-type]

        row = await sessions.row(started.session_id)
        assert row is not None and (row.state, row.end_reason) == ("failed", swap.LOST)
    finally:
        await database.close()


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
@pytest.mark.parametrize(
    "reason",
    [
        swap.LOST,
        swap.EXPIRED,
        swap.REFUSED,
        swap.DISK_FULL,
        swap.REASON_DONE,
        swap.ENDED_BY_YOU,
        swap.ENDED_BY_THEM,
    ],
)
async def test_a_swap_that_failed_fails_its_task_in_its_own_words_and_one_that_finished_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path)
    try:
        started = await _start_host(sessions)
        live = sessions.live(started.session_id)
        assert live is not None

        async def drive() -> None:
            await live.end(reason, tell=False)

        monkeypatch.setattr(live, "drive", drive)
        context = _Context(started.session_id, tmp_path / "ws")

        if reason in (swap.REASON_DONE, swap.ENDED_BY_YOU, swap.ENDED_BY_THEM):
            await sessions.task(context)  # type: ignore[arg-type]
        else:
            with pytest.raises(JobFailedPermanently) as failed:
                await sessions.task(context)  # type: ignore[arg-type]
            assert str(failed.value) == swap.FAILED_WORDS[reason]

        row = await sessions.row(started.session_id)
        assert row is not None and row.end_reason == reason
    finally:
        await database.close()


@pytest.mark.integration
async def test_a_task_for_a_swap_lost_to_a_restart_fails_and_one_already_over_does_not(
    tmp_path: Path,
) -> None:
    from sift.kernel.jobs import JobFailedPermanently

    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path)
    try:
        await sessions.task(_Context("01HNOSUCHSESSION000000001", tmp_path / "ws"))  # type: ignore[arg-type]
        await sessions.store.create(
            "01HRESTARTEDTASK000000001", role="host", started_at=1, started_by=VIEWER
        )
        with pytest.raises(JobFailedPermanently, match="lost"):
            await sessions.task(_Context("01HRESTARTEDTASK000000001", tmp_path / "ws"))  # type: ignore[arg-type]
    finally:
        await database.close()


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
async def test_a_task_cancelled_on_activity_ends_the_session_as_this_sides_doing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path)
    try:
        started = await _start_host(sessions)
        live = sessions.live(started.session_id)
        assert live is not None
        driving = asyncio.Event()

        async def drive() -> None:
            driving.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(live, "drive", drive)
        task = asyncio.create_task(sessions.run(_Context(started.session_id, tmp_path / "ws")))  # type: ignore[arg-type]
        await asyncio.wait_for(driving.wait(), EVENTUALLY_SECONDS)

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        row = await sessions.row(started.session_id)
        assert row is not None and (row.state, row.end_reason) == ("ended", swap.ENDED_BY_YOU)
    finally:
        await database.close()


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
async def test_a_task_that_settled_without_running_takes_its_hosting_down(tmp_path: Path) -> None:
    """Cancelled while it waited for a worker: the listener and the hosting tunnel are still up,
    and the task settling is what ends them."""
    database = await _database(tmp_path / "s.sqlite3")
    hoster = _Hoster()
    jobs = _Jobs()
    sessions = _sessions(database, tmp_path, hoster=hoster, jobs=jobs)
    try:
        started = await _start_host(sessions)
        await sessions.on_settled("job-that-was-never-this-one")
        assert sessions.any_live()

        await sessions.on_settled("job-1")

        row = await sessions.row(started.session_id)
        assert row is not None and (row.state, row.end_reason) == ("ended", swap.ENDED_BY_YOU)
        assert hoster.stopped == ["tunnel-host"]
    finally:
        await database.close()


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
async def test_a_restart_leaves_alone_a_session_this_process_is_holding(tmp_path: Path) -> None:
    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path)
    try:
        started = await _start_host(sessions)

        assert await sessions.settle_after_restart() == []

        row = await sessions.row(started.session_id)
        assert row is not None and row.state == "waiting"
        await sessions.end(started.session_id)
    finally:
        await database.close()


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
async def test_a_week_old_unfinished_file_is_forgotten_and_only_staging_is_removed(
    tmp_path: Path,
) -> None:
    """Its staged chunks go when they are under this device's staging folder, and never a path
    anywhere else a row might name; a file of a session still running is not touched."""
    database = await _database(tmp_path / "s.sqlite3")
    sessions = _sessions(database, tmp_path)
    try:
        started = await _start_host(sessions)
        await sessions.store.create(
            "01HSWEPTSESSION0000000001", role="guest", started_at=1, started_by=VIEWER
        )
        ours = transfer.staged_path(sessions.staging, "01HSWEPTSESSION0000000001", "k-ours")
        ours.parent.mkdir(parents=True, exist_ok=True)
        ours.write_bytes(b"half a file")
        elsewhere = tmp_path / "someone-elses.bin"
        elsewhere.write_bytes(b"not ours")
        for session_id, key, path in (
            ("01HSWEPTSESSION0000000001", "k-ours", ours),
            ("01HSWEPTSESSION0000000001", "k-else", elsewhere),
            (started.session_id, "k-live", ours),
        ):
            await sessions.store.put_manifest(
                session_id,
                key,
                size=10,
                chunk_size=4,
                digest="d" * 64,
                staged_path=str(path),
                now=1,
            )

        assert await sessions.sweep_manifests() == 2

        assert not ours.exists() and elsewhere.exists()
        assert await sessions.store.manifest("01HSWEPTSESSION0000000001", "k-else") is None
        assert await sessions.store.manifest(started.session_id, "k-live") is not None
        await sessions.end(started.session_id)
    finally:
        await database.close()


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
async def test_a_hosts_stripped_copies_go_where_it_was_told_or_under_staging(
    tmp_path: Path,
) -> None:
    database = await _database(tmp_path / "s.sqlite3")
    told = _sessions(database, tmp_path, workdir=lambda session_id: tmp_path / "wd" / session_id)
    plain = _sessions(database, tmp_path)
    try:
        for sessions, under in (
            (told, tmp_path / "wd"),
            (plain, tmp_path / "staging" / "outgoing"),
        ):
            started = await _start_host(sessions)
            live = sessions.live(started.session_id)
            assert live is not None
            assert sessions.workdir_of(live) == under / started.session_id
            await sessions.end(started.session_id)

        assert not plain.staged_is_ours(None)
        assert not plain.staged_is_ours(str(tmp_path / "elsewhere.bin"))
        assert plain.staged_is_ours(str(tmp_path / "staging" / "s" / "x.part"))
    finally:
        await database.close()


@pytest.mark.unit
def test_a_staged_path_that_cannot_be_resolved_is_not_ours(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A share that went away under the staging folder: the path cannot be followed, so nothing
    under it is removed on the strength of a row."""
    sessions: Any = SimpleNamespace(staging=tmp_path / "staging")

    def unreachable(self: Path, strict: bool = False) -> Path:
        raise OSError("the network name cannot be found")

    monkeypatch.setattr(Path, "resolve", unreachable)

    assert not SwapSessions.staged_is_ours(sessions, str(tmp_path / "staging" / "x.part"))


@pytest.mark.unit
def test_the_session_task_is_registered_under_its_name() -> None:
    from sift.kernel.jobs import registered_job_names
    from sift.kernel.jobs.families import OwnEstimate, own_estimate
    from sift.kernel.jobs.worker_pool import registered_handlers

    sessions: Any = SimpleNamespace(
        task=lambda _context: None, time_left=lambda: OwnEstimate(seconds=7)
    )
    swap.register_handlers(sessions)

    assert registered_handlers()[swap.SWAP_SESSION] is sessions.task
    assert registered_job_names()[swap.SWAP_SESSION] == "Swapping with another Sift"
    assert own_estimate(swap.SWAP_SESSION) == OwnEstimate(seconds=7), "Activity asks the swaps"


# --- the host against a guest written to say the wrong thing -------------------------------------

_needs_psk = pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")


def _offer_of(files: dict[str, bytes]) -> Offer:
    return Offer(
        files=[
            OfferedFile(
                key=key, size=len(data), identity=f"id-{key}", kind="video", title=f"clip {key}"
            )
            for key, data in files.items()
        ]
    )


def _header(index: int, data: bytes, digest: str | None = None) -> dict[str, Any]:
    """A file's header as a host sends it."""
    return {
        "file": index,
        "size": len(data),
        "digest": digest or blake3(data).hexdigest(),
        "chunk_size": CHUNK_SIZE,
    }


async def _keep_pinging(conn: Conn) -> None:
    """The hand-written side's pings, so the other side's watchdog hears it while a test runs."""
    with suppress(Exception):
        while True:
            await asyncio.sleep(0.2)
            await conn.send({"ping": 1})


async def _dropped(conn: Conn) -> None:
    """The other side closed this connection: the next read finds its end."""
    with pytest.raises((asyncio.IncompleteReadError, OSError)):
        await conn.read(WITHIN)


async def _cut_row(sessions: SwapSessions, session_id: str) -> SessionRow:
    """The row once the cut is written: `cut` marks itself in memory first and writes the row after
    closing the connections, so a read right after `cut_at` lands can be a step early."""
    loop = asyncio.get_running_loop()
    began = loop.time()
    while True:
        row = await sessions.row(session_id)
        if row is not None and row.cut_off_at is not None:
            return row
        if loop.time() - began > 10:
            raise AssertionError("the cut was never written")
        await asyncio.sleep(0.02)


async def _ended_row(sessions: SwapSessions, session_id: str) -> SessionRow:
    """The row once the session is over and forgotten."""
    loop = asyncio.get_running_loop()
    began = loop.time()
    while True:
        row = await sessions.row(session_id)
        assert row is not None
        if not row.live and sessions.live(session_id) is None:
            return row
        if loop.time() - began > 10:
            raise AssertionError("the session did not end")
        await asyncio.sleep(0.02)


@dataclass
class _HostRig:
    """A real host session, and the hand-written guest's side of it."""

    sessions: SwapSessions
    started: swap.Started
    hoster: _Hoster
    context: _Context
    workspace: Path
    task: asyncio.Task[None] | None = None
    control: Conn | None = None
    session: str | None = None
    pinger: asyncio.Task[None] | None = None
    opened: list[Conn] = field(default_factory=list)
    joined: Joined | None = None

    @property
    def id(self) -> str:
        return self.started.session_id

    @property
    def live(self) -> swap.HostSession:
        live = self.sessions.live(self.id)
        assert isinstance(live, swap.HostSession)
        return live

    def code(self) -> str | None:
        facts = self.sessions.facts(self.id)
        return None if facts is None else facts.code

    def stripped(self) -> list[Path]:
        return sorted(self.workspace.glob("*.strip")) if self.workspace.exists() else []

    async def dial(self, key: bytes | None = None) -> Conn:
        """A connection locked by the session's key (or `key`), as every one after joining is."""
        assert self.hoster.target is not None and self.joined is not None
        context = lock.client_context(key or self.joined.key, lock.SESSION)
        conn = Conn(*await lock.dial("127.0.0.1", self.hoster.target, None, context))
        self.opened.append(conn)
        return conn

    async def dial_joining(self, secret: bytes | None = None) -> Conn:
        """A connection locked by the token's secret (or `secret`): the joining one."""
        assert self.hoster.target is not None
        context = lock.client_context(secret or self.started.token.secret)
        conn = Conn(*await lock.dial("127.0.0.1", self.hoster.target, None, context))
        self.opened.append(conn)
        return conn

    async def join(self, me: Device | None = None, **says: int) -> Conn:
        """The joining exchange, the control, and the code on the host's screen."""
        assert self.hoster.target is not None
        conn, self.joined = await _join_host(
            self.hoster.target, self.started.token.secret, me, **says
        )
        self.session = self.joined.peer.session
        self.opened.append(conn)
        self.control = conn
        self.pinger = asyncio.create_task(_keep_pinging(conn))
        await _until(self.code)
        return conn

    async def rejoin(self) -> Conn:
        """The same guest joining again after a cut, under the session's key, having said the
        code matched."""
        conn = await self.dial()
        await conn.send({"control": self.session, "matched": 1})
        assert await conn.read(WITHIN) == {"joined": self.id}
        self.control = conn
        self.pinger = asyncio.create_task(_keep_pinging(conn))
        return conn

    async def offer(self) -> dict[str, Any]:
        """They match on both sides, and the offer it releases."""
        assert self.control is not None
        await self.control.send({"matched": 1})
        await self.sessions.answer_code(self.id, True)
        offer: dict[str, Any] = (await _read_until(self.control, "offer"))["offer"]
        return offer

    async def transferring(self, *keys: str) -> None:
        await self.offer()
        assert self.control is not None
        await self.control.send(
            {"diff": Diff(wanted=list(keys), people={}).model_dump(mode="json")}
        )
        live = self.live
        await _until(lambda: live.transferring)

    async def stream(self, session: str | None = None) -> Conn:
        conn = await self.dial()
        await conn.send({"stream": 0, "session": self.session if session is None else session})
        return conn

    async def finish(self) -> SessionRow:
        """The guest's done, and the row the host writes for it."""
        assert self.control is not None and self.task is not None
        await self.control.send({"done": {"received": 0}})
        await asyncio.wait_for(self.task, EVENTUALLY_SECONDS)
        return await _ended_row(self.sessions, self.id)

    async def ended(self) -> SessionRow:
        assert self.task is not None
        await asyncio.wait_for(self.task, EVENTUALLY_SECONDS)
        return await _ended_row(self.sessions, self.id)


@asynccontextmanager
async def _host_rig(
    tmp_path: Path,
    files: dict[str, bytes] | None = None,
    *,
    run: bool = True,
    gone: tuple[str, ...] = (),
    hoster: _Hoster | None = None,
    **kwargs: Any,
) -> AsyncIterator[_HostRig]:
    """A host session offering `files`, its task running unless `run` is False. A key in `gone` is
    offered, and is no longer on the host's disk when a stream asks for it."""
    files = {"a": b"a small file"} if files is None else files
    library = tmp_path / "library"
    library.mkdir()
    for key, data in files.items():
        (library / key).write_bytes(data)
    offer = _offer_of(files)

    async def make_offer(
        viewer: object, chosen: object, share_boxes: bool, peer_model: str | None = None
    ) -> Offer:
        return offer

    async def path_of(viewer: object, key: str) -> Path | None:
        return None if key in gone else library / key

    database = await _database(tmp_path / "host.sqlite3")
    hoster = hoster or _Hoster()
    sessions = _sessions(
        database, tmp_path, hoster=hoster, make_offer=make_offer, path_of=path_of, **kwargs
    )
    rig: _HostRig | None = None
    try:
        started = await _start_host(sessions)
        workspace = tmp_path / "ws"
        rig = _HostRig(
            sessions, started, hoster, _Context(started.session_id, workspace), workspace
        )
        if run:
            rig.task = asyncio.create_task(sessions.run(rig.context))  # type: ignore[arg-type]
        yield rig
    finally:
        if rig is not None:
            if sessions.live(rig.id) is not None:
                await sessions.end(rig.id)
            if rig.task is not None:
                with suppress(Exception, asyncio.CancelledError):
                    await asyncio.wait_for(rig.task, EVENTUALLY_SECONDS)
            if rig.pinger is not None:
                rig.pinger.cancel()
            for conn in rig.opened:
                conn.close()
        await database.close()


# --- the guest against a host written to say the wrong thing -------------------------------------

#: The session id the hand-written host names in its hello, and each stream names back.
_HOST_SESSION = "01HHANDWRITTENHOST0000001"


async def _send_whole(stream: Conn, index: int, data: bytes) -> None:
    """A file as a host sends it: the header, every chunk acknowledged, then the guest's word."""
    await stream.send(_header(index, data))
    assert await stream.read(WITHIN) == {"have": []}
    for number in range(transfer.chunk_count(len(data))):
        await stream.send_chunk(
            index, number, data[number * CHUNK_SIZE : (number + 1) * CHUNK_SIZE]
        )
        assert await stream.read(WITHIN) == {"ack": number, "file": index}
    assert await stream.read(WITHIN) == {"file_done": index}


def _bad_chunk(file_index: int, chunk_index: int, data: bytes) -> bytes:
    """A chunk frame whose digest is not its bytes'."""
    body = frames.CHUNK_PREFIX.pack(file_index, chunk_index, bytes(32)) + data
    return len(body).to_bytes(4, "big") + body


@dataclass
class _GuestRig:
    """A real guest session, and the hand-written host's side of it."""

    sessions: SwapSessions
    id: str
    secret: bytes
    host: Device
    offer: Offer
    proxy: _Proxy
    accepted: asyncio.Queue[Conn]
    context: _Context
    #: The secret the host's listener locks with. Changed, it refuses every dial after.
    lock_with: list[bytes]
    #: The session's key, once the joining exchange gives it.
    session_key: list[bytes]
    landed: dict[str, bytes] = field(default_factory=dict)
    task: asyncio.Task[None] | None = None
    pinger: asyncio.Task[None] | None = None
    held: list[Conn] = field(default_factory=list)

    @property
    def live(self) -> swap.GuestSession:
        live = self.sessions.live(self.id)
        assert isinstance(live, swap.GuestSession)
        return live

    def staged(self, key: str) -> Path:
        return transfer.staged_path(self.sessions.staging, self.id, key)

    async def conn(self) -> Conn:
        return await asyncio.wait_for(self.accepted.get(), EVENTUALLY_SECONDS)

    async def answer_joining(
        self, conn: Conn, *, device: Device | None = None, **says: int
    ) -> Joined:
        """The host's half of the joining exchange, on the connection it came on."""
        joining = HostJoining(device or self.host, self.secret, says, _HOST_SESSION)
        opening = await conn.read(WITHIN)
        assert isinstance(opening, dict)
        await conn.send(joining.answer(opening))
        reveal = await conn.read(WITHIN)
        assert isinstance(reveal, dict)
        final, joined = joining.check(reveal)
        self.session_key[:] = [joined.key]
        await conn.send(final)
        return joined

    async def control_from(self, conn: Conn) -> dict[str, Any]:
        """A control connection's first frame, answered as joined."""
        first = await conn.read(WITHIN)
        assert isinstance(first, dict) and first.get("control") == _HOST_SESSION, first
        await conn.send({"joined": _HOST_SESSION})
        return first

    async def connected(self, **says: Any) -> Conn:
        """The joining exchange answered, the control taken, the host's They match said, and the
        code on the guest's screen."""
        await self.answer_joining(await self.conn(), **says)
        conn = await self.conn()
        await self.control_from(conn)
        await conn.send({"matched": 1})
        self.pinger = asyncio.create_task(_keep_pinging(conn))
        await _until(lambda: (facts := self.sessions.facts(self.id)) is not None and facts.code)
        return conn

    async def matched(self) -> None:
        """The guest's own They match, in a swap only to it."""
        live = self.sessions.live(self.id)
        if live is not None and not live.code_matched.done():
            await self.sessions.answer_code(self.id, True)

    async def offer_to(self, control: Conn) -> None:
        await self.matched()
        await control.send({"offer": self.offer.model_dump(mode="json")})
        await _until(lambda: (facts := self.sessions.facts(self.id)) is not None and facts.screen)

    async def take(self, control: Conn, taken: Taken | None = None) -> dict[str, Any]:
        """The guest's answer, and the diff it sends."""
        await self.sessions.take(self.id, taken or Taken())
        diff: dict[str, Any] = (await _read_until(control, "diff"))["diff"]
        return diff

    async def stream(self, number: int | None = None) -> tuple[Conn, int]:
        """The next stream the guest opens (the one numbered `number`, when given), past its
        first frame. The others are held open, unanswered."""
        while True:
            conn = await self.conn()
            intro = await conn.read(WITHIN)
            assert isinstance(intro, dict) and intro["session"] == _HOST_SESSION
            if number is None or intro["stream"] == number:
                return conn, int(intro["stream"])
            self.held.append(conn)

    async def ended(self) -> SessionRow:
        assert self.task is not None
        await asyncio.wait_for(self.task, EVENTUALLY_SECONDS)
        return await _ended_row(self.sessions, self.id)


async def _refusing_proxy() -> asyncio.Server:
    """A tunnel whose proxy carries nothing: every CONNECT is answered 502."""

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
        await writer.drain()
        writer.close()

    return await asyncio.start_server(answer, "127.0.0.1", 0)


@asynccontextmanager
async def _guest_rig(
    tmp_path: Path,
    files: dict[str, bytes] | None = None,
    *,
    run: bool = True,
    answer: Callable[[Taken], Diff] | None = None,
    land: Callable[..., Any] | None = None,
    egress: _Egress | None = None,
    **kwargs: Any,
) -> AsyncIterator[_GuestRig]:
    """A guest session joined to a hand-written host offering `files`, its task running unless
    `run` is False. The guest wants every file unless `answer` says otherwise."""
    files = {"a": b"a small file"} if files is None else files
    offer = _offer_of(files)
    host, secret = _device(), os.urandom(32)
    accepted: asyncio.Queue[Conn] = asyncio.Queue()
    every: list[Conn] = []
    closing = asyncio.Event()
    lock_with = [secret]
    session_key: list[bytes] = []

    def key_for(identity: str | None) -> bytes | None:
        if identity == lock.JOIN:
            return lock_with[0]
        if identity == lock.SESSION and session_key:
            # A listener told to lock with another secret refuses the session's key too.
            return session_key[0] if lock_with[0] == secret else lock_with[0]
        return None

    tls = lock.server_context(key_for)

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            locked = await lock.accept(reader, writer, tls)
        except lock.LockFailed:
            return
        conn = Conn(*locked)
        every.append(conn)
        await accepted.put(conn)
        await closing.wait()

    listener = await asyncio.start_server(handle, "127.0.0.1", 0)
    forward = _Hoster()
    forward.target = int(listener.sockets[0].getsockname()[1])
    proxy = _Proxy(forward)
    await proxy.start()
    rig: _GuestRig | None = None

    async def assess(arrived: Offer, _device: str) -> tuple[OfferScreen, Callable[[Taken], Diff]]:
        def everything(taken: Taken) -> Diff:
            return Diff(wanted=[one.key for one in arrived.files], people={})

        return OfferScreen(layout="rows"), answer or everything

    async def keep(session: Any, received: Any, *, ctx: Any) -> None:
        assert rig is not None
        rig.landed[received.key] = await asyncio.to_thread(received.staged.read_bytes)

    database = await _database(tmp_path / "guest.sqlite3")
    sessions = _sessions(
        database,
        tmp_path / "g",
        egress=egress or _Egress(proxy.url),
        assess=assess,
        land=land or keep,
        **kwargs,
    )
    try:
        token = token_module.mint(_ADDRESS, _PORT, host.id, sessions.now(), secret=secret)
        joined = await sessions.join(
            viewer_id=VIEWER, token_text=token.text, dest_folder_id="folder", master_key=_MASTER
        )
        rig = _GuestRig(
            sessions,
            joined,
            secret,
            host,
            offer,
            proxy,
            accepted,
            _Context(joined, tmp_path / "gw"),
            lock_with,
            session_key,
        )
        if run:
            rig.task = asyncio.create_task(sessions.run(rig.context))  # type: ignore[arg-type]
        else:
            # Never driven, so never joined: given the tunnel and a session's key as if it had,
            # for any dial a test has it make.
            rig.live.proxy = proxy.url
            key = os.urandom(32)
            session_key[:] = [key]
            rig.live.session_key = key
            rig.live._session_tls = lock.client_context(key, lock.SESSION)
        yield rig
    finally:
        if rig is not None:
            if sessions.live(rig.id) is not None:
                await sessions.end(rig.id)
            if rig.task is not None:
                with suppress(Exception, asyncio.CancelledError):
                    await asyncio.wait_for(rig.task, EVENTUALLY_SECONDS)
            if rig.pinger is not None:
                rig.pinger.cancel()
        closing.set()
        for conn in every:
            conn.close()
        listener.close()
        if proxy.server is not None:
            proxy.server.close()
        await database.close()


@pytest.mark.unit
async def test_the_devices_of_no_sessions_are_none_and_read_nothing() -> None:
    async def unread(*_: Any) -> list[Any]:
        raise AssertionError("nothing to read")

    store = SessionStore(SimpleNamespace(fetch_all=unread))  # type: ignore[arg-type]
    assert await store.peers_of([]) == {}
    assert await store.peers_of(iter(())) == {}
