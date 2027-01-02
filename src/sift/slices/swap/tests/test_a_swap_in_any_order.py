# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import json
import selectors
from collections.abc import AsyncIterator, Callable, Coroutine, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, cast

import pytest
from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)

import sift.slices.swap.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.db import Connection, Database
from sift.kernel.secret_store import SecretStore
from sift.kernel.tunnels import TunnelError
from sift.slices.swap import handshake, last_words, lock
from sift.slices.swap import token as tokens
from sift.slices.swap.handshake import ENDED_BY_THEM, ENDED_BY_YOU, LOST, REASON_DONE
from sift.slices.swap.host import HostSession
from sift.slices.swap.live import _Live
from sift.slices.swap.models import Chosen, Diff, Offer, OfferedFile, OfferScreen
from sift.slices.swap.session import SwapRefused, SwapSessions, Taken
from sift.slices.swap.store import SessionStore
from sift.slices.swap.tests.test_session import _MASTER, _Context, _copy_prepare, _database

ADDRESS = "8.8.4.4"
BODY = b"a file that goes across"
LATENCY = 0.01
A_MOMENT = 1e-6
TOKEN_LIVES = 400
REJOINS_FOR = 300
TOGETHER_AGAIN = 90.0
ALL_OVER = 2 * (TOKEN_LIVES + REJOINS_FOR)
HOST, GUEST, STRANGER = "host", "guest", "stranger"
WAYS = ("one", "both", "receive")
STEPS = ("started", "joined", "host agreed", "guest agreed", "agreed", "taken")
FAULTS = ("lost", "doubled", "late", "swapped", "cut", "silent")


class _NoWait(selectors.DefaultSelector):
    loop: _Hours

    def select(self, timeout: float | None = None) -> Any:
        self.loop.hour += A_MOMENT
        if timeout is None or timeout > 0:
            if self.loop.outside:
                return super().select(5.0)
            found = super().select(0)
            if not found and timeout is not None:
                self.loop.hour += timeout
            return found if timeout is not None else super().select(5.0)
        return super().select(timeout)


class _Hours(asyncio.SelectorEventLoop):
    def __init__(self) -> None:
        self.hour = 1_000_000.0
        self.outside = 0
        selector = _NoWait()
        selector.loop = self
        super().__init__(selector)

    def time(self) -> float:
        return self.hour

    def run_in_executor[*Ts, T](
        self, executor: Any, func: Callable[[*Ts], T], *args: *Ts
    ) -> asyncio.Future[T]:
        done: asyncio.Future[T] = self.create_future()
        try:
            done.set_result(func(*args))
        except Exception as error:
            done.set_exception(error)
        return done


class _End:
    def __init__(self, wire: _Wire, number: int) -> None:
        self.wire = wire
        self.number = number
        self.reader = asyncio.StreamReader(limit=1 << 22)
        self.transport = self
        self.gone = False
        self.last = 0.0
        self.held: bytes | None = None
        self.asks: tuple[tuple[str, bytes], asyncio.Future[bool]] | None = None

    def write(self, data: bytes) -> None:
        self.wire.carry(self, data)

    async def drain(self) -> None:
        await asyncio.sleep(0)
        if self.gone:
            raise ConnectionResetError("Connection lost")

    def over(self) -> None:
        if not self.gone:
            self.gone = True
            self.reader.feed_eof()

    def close(self) -> None:
        if not self.gone:
            self.over()
            self.wire.leave(self)

    abort = close


class _Wire:
    def __init__(self, net: _Net, sides: tuple[str, str]) -> None:
        self.net = net
        self.sides = sides
        self.silent = False
        self.ends = (_End(self, 0), _End(self, 1))

    def other(self, end: _End) -> _End:
        return self.ends[1 - end.number]

    def leave(self, end: _End) -> None:
        if not self.silent:
            self._later(self.other(end), self.other(end).over)

    def cut(self) -> None:
        for end in self.ends:
            end.over()

    def _later(self, to: _End, do: Callable[[], None], after: float = LATENCY) -> None:
        loop = asyncio.get_running_loop()
        to.last = max(to.last + 1e-6, loop.time() + after)
        loop.call_at(to.last, do)

    def _deliver(self, to: _End, data: bytes, after: float = LATENCY) -> None:
        def put() -> None:
            if not to.gone and not self.silent:
                to.reader.feed_data(data)

        self._later(to, put, after)

    def carry(self, sender: _End, data: bytes) -> None:
        if data[4:13] == b'{"joined"' and sender.number == 1:
            self.net.they_meet(self.sides[0])
        self.net.heard(self.sides[sender.number], data)
        if sender.gone or self.silent:
            return
        to = self.other(sender)
        fault = None if b'{"ping"' in data[:12] else self.net.next_fault()
        if fault == "cut":
            self.cut()
        elif fault == "silent":
            self.silent = True
        elif fault == "swapped":
            to.held = data
        elif fault != "lost":
            self._deliver(to, data, 4.0 if fault == "late" else LATENCY)
            if fault == "doubled":
                self._deliver(to, data)
            if to.held is not None:
                held, to.held = to.held, None
                self._deliver(to, held)


@dataclass
class _Hosted:
    public_ipv4: str
    external_port: int


class _Net:
    def __init__(self, agreed: Callable[[], bool], they_meet: Callable[[str], None]) -> None:
        self.agreed = agreed
        self.they_meet = they_meet
        self.down: set[str] = set()
        self.hosting: dict[int, tuple[str, HostSession]] = {}
        self.wires: list[_Wire] = []
        self.faults: list[str | None] = []
        self.ports = 40_000
        self.sins: list[str] = []

    def next_fault(self) -> str | None:
        return self.faults.pop(0) if self.faults else None

    def heard(self, side: str, data: bytes) -> None:
        said = data[4:5] != b"{" or any(
            word in json.loads(data[4:]) for word in ("offer", "stream", "file", "diff")
        )
        if said and not self.agreed():
            self.sins.append(f"{side} sent {data[4:60]!r} before both had said the codes match")

    def fall(self, side: str) -> None:
        self.down.add(side)
        for wire in self.wires:
            if side in wire.sides:
                wire.cut()

    async def dial(
        self, address: str, port: int, proxy: str | None, asks: Any, **_: Any
    ) -> tuple[asyncio.StreamReader, _End]:
        await asyncio.sleep(LATENCY)
        side = str(proxy)
        found = self.hosting.get(port)
        if side in self.down or address != ADDRESS or found is None or found[0] in self.down:
            raise lock.LockFailed("the host couldn't be reached")
        wire = _Wire(self, (side, found[0]))
        self.wires.append(wire)
        near, far = wire.ends
        answered: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        far.asks = (asks, answered)
        talk = asyncio.ensure_future(found[1].on_connection(far.reader, cast(Any, far)))
        talk.set_name("swap.talk")
        try:
            taken = await asyncio.wait_for(asyncio.shield(answered), lock.HANDSHAKE_SECONDS)
        except TimeoutError as error:
            raise lock.LockFailed("the connection couldn't be locked") from error
        if not taken:
            raise lock.KeyRefused("the connection couldn't be locked")
        return near.reader, near


async def _accept(
    reader: asyncio.StreamReader, writer: Any, key_for: Any, **_: Any
) -> tuple[asyncio.StreamReader, Any]:
    await asyncio.sleep(LATENCY)
    (identity, secret), answered = writer.asks
    taken = key_for(identity) == secret
    answered.set_result(taken)
    if not taken:
        writer.close()
        raise lock.LockFailed("the connection couldn't be locked")
    return reader, writer


class _Tunnels:
    def __init__(self, net: _Net, side: str) -> None:
        self.net = net
        self.side = side
        self.port: int | None = None
        self.moved: Any = None
        self.lost: Any = None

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
        await asyncio.sleep(LATENCY)
        if self.side in self.net.down:
            raise TunnelError("The tunnel is down.")
        self.moved, self.lost = on_moved, on_lost
        return self.listen(on_moved.__self__, prefer_port)

    def listen(self, live: HostSession, port: int = 0) -> _Hosted:
        self.forget()
        if not port:
            self.net.ports += 1
        self.port = port or self.net.ports
        self.net.hosting[self.port] = (self.side, live)
        return _Hosted(ADDRESS, self.port)

    def forget(self) -> None:
        if self.port is not None:
            self.net.hosting.pop(self.port, None)
        self.port = None

    async def stop_hosting(self, tunnel_id: str) -> None:
        self.forget()

    @contextlib.asynccontextmanager
    async def through(self, route: str | None) -> AsyncIterator[str]:
        yield self.side


class _Killed(RuntimeError):
    pass


class _Store(SessionStore):
    killed = False

    def __getattribute__(self, name: str) -> Any:
        if not name.startswith("_") and name != "killed" and self.killed:
            raise _Killed(name)
        return super().__getattribute__(name)


@dataclass
class _Side:
    name: str
    database: Database
    root: Path
    net: _Net
    tunnels: _Tunnels = field(init=False)
    sessions: SwapSessions = field(init=False)
    runs: dict[str, asyncio.Task[Any]] = field(default_factory=dict)
    swap: str | None = None
    breaks: bool = False
    said_yes: bool = False
    left: set[str | None] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.tunnels = _Tunnels(self.net, self.name)
        self.sessions = self.a_sift()

    def a_sift(self) -> SwapSessions:
        loop = asyncio.get_running_loop()
        return SwapSessions(
            _Store(self.database),
            SecretStore(self.database),
            jobs=cast(Any, self),
            hoster=cast(Any, self.tunnels),
            egress=cast(Any, self.tunnels),
            read_route=self._route,
            staging=self.root / "staging",
            prepare=_copy_prepare,
            make_offer=self._offer,
            assess=self._assess,
            land=self._land,
            path_of=self._path_of,
            clock=loop.time,
            now=loop.time,
            hello_wait=40.0,
            retry_seconds=5.0,
            idle_seconds=120.0,
            rehost_after=30.0,
            rejoin_after=35.0,
            redial_gap_most=15.0,
        )

    async def _route(self) -> str:
        return f"tunnel-{self.name}"

    async def _offer(self, *_: Any, **__: Any) -> Offer:
        if self.breaks:
            raise RuntimeError("something inside this Sift fails")
        one = OfferedFile(key="a", size=len(BODY), identity="a", kind="image", title="a")
        return Offer(files=[one])

    async def _path_of(self, *_: Any) -> Path:
        return self.root / "a.bin"

    async def _assess(
        self, offer: Offer, device: str
    ) -> tuple[OfferScreen, Callable[[Taken], Diff]]:
        if self.breaks:
            raise RuntimeError("something inside this Sift fails")
        return OfferScreen(layout="rows"), lambda _: Diff(
            wanted=[one.key for one in offer.files], people={}
        )

    async def _land(self, session: Any, received: Any, *, ctx: Any) -> None:
        assert received.staged.read_bytes() == BODY

    async def enqueue(self, kind: str, payload: Any, **_: Any) -> str:
        swap = str(payload["session_id"])
        work = self.sessions.run(cast(Any, _Context(swap, self.root / swap)))
        self.runs[swap] = asyncio.ensure_future(work)
        return f"job-{swap}"

    @property
    def live(self) -> _Live | None:
        return None if self.swap is None else self.sessions.live(self.swap)

    async def reason(self, swap: str | None = None) -> str | None:
        asked = swap or self.swap
        row = None if asked is None else await self.sessions.row(asked)
        return None if row is None else row.end_reason

    async def start_again(self, *, killed: bool) -> None:
        live = self.live
        if killed:
            cast(_Store, self.sessions.store).killed = True
            for wire in self.net.wires:
                if self.name in wire.sides:
                    wire.cut()
        for run in self.runs.values():
            run.cancel()
        if self.runs:
            await asyncio.wait(self.runs.values())
        if live is not None and killed:
            left = [task for task in live.tasks if not task.done()]
            for task in left:
                task.cancel()
            if left:
                await asyncio.wait(left)
            if isinstance(live, HostSession) and live.server is not None:
                live.server.close()
        self.runs.clear()
        self.tunnels.forget()
        self.sessions = self.a_sift()
        await self.sessions.settle_after_restart()


class TwoSifts(RuleBasedStateMachine):
    loop: ClassVar[_Hours]
    root: ClassVar[Path]
    databases: ClassVar[dict[str, Database]]
    net_now: ClassVar[_Net]

    def __init__(self) -> None:
        super().__init__()
        self.net = TwoSifts.net_now = _Net(self.agreed, self.they_meet)
        self.sides: dict[str, _Side] = {}
        self.token = ""
        self.way = "one"
        self.pause = 0.5
        self.met: tuple[str, str] | None = None
        self.do(self._empty())

    def do(self, work: Coroutine[Any, Any, Any]) -> Any:
        return self.loop.run_until_complete(work)

    async def _empty(self) -> None:
        for name, database in self.databases.items():
            await database.execute("DELETE FROM swap_sessions")
            self.sides[name] = _Side(name, database, self.root / name, self.net)

    def agreed(self) -> bool:
        joined = self.joined()
        return joined is not None and self.sides[HOST].said_yes and self.sides[joined].said_yes

    def joined(self) -> str | None:
        return None if self.met is None else self.met[0]

    def they_meet(self, name: str) -> None:
        if self.met is None:
            self.met = (name, next(iter(self.sides[name].sessions._live)))

    def unheard(self, side: _Side) -> bool:
        live = side.live
        dead = any(wire.silent and side.name in wire.sides for wire in self.net.wires)
        return live is None or live.control is None or dead or any(self.net.faults)

    async def _press(self, press: Coroutine[Any, Any, Any]) -> Any:
        try:
            done = await press
        except SwapRefused as refused:
            done = refused
        await asyncio.sleep(self.pause)
        return done

    @initialize(
        way=st.sampled_from(WAYS),
        step=st.sampled_from(STEPS),
        fault=st.none() | st.sampled_from(FAULTS),
        after=st.integers(min_value=0, max_value=16),
        pause=st.sampled_from((0.5, 0.0, 0.03, 0.1)),
        breaks=st.sampled_from((None, None, None, HOST, GUEST)),
    )
    def start_a_swap(
        self,
        way: str,
        step: str,
        fault: str | None = None,
        after: int = 0,
        pause: float = 0.5,
        breaks: str | None = None,
    ) -> None:
        self.way = way
        if breaks is not None:
            self.sides[breaks].breaks = True
        self.net.faults = [*[None] * after, fault]
        host = self.sides[HOST]
        started = self.do(
            host.sessions.start(
                viewer=cast(Any, SimpleNamespace(id="viewer")),
                chosen=[Chosen(kind="person", id="p1")],
                tunnel_id="tunnel-host",
                share_boxes=True,
                master_key=_MASTER,
                two_way=way != "one",
                receive=way == "receive",
                dest_folder_id="folder",
            )
        )
        host.swap, self.token = started.session_id, started.token.text
        self.do(asyncio.sleep(0.5))
        if step != "started":
            self.paste_the_code(GUEST, newest=False)
        for who, said in (HOST, "host agreed"), (GUEST, "guest agreed"):
            if step in (said, "agreed", "taken"):
                self.compare_the_codes(who, match=True)
        self.pause = pause
        if step == "taken":
            self.take_what_is_offered(HOST)
            self.take_what_is_offered(GUEST)

    @rule(who=st.sampled_from((GUEST, GUEST, GUEST, STRANGER)), newest=st.booleans())
    def paste_the_code(self, who: str, newest: bool) -> None:
        self.do(self._paste(self.sides[who], newest=newest))

    async def _paste(self, side: _Side, *, newest: bool) -> None:
        host = self.sides[HOST]
        facts = host.sessions.facts(str(host.swap))
        text = facts.token if newest and facts is not None and facts.token else self.token
        before = side.swap if side.live is not None else None
        said = await self._press(
            side.sessions.join(
                viewer_id="viewer",
                token_text=text,
                dest_folder_id="folder",
                master_key=_MASTER,
            )
        )
        if isinstance(said, SwapRefused):
            assert before is None
            return
        assert before in (None, said)
        if before is None:
            side.swap = said

    @rule(who=st.sampled_from((HOST, GUEST, STRANGER)), match=st.sampled_from((True, True, False)))
    def compare_the_codes(self, who: str, match: bool) -> None:
        self.do(self._say(self.sides[who], match))

    async def _say(self, side: _Side, match: bool) -> None:
        live = side.live
        if live is None or live.code is None:
            return
        side.said_yes = side.said_yes or match
        if not match and self.unheard(side):
            side.left.add(side.swap)
        await self._press(
            side.sessions.answer_code(
                str(side.swap),
                match,
                viewer=cast(Any, SimpleNamespace(id="viewer")),
                chosen=[Chosen(kind="person", id="p1")],
            )
        )
        if not match:
            await asyncio.sleep(0.1)

    @rule(who=st.sampled_from((HOST, GUEST, STRANGER)))
    def take_what_is_offered(self, who: str) -> None:
        self.do(self._take(self.sides[who]))

    async def _take(self, side: _Side) -> None:
        if side.live is not None:
            await self._press(side.sessions.take(str(side.swap), Taken()))

    @rule(who=st.sampled_from((HOST, GUEST, STRANGER)))
    def end_it(self, who: str) -> None:
        side = self.sides[who]
        if side.live is not None:
            if self.unheard(side):
                side.left.add(side.swap)
            self.do(self._press(side.sessions.end(str(side.swap))))
            self.do(asyncio.sleep(0.1))

    @rule(fault=st.sampled_from(FAULTS), after=st.integers(min_value=0, max_value=6))
    def spoil_a_message(self, fault: str, after: int) -> None:
        self.net.faults = [*[None] * after, fault]

    @rule()
    def drop_every_connection(self) -> None:
        for wire in self.net.wires:
            wire.cut()
        self.do(asyncio.sleep(0.5))

    @rule(who=st.sampled_from((HOST, GUEST)))
    def a_tunnel_falls(self, who: str) -> None:
        if who not in self.net.down:
            self.net.fall(who)
            self.do(self._told_of_the_fall(who))

    async def _told_of_the_fall(self, who: str) -> None:
        tunnels = self.sides[who].tunnels
        if tunnels.port is not None:
            tunnels.forget()
            await tunnels.lost(TunnelError("The tunnel fell."))
        await asyncio.sleep(0.5)

    @rule()
    def the_tunnels_come_back(self) -> None:
        self.net.down.clear()
        self.do(asyncio.sleep(0.5))

    @precondition(lambda self: self.sides[HOST].tunnels.port is not None)
    @rule()
    def the_port_moves(self) -> None:
        tunnels, live = self.sides[HOST].tunnels, self.sides[HOST].live
        if isinstance(live, HostSession):
            self.do(self._press(tunnels.moved(tunnels.listen(live))))

    @rule(who=st.sampled_from((HOST, GUEST)), killed=st.booleans())
    def sift_starts_again(self, who: str, killed: bool) -> None:
        self.sides[who].left.add(self.sides[who].swap)
        self.do(self.sides[who].start_again(killed=killed))

    @rule(seconds=st.sampled_from((1, 4, 12, 40, 130)))
    def time_goes_by(self, seconds: int) -> None:
        self.do(asyncio.sleep(seconds))

    @invariant()
    def nothing_goes_before_both_agree(self) -> None:
        assert self.net.sins == []

    @invariant()
    def one_device_joins_and_sees_the_same_code(self) -> None:
        host = self.sides[HOST].live
        joined = [
            live
            for one in (GUEST, STRANGER)
            if (live := self.sides[one].live) is not None and live.code is not None
        ]
        assert len(joined) <= 1
        if host is not None and host.code is not None and joined:
            assert joined[0].code == host.code

    def teardown(self) -> None:
        try:
            if self.sides[HOST].swap is not None:
                self.do(self._all_heals())
        finally:
            self.do(self._put_away())

    async def _all_heals(self) -> None:
        self.net.faults, self.net.down = [], set()
        pairs = [self.sides[HOST], self.sides[GUEST], self.sides[STRANGER]]
        await asyncio.sleep(TOGETHER_AGAIN)
        host, joined = self.sides[HOST], self.joined()
        if self.met is not None and joined is not None:
            guest, swap = self.sides[joined], self.met[1]
            one, other = host.live, guest.sessions.live(swap)
            if one is not None and other is not None and other.cut_at is not None:
                await self._paste(guest, newest=True)
                await asyncio.sleep(1)
            if one is not None and other is not None:
                assert one.cut_at is None and other.cut_at is None, "they never meet again"
            elif host.swap not in host.left and swap not in guest.left:
                assert one is other, (
                    f"with the network well again the host {await host.reason() or 'goes on'}"
                    f" and the {joined} {await guest.reason(swap) or 'goes on'}"
                )
        for _ in range(3):
            for side in pairs:
                if side.live is not None and not side.said_yes:
                    await self._say(side, True)
                await self._take(side)
                await asyncio.sleep(2)
        waited = 0
        while waited < ALL_OVER and any(side.live is not None for side in pairs):
            await asyncio.sleep(20)
            waited += 20
        for side in pairs:
            assert side.live is None, f"the {side.name}'s swap never ends"
            assert all(run.done() for run in side.runs.values())
            assert side.tunnels.port is None, f"the {side.name} still listens"
        reasons = {side.name: await side.reason() for side in pairs if side.swap is not None}
        assert None not in reasons.values()
        if self.met is None or joined is None:
            assert reasons[HOST] != REASON_DONE
        else:
            ends = (reasons[HOST], await self.sides[joined].reason(self.met[1]))
            assert (ends[0] == REASON_DONE) == (ends[1] == REASON_DONE), ends
        left = [
            task.get_name() for task in asyncio.all_tasks() if task.get_name().startswith("swap.")
        ]
        assert left == []

    async def _put_away(self) -> None:
        mine = asyncio.current_task()
        for side in self.sides.values():
            live = side.live
            if isinstance(live, HostSession) and live.server is not None:
                live.server.close()
        left = [task for task in asyncio.all_tasks() if task is not mine and _of_a_swap(task)]
        for task in left:
            task.cancel()
        if left:
            await asyncio.wait(left, timeout=60)


def _of_a_swap(task: asyncio.Task[Any]) -> bool:
    return "sift.slices.swap" in str(getattr(task.get_coro(), "cr_code", "")).replace(
        "\\", "."
    ).replace("/", ".")


@pytest.fixture
def two_sifts_to_play(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    loop = _Hours()
    real: Any = Connection._execute
    real_connect: Any = Connection._connect

    async def execute(self: Any, fn: Any, *args: Any, **kwargs: Any) -> Any:
        loop.outside += 1
        try:
            return await real(self, fn, *args, **kwargs)
        finally:
            loop.outside -= 1

    async def connect(self: Any) -> Any:
        loop.outside += 1
        try:
            return await real_connect(self)
        finally:
            loop.outside -= 1

    async def dial(*args: Any, **kwargs: Any) -> Any:
        return await TwoSifts.net_now.dial(*args, **kwargs)

    monkeypatch.setattr(Connection, "_execute", execute)
    monkeypatch.setattr(Connection, "_connect", connect)
    monkeypatch.setattr(lock, "PSK_AVAILABLE", True)
    monkeypatch.setattr(lock, "dial", dial)
    monkeypatch.setattr(lock, "accept", _accept)
    monkeypatch.setattr(lock, "client_context", lambda secret, identity: (identity, secret))
    monkeypatch.setattr(lock, "server_context", lambda key_for: key_for)
    monkeypatch.setattr(handshake, "REJOIN_SECONDS", REJOINS_FOR)
    monkeypatch.setattr(tokens, "LIFETIME_SECONDS", TOKEN_LIVES)
    monkeypatch.setattr(last_words, "LAST_WORD_SECONDS", 60.0)
    monkeypatch.setattr(last_words, "DONE_HEARD_SECONDS", 20.0)
    asyncio.set_event_loop(loop)
    databases = {}
    for name in (HOST, GUEST, STRANGER):
        (tmp_path / name).mkdir()
        (tmp_path / name / "a.bin").write_bytes(BODY)
        databases[name] = loop.run_until_complete(_database(tmp_path / name / "sift.sqlite3"))
    TwoSifts.loop, TwoSifts.root, TwoSifts.databases = loop, tmp_path, databases
    try:
        yield
    finally:
        for database in databases.values():
            loop.run_until_complete(database.close())
        asyncio.set_event_loop(None)
        loop.close()


def _ends(two: TwoSifts) -> tuple[str | None, str | None]:
    ends = tuple(two.do(two.sides[one].reason()) for one in (HOST, GUEST))
    two.teardown()
    return cast(tuple[str | None, str | None], ends)


@pytest.mark.usefixtures("two_sifts_to_play")
@pytest.mark.parametrize("way", WAYS)
def test_a_line_that_drops_while_the_codes_show_brings_the_same_two_back(way: str) -> None:
    two = TwoSifts()
    two.start_a_swap(way=way, step="joined")
    code = cast(_Live, two.sides[HOST].live).code
    two.drop_every_connection()
    two.time_goes_by(seconds=12)
    two.one_device_joins_and_sees_the_same_code()
    assert code is not None and code == cast(_Live, two.sides[GUEST].live).code
    for who in (HOST, GUEST):
        two.compare_the_codes(who=who, match=True)
    for who in (HOST, GUEST):
        two.take_what_is_offered(who=who)
    two.time_goes_by(seconds=12)
    assert _ends(two) == (REASON_DONE, REASON_DONE)


@pytest.mark.usefixtures("two_sifts_to_play")
def test_an_answer_lost_as_the_joining_side_connects_is_asked_for_again() -> None:
    two = TwoSifts()
    two.start_a_swap(way="one", step="joined", fault="lost", after=5)
    assert cast(_Live, two.sides[GUEST].live).code is None
    two.time_goes_by(seconds=12)
    host, guest = (cast(_Live, two.sides[one].live) for one in (HOST, GUEST))
    assert host.code is not None and host.code == guest.code
    assert host.cut_at is None and guest.cut_at is None
    two.teardown()


@pytest.mark.usefixtures("two_sifts_to_play")
def test_a_swap_ended_while_it_still_connects_does_not_connect_after_all() -> None:
    told = set()
    for moment in range(40):
        two = TwoSifts()
        two.start_a_swap(way="one", step="started")
        two.pause = moment * LATENCY / 2
        two.paste_the_code(GUEST, newest=False)
        two.end_it(who=GUEST)
        two.time_goes_by(seconds=40)
        host = two.sides[HOST]
        told.add(two.do(host.reason()))
        assert two.met is None or host.live is None, f"ended {two.pause} s after the code"
        assert _ends(two)[1] == ENDED_BY_YOU
    assert ENDED_BY_THEM in told


@pytest.mark.usefixtures("two_sifts_to_play")
@pytest.mark.parametrize(
    ("step", "breaks", "ends"),
    [
        ("host agreed", None, (LOST, ENDED_BY_THEM)),
        ("guest agreed", None, (ENDED_BY_THEM, LOST)),
        ("agreed", HOST, (LOST, ENDED_BY_THEM)),
        ("agreed", GUEST, (ENDED_BY_THEM, LOST)),
    ],
)
def test_a_side_that_gives_up_while_the_line_works_says_so(
    step: str, breaks: str | None, ends: tuple[str, str]
) -> None:
    two = TwoSifts()
    two.start_a_swap(way="one", step=step, breaks=breaks)
    two.time_goes_by(seconds=130)
    assert _ends(two) == ends


@pytest.mark.usefixtures("two_sifts_to_play")
def test_no_order_of_presses_losses_and_restarts_leaves_the_two_sides_apart() -> None:
    run_state_machine_as_test(
        TwoSifts,
        settings=settings(
            max_examples=80,
            stateful_step_count=25,
            deadline=None,
            suppress_health_check=list(HealthCheck),
        ),
    )
