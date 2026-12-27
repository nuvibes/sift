# SPDX-License-Identifier: AGPL-3.0-or-later
"""How long each screen takes after the path between two Sifts drops, timed against what it
promises: the host shows a new token once it has waited `REHOST_AFTER_SECONDS`, the guest asks for
it `REJOIN_AFTER_SECONDS` after the drop and goes on asking while it dials, and a pasted token
that reaches nothing is said within one dial.

A host and a guest on loopback, the guest's tunnel the session tests' own proxy. Every wait the
sessions keep is shortened by one factor. What is held is the order the two sides' own waits end
in against the promise's, on the one loop, so a machine that stalls delays both alike.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
from pathlib import Path
from typing import Any

import pytest

from sift.slices.swap import lock
from sift.slices.swap.handshake import (
    HELLO_WAIT_SECONDS,
    REDIAL_GAP_MOST,
    REHOST_AFTER_SECONDS,
    REJOIN_AFTER_SECONDS,
    RETRY_SECONDS,
    WATCHDOG_SECONDS,
)
from sift.slices.swap.host import HostSession
from sift.slices.swap.models import Diff, Offer, OfferedFile, OfferScreen
from sift.slices.swap.tests.test_rejoin import _Moving
from sift.slices.swap.tests.test_session import (
    _MASTER,
    _Context,
    _database,
    _Egress,
    _needs_psk,
    _Proxy,
    _sessions,
    _start_host,
    _until,
)

#: Real seconds per second the sessions promise.
_SCALE = 0.05

#: The guest's screen asks once its wait from the drop is over, the half minute past it being a
#: dial under way and the time to notice the cut; the host's shows a token once its own is, the
#: few seconds over it being the new hosting's own.
_GUEST_ASKS_WITHIN = REJOIN_AFTER_SECONDS + 30.0
_HOST_SHOWS_WITHIN = REHOST_AFTER_SECONDS + 5.0

#: One dial's limit, and a moment for the screen to say it.
_PASTE_SAID_WITHIN = 15.0


async def _pass(seconds: float) -> None:
    """`seconds` of the sessions' time, a moment the machine stalled counted as two at most."""
    loop = asyncio.get_running_loop()
    left = seconds * _SCALE
    while left > 0:
        since = loop.time()
        await asyncio.sleep(_SCALE)
        left -= min(loop.time() - since, 2 * _SCALE)


class _Dropping(_Proxy):
    """The guest's tunnel, until the path drops: then what is open carries nothing and stays
    open, and a dial is taken and never answered, as a forwarded port that reaches nothing, or
    with `refuses` is turned away immediately, as a port nobody forwards."""

    def __init__(self, hoster: Any, *, refuses: bool) -> None:
        super().__init__(hoster)
        self.refuses = refuses
        self.dropped = asyncio.Event()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self.dropped.is_set():
            if self.refuses:
                writer.close()
                return
            await asyncio.Event().wait()
        head = await reader.readuntil(b"\r\n\r\n")
        up_reader, up_writer = await asyncio.open_connection("127.0.0.1", self.hoster.target)
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()
        self.targets.append(head.split(b"\r\n", 1)[0])

        async def pump(source: asyncio.StreamReader, sink: asyncio.StreamWriter) -> None:
            while data := await source.read(1 << 16):
                if self.dropped.is_set():
                    continue
                sink.write(data)
                await sink.drain()

        with contextlib.suppress(ConnectionError, OSError):
            await asyncio.gather(pump(reader, up_writer), pump(up_reader, writer))


@pytest.mark.integration
@_needs_psk
@pytest.mark.parametrize("refuses", [False, True], ids=["silent", "refused"])
async def test_after_the_path_drops_the_guest_asks_for_a_new_token_and_the_host_shows_one_in_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refuses: bool
) -> None:
    # A dial's own limit, shortened with the rest: a dial into a dead port waits it out.
    monkeypatch.setattr(lock, "dial", functools.partial(lock.dial, seconds=10.0 * _SCALE))
    timing: dict[str, Any] = {
        "watchdog_seconds": WATCHDOG_SECONDS * _SCALE,
        "ping_seconds": 2.0 * _SCALE,
        "retry_seconds": RETRY_SECONDS * _SCALE,
        "rehost_after": REHOST_AFTER_SECONDS * _SCALE,
        "rejoin_after": REJOIN_AFTER_SECONDS * _SCALE,
        "redial_gap_most": REDIAL_GAP_MOST * _SCALE,
        "hello_wait": HELLO_WAIT_SECONDS * _SCALE,
    }
    offer = Offer(files=[OfferedFile(key="k", size=4, identity="i", kind="video", title="one")])

    async def make_offer(*_args: object, **_kwargs: object) -> Offer:
        return offer

    async def path_of(_viewer: object, _key: str) -> Path:
        return tmp_path / "one.bin"

    async def assess(arrived: Offer, _device: str) -> Any:
        return OfferScreen(layout="rows"), lambda _taken: Diff(wanted=["k"], people={})

    hoster = _Moving()
    proxy = _Dropping(hoster, refuses=refuses)
    await proxy.start()
    host_db = await _database(tmp_path / "host.sqlite3")
    guest_db = await _database(tmp_path / "guest.sqlite3")
    host = _sessions(
        host_db, tmp_path / "h", hoster=hoster, make_offer=make_offer, path_of=path_of, **timing
    )
    guest = _sessions(guest_db, tmp_path / "g", egress=_Egress(proxy.url), assess=assess, **timing)
    tasks: list[asyncio.Task[Any]] = []
    try:
        started = await _start_host(host)
        joined = await guest.join(
            viewer_id="viewer",
            token_text=started.token.text,
            dest_folder_id="folder",
            master_key=_MASTER,
        )
        tasks = [
            asyncio.create_task(host.run(_Context(started.session_id, tmp_path / "hw"))),  # type: ignore[arg-type]
            asyncio.create_task(guest.run(_Context(joined, tmp_path / "gw"))),  # type: ignore[arg-type]
        ]
        await _until(lambda: (f := host.facts(started.session_id)) is not None and f.code)
        await _until(lambda: (f := guest.facts(joined)) is not None and f.code)
        await host.answer_code(started.session_id, True)
        await guest.answer_code(joined, True)
        # Both looking at what is offered when the path drops.
        await _until(lambda: (f := guest.facts(joined)) is not None and f.screen)
        await asyncio.sleep(5 * timing["ping_seconds"])

        hosted = host.live(started.session_id)
        assert isinstance(hosted, HostSession)

        def guest_asks() -> bool:
            extras = guest.extras(joined)
            live = guest.live(joined)
            return bool(extras and live and live.cut_at and extras.retry_at is None)

        def host_shows() -> bool:
            return hosted.token is not None and hosted.token.port != started.token.port

        async def the_guest_in_time() -> None:
            asking = asyncio.create_task(_until(guest_asks))
            promised = asyncio.create_task(_pass(_GUEST_ASKS_WITHIN))
            await asyncio.wait({asking, promised}, return_when=asyncio.FIRST_COMPLETED)
            promised.cancel()
            assert asking.done(), "the guest was still dialling"
            await asking
            assert host_shows(), "the guest asked for a token the host did not have yet"
            # Still dialling, and a dial under way does not take the question back.
            for _ in range(20):
                assert guest_asks(), "the question went away while a dial was under way"
                await asyncio.sleep(_SCALE)

        async def the_host_in_time() -> None:
            await _until(lambda: hosted._rehosted_for is not None)
            stale = host.facts(started.session_id)
            assert stale is not None and stale.token is None, "a token for the old port is shown"
            # The host's own wait begins in the loop's next turn, so this one ends after it.
            await asyncio.sleep(0)
            await asyncio.sleep(_HOST_SHOWS_WITHIN * _SCALE)
            assert hoster.stopped, "the host was still waiting on the old port"
            await _until(host_shows)
            fresh = host.facts(started.session_id)
            assert fresh is not None and hosted.token is not None
            assert fresh.token == hosted.token.text

        async def a_dead_paste_said_in_time() -> None:
            await guest.join(
                viewer_id="viewer",
                token_text=started.token.text,
                dest_folder_id="folder",
                master_key=_MASTER,
            )
            saying = asyncio.create_task(
                _until(lambda: (e := guest.extras(joined)) is not None and e.token_missed)
            )
            promised = asyncio.create_task(_pass(_PASTE_SAID_WITHIN))
            await asyncio.wait({saying, promised}, return_when=asyncio.FIRST_COMPLETED)
            promised.cancel()
            assert saying.done(), "nothing said of the pasted token"
            await saying

        proxy.dropped.set()
        await asyncio.gather(the_guest_in_time(), the_host_in_time())
        await a_dead_paste_said_in_time()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if proxy.server is not None:
            proxy.server.close()
        await host_db.close()
        await guest_db.close()
