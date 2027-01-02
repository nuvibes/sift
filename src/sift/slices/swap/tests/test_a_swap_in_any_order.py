# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import json
import random
import selectors
from collections import Counter
from collections.abc import AsyncIterator, Callable, Coroutine, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, cast

import pytest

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
READS_A_CODE = 3.0
WINDS_DOWN = 120.0
A_GAME_AT_MOST = 20_000.0
A_MOMENT = 1e-6
TOKEN_LIVES = 400
REJOINS_FOR = 300
TOGETHER_AGAIN = 90.0
ALL_OVER = 2 * (TOKEN_LIVES + REJOINS_FOR)
HOST, GUEST, STRANGER = "host", "guest", "stranger"
WAYS = ("one", "both", "receive")
STEPS = ("started", "joined", "host agreed", "guest agreed", "agreed", "taken")
FAULTS = ("lost", "doubled", "late", "swapped", "cut", "silent")
JOINING = ("commit", "host's key", "guest's key", "sig", "control", "joined")
AGREED = ("matched", "offer", "diff", "done", "bye")
ENDINGS = ("done", "lost", "refused", "ended by you", "ended by them", "expired", "not taken")


def _named(data: bytes) -> str:
    if data[4:5] != b"{":
        return "a piece"
    said = json.loads(data[4:])
    if "key" in said:
        return "guest's key" if "sig" in said else "host's key"
    known = (*JOINING, *AGREED, "end", "stream", "ping", "busy", "moved", "last", "refused")
    return next((one for one in known if one in said), "about a file")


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
        self.deaf = False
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
        if not self.silent and not self.other(end).deaf:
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
            else:
                self.net.unheard(_named(data))

        self._later(to, put, after)

    def carry(self, sender: _End, data: bytes) -> None:
        name = _named(data)
        self.net.heard(self.sides[0], self.sides[sender.number], name)
        to = self.other(sender)
        if sender.gone or self.silent or to.deaf:
            self.net.unheard(name)
            return
        fault = self.net.spoiled(name)
        if fault in ("cut", "silent", "lost", "swapped"):
            self.net.unheard(name)
        if fault == "cut":
            self.cut()
        elif fault == "silent":
            self.silent = True
        elif fault == "lost":
            to.deaf = True
        elif fault == "swapped":
            to.held = data
        else:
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
    def __init__(
        self, agreed: Callable[[], bool], they_meet: Callable[[str], None], played: Counter[str]
    ) -> None:
        self.played = played
        self.agreed = agreed
        self.they_meet = they_meet
        self.down: set[str] = set()
        self.hosting: dict[int, tuple[str, HostSession]] = {}
        self.wires: list[_Wire] = []
        self.spoil: tuple[str, str] | None = None
        self.end_unheard = False
        self.ended_alone: set[str] = set()
        self.ports = 40_000
        self.sins: list[str] = []

    def spoiled(self, name: str) -> str | None:
        if self.spoil is None or self.spoil[1] != name:
            return None
        (fault, _), self.spoil = self.spoil, None
        self.played[f"{name} {fault}"] += 1
        return fault

    def unheard(self, name: str) -> None:
        self.end_unheard = self.end_unheard or name == "end"

    def heard(self, joiner: str, side: str, name: str) -> None:
        if name == "joined":
            self.they_meet(joiner)
        if name in ("offer", "diff", "stream", "a piece", "about a file") and not self.agreed():
            self.sins.append(f"{side} sent {name} before both had said the codes match")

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
            _, going = await asyncio.wait(self.runs.values(), timeout=WINDS_DOWN)
            assert killed or not going, f"the {self.name}'s swap does not end as Sift closes"
        if live is not None and killed:
            left = [task for task in live.tasks if not task.done()]
            for task in left:
                task.cancel()
            if left:
                await asyncio.wait(left, timeout=WINDS_DOWN)
            if isinstance(live, HostSession) and live.server is not None:
                live.server.close()
        self.runs.clear()
        self.tunnels.forget()
        self.sessions = self.a_sift()
        await self.sessions.settle_after_restart()


class TwoSifts:
    loop: ClassVar[_Hours]
    root: ClassVar[Path]
    databases: ClassVar[dict[str, Database]]
    net_now: ClassVar[_Net]
    played: ClassVar[Counter[str]]

    def __init__(self) -> None:
        self.net = TwoSifts.net_now = _Net(self.agreed, self.they_meet, self.played)
        self.sides: dict[str, _Side] = {}
        self.token = ""
        self.way = "one"
        self.pause = 0.5
        self.met: tuple[str, str] | None = None
        self.do(self._empty())

    def do(self, work: Coroutine[Any, Any, Any]) -> Any:
        return self.loop.run_until_complete(asyncio.wait_for(work, A_GAME_AT_MOST))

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
        else:
            self.played[f"back {'after' if self.agreed() else 'before'} both agreed"] += 1

    def alone(self, side: _Side) -> bool:
        return side.live is None or side.live.control is None

    async def _press(self, press: Coroutine[Any, Any, Any]) -> Any:
        try:
            done = await press
        except SwapRefused as refused:
            done = refused
        await asyncio.sleep(self.pause)
        return done

    def start_a_swap(
        self,
        way: str,
        step: str,
        fault: str | None = None,
        on: str = "joined",
        pause: float = 0.5,
        breaks: str | None = None,
    ) -> None:
        self.way = way
        if breaks is not None:
            self.sides[breaks].breaks = True
        self.net.spoil = None if fault is None else (fault, on)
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
            self.played["a code refused"] += 1
            return
        assert before in (None, said)
        if before is None:
            side.swap = said

    def compare_the_codes(self, who: str, match: bool) -> None:
        self.do(self._say(self.sides[who], match))

    async def _say(self, side: _Side, match: bool) -> None:
        await asyncio.sleep(READS_A_CODE)
        live = side.live
        if live is None or live.code is None:
            return
        side.said_yes = side.said_yes or match
        if not match and self.alone(side):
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

    def take_what_is_offered(self, who: str) -> None:
        self.do(self._take(self.sides[who]))

    async def _take(self, side: _Side) -> None:
        if side.live is not None:
            await self._press(side.sessions.take(str(side.swap), Taken()))

    def end_it(self, who: str) -> None:
        side = self.sides[who]
        if side.live is not None:
            if self.alone(side):
                side.left.add(side.swap)
            self.do(self._press(side.sessions.end(str(side.swap))))
            self.do(asyncio.sleep(0.1))

    def spoil_a_message(self, fault: str, on: str) -> None:
        self.net.spoil = (fault, on)

    def drop_every_connection(self) -> None:
        for wire in self.net.wires:
            wire.cut()
        self.do(asyncio.sleep(0.5))

    def a_tunnel_falls(self, who: str) -> None:
        if who not in self.net.down:
            self.net.fall(who)
            self.played[f"the {who}'s tunnel falls"] += 1
            self.do(self._told_of_the_fall(who))

    async def _told_of_the_fall(self, who: str) -> None:
        tunnels = self.sides[who].tunnels
        if tunnels.port is not None:
            tunnels.forget()
            await tunnels.lost(TunnelError("The tunnel fell."))
        await asyncio.sleep(0.5)

    def the_tunnels_come_back(self) -> None:
        self.net.down.clear()
        self.do(asyncio.sleep(0.5))

    def the_port_moves(self) -> None:
        tunnels, live = self.sides[HOST].tunnels, self.sides[HOST].live
        if isinstance(live, HostSession) and tunnels.port is not None:
            self.played["the port moves" + (" while cut" if live.cut_at is not None else "")] += 1
            self.do(self._press(tunnels.moved(tunnels.listen(live))))

    def sift_starts_again(self, who: str, killed: bool) -> None:
        if killed or self.alone(self.sides[who]):
            self.sides[who].left.add(self.sides[who].swap)
        if self.sides[who].live is not None:
            self.played[f"the {who} {'killed' if killed else 'closed'}"] += 1
        self.do(self.sides[who].start_again(killed=killed))

    def time_goes_by(self, seconds: int) -> None:
        self.do(asyncio.sleep(seconds))

    def nothing_goes_before_both_agree(self) -> None:
        assert self.net.sins == []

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
            self.do(self.put_away())

    async def _all_heals(self) -> None:
        self.net.spoil, self.net.down = None, set()
        pairs = [self.sides[HOST], self.sides[GUEST], self.sides[STRANGER]]
        await asyncio.sleep(TOGETHER_AGAIN)
        host, joined = self.sides[HOST], self.joined()
        if self.met is not None and joined is not None:
            guest, swap = self.sides[joined], self.met[1]
            one, other = host.live, guest.sessions.live(swap)
            if one is not None and other is not None and other.cut_at is not None:
                await self._paste(guest, newest=True)
                await asyncio.sleep(5)
                one, other = host.live, guest.sessions.live(swap)
            if one is not None and other is not None:
                assert one.cut_at is None and other.cut_at is None, "they never meet again"
            elif (
                not self.net.end_unheard
                and not {host.swap, swap} & self.net.ended_alone
                and host.swap not in host.left
                and swap not in guest.left
            ):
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
        self.played.update(f"ends {reason}" for reason in reasons.values())
        if self.met is None or joined is None:
            assert reasons[HOST] != REASON_DONE
        else:
            ends = (reasons[HOST], await self.sides[joined].reason(self.met[1]))
            pressed_or_killed = ENDED_BY_YOU in ends or any(
                swap in side.left
                for side, swap in ((host, host.swap), (self.sides[joined], self.met[1]))
            )
            assert pressed_or_killed or (ends[0] == REASON_DONE) == (ends[1] == REASON_DONE), ends
        left = [
            task.get_name() for task in asyncio.all_tasks() if task.get_name().startswith("swap.")
        ]
        assert left == []

    async def put_away(self) -> None:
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


def _noting_who_was_alone(end: Any) -> Any:
    async def noted(live: _Live, reason: str, **how: Any) -> None:
        if live.reason is None and live.cut_at is not None and live.connected.done():
            TwoSifts.net_now.ended_alone.add(live.id)
        await end(live, reason, **how)

    return noted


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
    monkeypatch.setattr(_Live, "end", _noting_who_was_alone(_Live.end))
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
    TwoSifts.played = Counter()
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
    two.start_a_swap(way="one", step="joined", fault="lost", on="joined")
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
def test_an_end_in_the_moment_it_connects_starts_nothing() -> None:
    two = TwoSifts()
    two.start_a_swap(way="one", step="started")
    guest = two.sides[GUEST]
    move = guest.sessions.store.move

    async def moved_as_it_ends(swap: str, state: str, **more: Any) -> bool:
        done = await move(swap, state, **more)
        await cast(_Live, guest.sessions.live(swap)).end(ENDED_BY_YOU)
        return done

    guest.sessions.store.move = moved_as_it_ends  # type: ignore[assignment,method-assign]
    two.paste_the_code(GUEST, newest=False)
    two.time_goes_by(seconds=12)

    assert guest.live is None and two.do(guest.reason()) == ENDED_BY_YOU
    assert _ends(two) == (ENDED_BY_THEM, ENDED_BY_YOU)


@pytest.mark.usefixtures("two_sifts_to_play")
@pytest.mark.parametrize(
    ("who", "ends"),
    [(HOST, (ENDED_BY_YOU, ENDED_BY_THEM)), (GUEST, (ENDED_BY_THEM, ENDED_BY_YOU))],
)
def test_an_end_while_a_file_moves_is_heard_by_the_other(who: str, ends: tuple[str, str]) -> None:
    two = TwoSifts()
    two.start_a_swap(way="one", step="taken", fault="late", on="a piece")
    assert cast(_Live, two.sides[GUEST].live).moving
    two.end_it(who=who)
    two.time_goes_by(seconds=12)
    assert _ends(two) == ends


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


def _never_played(must: set[str]) -> list[str]:
    return sorted(one for one in must if not TwoSifts.played[one])


@pytest.mark.usefixtures("two_sifts_to_play")
@pytest.mark.parametrize("fault", FAULTS)
def test_each_message_spoiled_leaves_both_sides_knowing(fault: str) -> None:
    apart = []
    for on in (*JOINING, *AGREED, "end"):
        for way in WAYS:
            two = TwoSifts()
            two.start_a_swap(way=way, step="agreed" if on == "end" else "taken", fault=fault, on=on)
            if on == "end":
                two.end_it(who=HOST)
            two.time_goes_by(seconds=12)
            try:
                two.nothing_goes_before_both_agree()
                two.teardown()
            except AssertionError as wrong:
                apart.append(f"{on} {fault}, {way} way: {str(wrong).splitlines()[0]}")

    assert apart == []
    assert _never_played({f"{on} {fault}" for on in (*JOINING, *AGREED, "end")}) == []


Step = tuple[str, dict[str, Any]]


def _a_game(number: int) -> list[Step]:
    draw = random.Random(number)
    guests = (GUEST, GUEST, GUEST, STRANGER)
    first = {
        "way": draw.choice(WAYS),
        "step": draw.choice(STEPS),
        "fault": draw.choice((None, *FAULTS)),
        "on": draw.choice((*JOINING, *AGREED)),
        "pause": draw.choice((0.5, 0.0, 0.03, 0.1)),
        "breaks": draw.choice((None, None, None, None, HOST, GUEST)),
    }
    rules: tuple[Callable[[], Step], ...] = (
        lambda: ("paste_the_code", {"who": draw.choice(guests), "newest": draw.random() < 0.5}),
        lambda: (
            "compare_the_codes",
            {"who": draw.choice((HOST, *guests)), "match": draw.random() < 0.8},
        ),
        lambda: ("take_what_is_offered", {"who": draw.choice((HOST, *guests))}),
        lambda: ("end_it", {"who": draw.choice((HOST, *guests))}),
        lambda: (
            "spoil_a_message",
            {
                "fault": draw.choice(FAULTS),
                "on": draw.choice(("control", "joined", *AGREED, "end")),
            },
        ),
        lambda: ("drop_every_connection", {}),
        lambda: ("a_tunnel_falls", {"who": draw.choice((HOST, GUEST))}),
        lambda: ("the_tunnels_come_back", {}),
        lambda: ("the_port_moves", {}),
        lambda: (
            "sift_starts_again",
            {"who": draw.choice((HOST, GUEST)), "killed": draw.random() < 0.5},
        ),
        lambda: ("time_goes_by", {"seconds": draw.choice((1, 4, 12, 40, 130))}),
    )
    weights = (4, 5, 4, 1, 3, 3, 2, 3, 2, 1, 4)
    steps = [rule() for rule in draw.choices(rules, weights, k=draw.randint(1, 12))]
    return [("start_a_swap", first), *steps]


def _what_goes_wrong(steps: list[Step]) -> str | None:
    two = TwoSifts()
    try:
        for name, given in steps:
            getattr(two, name)(**given)
            two.nothing_goes_before_both_agree()
            two.one_device_joins_and_sees_the_same_code()
    except (AssertionError, TimeoutError) as wrong:
        two.do(two.put_away())
        return f"{type(wrong).__name__}: {wrong}"
    try:
        two.teardown()
    except (AssertionError, TimeoutError) as wrong:
        return f"{type(wrong).__name__}: {wrong}"
    return None


def _play(games: Iterable[int]) -> None:
    for number in games:
        steps = _a_game(number)
        wrong = _what_goes_wrong(steps)
        if wrong is None:
            continue
        for at in reversed(range(1, len(steps))):
            shorter = steps[:at] + steps[at + 1 :]
            if (still := _what_goes_wrong(shorter)) is not None:
                steps, wrong = shorter, still
        told = "\n".join(f"  {name} {given}" for name, given in steps)
        pytest.fail(f"game {number}, as short as it gets:\n{told}\n{wrong}")


def _begun(way: str, step: str, **more: Any) -> Step:
    return ("start_a_swap", {"way": way, "step": step, **more})


@pytest.mark.usefixtures("two_sifts_to_play")
@pytest.mark.parametrize(
    "steps",
    [
        pytest.param(
            [
                _begun("both", "agreed", fault="silent", on="offer", pause=0.1, breaks=HOST),
                ("the_port_moves", {}),
            ],
            id="the host fails as the other comes back",
        ),
        pytest.param(
            [
                _begun("receive", "guest agreed", fault="silent", on="control", pause=0.03),
                ("a_tunnel_falls", {"who": HOST}),
            ],
            id="the host's tunnel falls as the other connects",
        ),
        pytest.param(
            [
                _begun("one", "started"),
                ("a_tunnel_falls", {"who": HOST}),
                ("the_tunnels_come_back", {}),
                ("time_goes_by", {"seconds": 40}),
                ("paste_the_code", {"who": GUEST, "newest": True}),
            ],
            id="the host's tunnel fell before anyone joined",
        ),
        pytest.param(
            [
                _begun("receive", "started"),
                ("spoil_a_message", {"fault": "silent", "on": "joined"}),
                ("paste_the_code", {"who": GUEST, "newest": False}),
                ("the_port_moves", {}),
            ],
            id="a first line on which nothing was ever heard",
        ),
        pytest.param(
            [
                _begun("receive", "taken", fault="late", on="diff", pause=0.1),
                ("sift_starts_again", {"who": HOST, "killed": False}),
            ],
            id="Sift closes as the files begin to move",
        ),
        pytest.param(
            [
                _begun("one", "taken", fault="silent", on="done"),
                ("a_tunnel_falls", {"who": HOST}),
                ("time_goes_by", {"seconds": 12}),
            ],
            id="the line dies as the last word is said",
        ),
    ],
)
def test_a_game_that_once_left_the_two_sides_apart(steps: list[Step]) -> None:
    assert _what_goes_wrong(steps) is None


@pytest.mark.usefixtures("two_sifts_to_play")
def test_no_order_of_presses_losses_and_restarts_leaves_the_two_sides_apart() -> None:
    _play(range(200))

    must = {
        *(f"ends {reason}" for reason in ENDINGS),
        *(f"the {who} {how}" for who in (HOST, GUEST) for how in ("closed", "killed")),
        *(f"the {who}'s tunnel falls" for who in (HOST, GUEST)),
        "back before both agreed",
        "back after both agreed",
        "the port moves",
        "the port moves while cut",
        "a code refused",
    }
    assert _never_played(must) == []
