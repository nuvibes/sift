# SPDX-License-Identifier: AGPL-3.0-or-later
"""A swap that sends and receives, on loopback: a real host and a real guest, each offering, each
answering the other's offer, each landing what it took, at the same time.

Every rule of a swap one way, held in the direction from the guest to the host as well: a file
with a place arrives stripped, Do not swap keeps a file out of the guest's offer, a side asks only
for what it does not already hold, each arrival names the device it came from, a cut part-way is
joined again and both directions finish, and End ends both sides. And the shape both devices must
know: an older guest is turned away in words before anything is named, and a host's hello in a swap
one way carries only the fields it always has.

Nothing leaves this machine: the session tests' own fakes (a host "tunnel" nobody dials and a
CONNECT proxy on loopback), as `test_session.py` uses them.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel import places
from sift.kernel.access import Repository
from sift.kernel.access import sentences as say
from sift.kernel.vocabulary import VIA_SWAP
from sift.slices.swap import handshake, transfer
from sift.slices.swap import receiving as receiving_side
from sift.slices.swap import session as swap
from sift.slices.swap.ingest import LandingSession
from sift.slices.swap.models import Chosen, Diff, Offer, OfferedFile, OfferScreen
from sift.slices.swap.offer import offer_for
from sift.slices.swap.router import _directions
from sift.slices.swap.session import LiveFacts, SwapRefused, SwapSessions, Taken
from sift.slices.swap.store import SessionRow, SessionStore, count_landed_on
from sift.slices.swap.tests.test_offer import Library, _NoFilters, library  # noqa: F401
from sift.slices.swap.tests.test_sending import _SETTINGS, _picture
from sift.slices.swap.tests.test_session import (
    _MASTER,
    WITHIN,
    _Context,
    _database,
    _Egress,
    _host_rig,
    _Hoster,
    _needs_psk,
    _Proxy,
    _sessions,
    _until,
)
from sift.slices.swap.transfer import CHUNK_SIZE, Prepared
from sift.testing.eventually import EVENTUALLY_SECONDS, until

pytestmark = pytest.mark.integration

#: Who pressed on each side. The host's is the row the session's start goes on the ledger under.
HOST_VIEWER: Any = SimpleNamespace(id="viewer")
GUEST_VIEWER: Any = SimpleNamespace(id="admin")


async def _as_it_is(source: Path, workdir: Path) -> Prepared:
    """A copy, unstripped: the strip is proven in `test_transfer.py`, so the bytes are known."""

    def run() -> Prepared:
        workdir.mkdir(parents=True, exist_ok=True)
        target = workdir / (source.name + ".strip")
        shutil.copyfile(source, target)
        return Prepared(target, target.stat().st_size, transfer.digest_file(target))

    return await asyncio.to_thread(run)


def _offer_of(files: dict[str, Path]) -> Offer:
    return Offer(
        files=[
            OfferedFile(
                key=key, size=path.stat().st_size, identity=f"id-{key}", kind="image", title=key
            )
            for key, path in files.items()
        ]
    )


@dataclass
class _Side:
    """One device: its sessions, what it landed, and the landing handed each file."""

    sessions: SwapSessions
    landed: dict[str, bytes] = field(default_factory=dict)
    landings: list[LandingSession] = field(default_factory=list)
    offers_made: list[tuple[Any, list[Chosen], str | None]] = field(default_factory=list)
    id: str = ""
    task: asyncio.Task[None] | None = None

    def facts(self) -> LiveFacts:
        return self.sessions.facts(self.id) or LiveFacts(None, None, 0, 0, None, None, 0)

    async def row(self) -> SessionRow:
        row = await self.sessions.row(self.id)
        assert row is not None
        return row


@dataclass
class _Rig:
    host: _Side
    guest: _Side
    proxy: _Proxy
    host_device: str = ""

    async def connected(self) -> str:
        """Both sides past the hello, showing one code."""
        await _until(lambda: self.host.facts().code and self.guest.facts().code)
        assert self.host.facts().code == self.guest.facts().code
        return str(self.host.facts().code)

    async def both_match(self, chosen: list[Chosen]) -> None:
        """They match on both sides, the guest's with what it sends; and both offer screens."""
        await self.host.sessions.answer_code(self.host.id, True)
        await self.guest.sessions.answer_code(
            self.guest.id, True, viewer=GUEST_VIEWER, chosen=chosen
        )
        await _until(lambda: self.host.facts().screen and self.guest.facts().screen)

    async def finished(self) -> None:
        assert self.host.task is not None and self.guest.task is not None
        await asyncio.wait_for(asyncio.gather(self.host.task, self.guest.task), 30)


def _wants(holds: set[str]) -> Callable[[Offer, str], Any]:
    """An offer screen's reading: every file offered but those this side already holds (the
    dedup rule, which `test_diff.py` proves) and those unticked."""

    async def assess(arrived: Offer, _device: str) -> tuple[OfferScreen, Callable[[Taken], Diff]]:
        def answer(taken: Taken) -> Diff:
            keys = [
                one.key
                for one in arrived.files
                if one.key not in holds and one.key not in taken.unticked
            ]
            return Diff(wanted=keys, people={})

        return OfferScreen(layout="rows"), answer

    return assess


@asynccontextmanager
async def _both_ways(
    tmp_path: Path,
    host_files: dict[str, Path],
    guest_files: dict[str, Path],
    *,
    host_holds: set[str] | None = None,
    guest_offer: Callable[..., Any] | None = None,
    guest_path: Callable[..., Any] | None = None,
    guest_prepare: Callable[..., Any] = _as_it_is,
    proxy_of: Callable[[_Hoster], _Proxy] = _Proxy,
    receive: bool = False,
    **kwargs: Any,
) -> AsyncIterator[_Rig]:
    """A host that pressed Start under Send and receive, and a guest that joined it, both running.
    Each lands what it takes as the real landing does: counted on its own row in a transaction."""
    host_db = await _database(tmp_path / "host.sqlite3")
    guest_db = await _database(tmp_path / "guest.sqlite3")
    hoster = _Hoster()
    proxy = proxy_of(hoster)
    await proxy.start()
    sides: list[_Side] = []

    def lands_on(index: int) -> Callable[..., Any]:
        async def land(session: LandingSession, received: Any, *, ctx: Any) -> None:
            side = sides[index]
            assert received.key in session.wanted
            side.landings.append(session)
            side.landed[received.key] = await asyncio.to_thread(received.staged.read_bytes)
            async with side.sessions.store.database.write() as connection:
                await count_landed_on(connection, session.id)

        return land

    def offers(files: dict[str, Path], index: int) -> Callable[..., Any]:
        async def make_offer(
            viewer: Any, chosen: Any, share_boxes: bool, model: str | None = None
        ) -> Offer:
            sides[index].offers_made.append((viewer, list(chosen), model))
            return _offer_of(files)

        return make_offer

    def paths(files: dict[str, Path]) -> Callable[..., Any]:
        async def path_of(_viewer: object, key: str) -> Path | None:
            return files.get(key)

        return path_of

    async def face_model() -> str:
        return "model-a"

    host = _Side(
        _sessions(
            host_db,
            tmp_path / "h",
            hoster=hoster,
            make_offer=offers(host_files, 0),
            path_of=paths(host_files),
            assess=_wants(host_holds or set()),
            land=lands_on(0),
            face_model=face_model,
            **kwargs,
        )
    )
    guest = _Side(
        _sessions(
            guest_db,
            tmp_path / "g",
            egress=_Egress(proxy.url),
            make_offer=guest_offer or offers(guest_files, 1),
            path_of=guest_path or paths(guest_files),
            prepare=guest_prepare,
            assess=_wants(set()),
            land=lands_on(1),
            **kwargs,
        )
    )
    sides.extend([host, guest])
    rig = _Rig(host, guest, proxy)
    try:
        started = await host.sessions.start(
            viewer=HOST_VIEWER,
            chosen=[] if receive else [Chosen(kind="person", id="host-person")],
            tunnel_id="tunnel-host",
            share_boxes=True,
            master_key=_MASTER,
            two_way=True,
            receive=receive,
            dest_folder_id="host-folder",
        )
        rig.host_device = started.token.host_device
        host.id = started.session_id
        guest.id = await guest.sessions.join(
            viewer_id="admin",
            token_text=started.token.text,
            dest_folder_id="guest-folder",
            master_key=_MASTER,
        )
        host.task = asyncio.create_task(host.sessions.run(_Context(host.id, tmp_path / "hw")))  # type: ignore[arg-type]
        guest.task = asyncio.create_task(guest.sessions.run(_Context(guest.id, tmp_path / "gw")))  # type: ignore[arg-type]
        yield rig
    finally:
        for side in sides:
            if side.id and side.sessions.live(side.id) is not None:
                await side.sessions.end(side.id)
            if side.task is not None:
                with suppress(Exception, asyncio.CancelledError):
                    await asyncio.wait_for(side.task, EVENTUALLY_SECONDS)
        if proxy.server is not None:
            proxy.server.close()
        await host_db.close()
        await guest_db.close()


def _arrival_line(landing: LandingSession) -> str:
    """The History line the landing writes for a file that arrived in this session."""
    payload = {"device": landing.peer_device, "session": landing.short_id}
    return say.text_of(say.feed_line("added", by="Sift", payload=payload, task=VIA_SWAP).pieces)


# --- a whole swap both ways --------------------------------------------------------------------


@_needs_psk
async def test_both_ways_each_side_lands_what_it_took_and_no_place_leaves_either_way(
    tmp_path: Path,
) -> None:
    """The host sends two files and takes two of the guest's three: the third it already holds
    (the dedup rule), the guest's photograph with a place in it arrives stripped, and the one
    without arrives byte for byte. Each arrival names the device it came from, each row counts both
    directions, and both end as done."""
    mine, theirs = tmp_path / "host-files", tmp_path / "guest-files"
    mine.mkdir()
    theirs.mkdir()
    first, second = os.urandom(CHUNK_SIZE + 4321), os.urandom(5000)
    (mine / "h1.bin").write_bytes(first)
    (mine / "h2.bin").write_bytes(second)
    host_files = {"h1": mine / "h1.bin", "h2": mine / "h2.bin"}
    guest_files = {
        "g-plain": _picture(theirs / "plain.jpg", place=False),
        "g-placed": _picture(theirs / "trip.jpg", place=True),
        "g-held": _picture(theirs / "held.jpg", place=False),
    }
    async with _both_ways(
        tmp_path,
        host_files,
        guest_files,
        host_holds={"g-held"},
        guest_prepare=partial(transfer.prepare, settings=_SETTINGS),
    ) as rig:
        await rig.connected()
        assert rig.host.facts().two_way and rig.guest.facts().two_way
        assert (await rig.guest.row()).two_way, "the host's hello said so, and the row says it"
        # The guest's They match says what it sends: with nothing chosen it is refused in words.
        with pytest.raises(SwapRefused, match="Choose what to send, then press"):
            await rig.guest.sessions.answer_code(rig.guest.id, True, viewer=GUEST_VIEWER)
        await rig.both_match([Chosen(kind="person", id="guest-person")])
        # Each offer comes from its own side's make_offer, the guest's as whoever pressed They
        # match there, knowing the host's face model.
        assert rig.guest.offers_made == [
            (GUEST_VIEWER, [Chosen(kind="person", id="guest-person")], "model-a")
        ]
        # What taking the guest's offer would bring on the host: not the file it already holds.
        plain, placed = (guest_files[key].stat().st_size for key in ("g-plain", "g-placed"))
        assert await rig.host.sessions.weigh_answer(rig.host.id, Taken()) == (
            2,
            plain + placed,
            None,
        )
        await rig.host.sessions.take(rig.host.id, Taken())
        await rig.guest.sessions.take(rig.guest.id, Taken())
        await rig.finished()

        assert rig.guest.landed == {"h1": first, "h2": second}
        assert set(rig.host.landed) == {"g-plain", "g-placed"}, "never the file already held"
        assert rig.host.landed["g-plain"] == guest_files["g-plain"].read_bytes(), "as it is"
        arrived = tmp_path / "arrived.jpg"
        arrived.write_bytes(rig.host.landed["g-placed"])
        assert places.places_in(arrived) == 0, "NO LOCATION LEAVES, the guest's side too"

        host_row, guest_row = await rig.host.row(), await rig.guest.row()
        guest_device = host_row.peer_device
        assert guest_device is not None and guest_device != rig.host_device
        assert {one.peer_device for one in rig.guest.landings} == {rig.host_device}
        assert {one.peer_device for one in rig.host.landings} == {guest_device}
        assert {one.dest_folder_id for one in rig.host.landings} == {"host-folder"}
        assert _arrival_line(rig.host.landings[0]).endswith(
            f"to the library by swap from device {guest_device}"
        )

        for row in (host_row, guest_row):
            assert (row.state, row.end_reason, row.two_way) == ("done", "done", True)
        assert (host_row.offered_files, host_row.wanted_files, host_row.sent_files) == (2, 2, 2)
        assert (host_row.back_offered, host_row.back_wanted, host_row.back_files) == (3, 2, 2)
        assert (guest_row.offered_files, guest_row.wanted_files, guest_row.sent_files) == (2, 2, 2)
        assert (guest_row.back_offered, guest_row.back_wanted, guest_row.back_files) == (3, 2, 2)
        assert host_row.sent_bytes == guest_row.sent_bytes == len(first) + len(second)
        assert (
            host_row.back_bytes == guest_row.back_bytes == plain + len(rig.host.landed["g-placed"])
        )
        assert guest_row.dest_folder_id == "guest-folder"
        assert host_row.dest_folder_id == "host-folder"


@_needs_psk
async def test_both_ways_do_not_swap_and_kept_local_hold_on_the_guests_offer(
    tmp_path: Path,
    library: Library,  # noqa: F811
    access: Repository,
) -> None:
    """The guest's offer is read as the host's is (`offer_for`): a file marked Do not swap and a
    file kept local are never offered, and only the file beside them crosses, so an empty answer
    is not the proof."""
    ids = library.ids
    await library.db.execute("UPDATE assets SET keep_from_swaps = 1 WHERE id = ?", (ids["p2"],))
    files = tmp_path / "guest-library"
    files.mkdir()
    (files / "p1.mp4").write_bytes(os.urandom(3000))
    on_disk = {ids["p1"]: files / "p1.mp4"}

    async def guest_offer(
        viewer: Any, chosen: Any, share_boxes: bool, model: str | None = None
    ) -> Offer:
        assert viewer is GUEST_VIEWER
        return await offer_for(
            access, library.db, _NoFilters(), library.admin, chosen, share_boxes=share_boxes
        )

    async def guest_path(_viewer: object, key: str) -> Path | None:
        return on_disk.get(key)

    mine = tmp_path / "host-files"
    mine.mkdir()
    (mine / "h1.bin").write_bytes(b"host file")
    async with _both_ways(
        tmp_path,
        {"h1": mine / "h1.bin"},
        {},
        guest_offer=guest_offer,
        guest_path=guest_path,
    ) as rig:
        await rig.connected()
        await rig.both_match([Chosen(kind="person", id=ids["person"])])
        guest_live = rig.guest.sessions.live(rig.guest.id)
        assert guest_live is not None
        sending = guest_live.sending_half()
        assert sending is not None and sending.offer is not None
        offered = {one.key for one in sending.offer.files}
        assert offered == {ids["p1"]}, "Do not swap and kept local stay home"
        await rig.host.sessions.take(rig.host.id, Taken())
        await rig.guest.sessions.take(rig.guest.id, Taken())
        await rig.finished()
        assert set(rig.host.landed) == {ids["p1"]}
        assert rig.guest.landed == {"h1": b"host file"}


# --- cut off part-way, and joined again ------------------------------------------------------------


class _CuttingProxy(_Proxy):
    """The guest's tunnel, on loopback, able to drop every connection it carries in one go: a cut,
    the way a tunnel makes one."""

    def __init__(self, hoster: _Hoster) -> None:
        super().__init__(hoster)
        self.writers: list[asyncio.StreamWriter] = []

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.writers.append(writer)
        await super()._handle(reader, writer)

    def cut(self) -> None:
        for writer in self.writers:
            with suppress(Exception):
                writer.transport.abort()
        self.writers.clear()


@_needs_psk
async def test_both_ways_cut_part_way_is_joined_again_and_both_directions_finish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every connection drops while files go both ways: neither side ends, the guest dials again,
    each side says again what the other may not have heard, and both directions carry on from the
    chunks already verified to the end."""
    # Every chunk written down as it is verified, so the cut comes at a known point.
    monkeypatch.setattr(receiving_side, "RECORD_EVERY", 1)
    mine, theirs = tmp_path / "host-files", tmp_path / "guest-files"
    mine.mkdir()
    theirs.mkdir()
    host_data = {f"h{n}": os.urandom(CHUNK_SIZE * 2 + 99) for n in range(2)}
    guest_data = {f"g{n}": os.urandom(CHUNK_SIZE * 2 + 77) for n in range(2)}
    for key, data in host_data.items():
        (mine / key).write_bytes(data)
    for key, data in guest_data.items():
        (theirs / key).write_bytes(data)

    # A chunk is known by a short digest of its bytes, the same on both sides, so what a receiver
    # wrote down and what a sender sent again can be compared.
    sent: dict[str, int] = {"cuts": 0}
    cutting: list[_CuttingProxy] = []
    written: dict[tuple[str, str, int], str] = {}
    verified: set[str] = set()
    sent_after_cut: list[str] = []
    original = swap.Conn.send_chunk
    real_write = transfer.write_chunk

    async def counting(self: swap.Conn, file_index: int, chunk_index: int, data: bytes) -> None:
        if sent["cuts"]:
            sent_after_cut.append(transfer.chunk_digest(data).hex()[:16])
        await original(self, file_index, chunk_index, data)

    def writing(path: Path, index: int, data: bytes, chunk_size: int = CHUNK_SIZE) -> None:
        real_write(path, index, data, chunk_size)
        written[(path.parent.name, path.name, index)] = transfer.chunk_digest(data).hex()[:16]

    monkeypatch.setattr(swap.Conn, "send_chunk", counting)
    monkeypatch.setattr(transfer, "write_chunk", writing)
    async with _both_ways(
        tmp_path,
        {key: mine / key for key in host_data},
        {key: theirs / key for key in guest_data},
        proxy_of=_CuttingProxy,
        retry_seconds=0.2,
    ) as rig:
        assert isinstance(rig.proxy, _CuttingProxy)
        cutting.append(rig.proxy)
        rejoined: list[str] = []
        for side, name in ((rig.host, "host"), (rig.guest, "guest")):
            store = side.sessions.store
            real = store.rejoined

            async def counted(session_id: str, real: Any = real, name: str = name) -> bool:
                rejoined.append(name)
                return bool(await real(session_id))

            monkeypatch.setattr(store, "rejoined", counted)
            real_record = store.record_done

            # The cut comes once the receivers have written two chunks down as verified, so what
            # carries on afterwards is measured against a known point, however far the senders had
            # run ahead of them.
            async def marked(
                session_id: str, file_key: str, done: Any, now: int, real: Any = real_record
            ) -> None:
                await real(session_id, file_key, done, now)
                if sent["cuts"]:
                    return
                staged = transfer.staged_path(Path(), session_id, file_key)
                for chunk in done:
                    verified.add(written[(session_id, staged.name, chunk)])
                if len(verified) >= 2:
                    sent["cuts"] += 1
                    cutting[0].cut()

            monkeypatch.setattr(store, "record_done", marked)
        await rig.connected()
        await rig.both_match([Chosen(kind="person", id="guest-person")])
        await rig.host.sessions.take(rig.host.id, Taken())
        await rig.guest.sessions.take(rig.guest.id, Taken())
        await rig.finished()

        assert sent["cuts"] == 1
        assert sorted(rejoined) == ["guest", "host"], "both sides joined the same session again"
        assert rig.guest.landed == host_data
        assert rig.host.landed == guest_data
        for row in (await rig.host.row(), await rig.guest.row()):
            assert (row.state, row.end_reason, row.cut_off_at) == ("done", "done", None)
            assert (row.sent_files, row.back_files) == (2, 2)
        assert len(verified) >= 2
        again = sorted(verified.intersection(sent_after_cut))
        assert not again, f"carried on from what is verified, not sent again: {again}"


# --- End, and the shape both devices must know ---------------------------------------------------


@_needs_psk
async def test_both_ways_end_on_either_side_ends_both(tmp_path: Path) -> None:
    mine = tmp_path / "host-files"
    mine.mkdir()
    (mine / "h1.bin").write_bytes(b"x" * 10)
    async with _both_ways(tmp_path, {"h1": mine / "h1.bin"}, {"g1": mine / "h1.bin"}) as rig:
        await rig.connected()
        await rig.both_match([Chosen(kind="person", id="guest-person")])
        await rig.guest.sessions.end(rig.guest.id)
        await rig.finished()
        host_row, guest_row = await rig.host.row(), await rig.guest.row()
        assert (guest_row.state, guest_row.end_reason) == ("ended", swap.ENDED_BY_YOU)
        assert (host_row.state, host_row.end_reason) == ("ended", swap.ENDED_BY_THEM)


@_needs_psk
@pytest.mark.parametrize(
    ("first", "reason"),
    [
        # Sift 0.2.4's hello, as that release sends it: version 1, its key and a signature.
        (
            {"v": 1, "device": "x", "key": "00" * 32, "nonce": "00" * 32, "sig": "00" * 64},
            handshake.THEIRS_OLDER,
        ),
        ({"v": 3, "commit": "00" * 32}, handshake.MINE_OLDER),
    ],
)
async def test_a_guest_of_another_version_is_told_this_ones_and_the_host_ends_saying_which(
    tmp_path: Path, first: dict[str, Any], reason: str
) -> None:
    """Never fallen back to: the host answers with the version it speaks, ends saying which side
    needs updating, and the token is spent. Nothing about the library is named."""
    async with _host_rig(tmp_path) as rig:
        conn = await rig.dial_joining()
        await conn.send(first)
        assert await conn.read(WITHIN) == {"refused": "version", "v": handshake.PROTOCOL}
        row = await rig.ended()
        assert (row.state, row.end_reason) == ("ended", reason)
        assert row.offered_files == 0 and row.peer_device is None
    assert reason in say.SWAP_ENDED
    assert "update sift" in handshake.FAILED_WORDS[reason].lower()


@_needs_psk
async def test_both_ways_a_host_in_a_swap_one_way_says_nothing_of_both(tmp_path: Path) -> None:
    """A swap that only sends tells the guest so: the host says nothing of sending back, whatever
    the guest says it can do."""
    async with _host_rig(tmp_path) as rig:
        await rig.join(both=1)
        assert rig.joined is not None and not rig.joined.peer.both
        live = rig.live
        assert live.other_way is None and live.receiving_half() is None


@_needs_psk
async def test_both_ways_start_names_a_folder_for_what_arrives(tmp_path: Path) -> None:
    database = await _database(tmp_path / "host.sqlite3")
    try:
        sessions = _sessions(database, tmp_path)
        with pytest.raises(SwapRefused, match="Choose a folder") as refused:
            await sessions.start(
                viewer=HOST_VIEWER,
                chosen=[Chosen(kind="person", id="p")],
                tunnel_id="tunnel-host",
                share_boxes=True,
                master_key=_MASTER,
                two_way=True,
            )
        assert refused.value.field == "dest_folder_id"
    finally:
        await database.close()


# --- the screen's read, and the row from before ---------------------------------------------------


@pytest.mark.unit
def test_both_ways_each_side_reads_its_own_sending_and_receiving() -> None:
    """The row's first figures are the host's to the guest and its `back_` figures the guest's to
    the host: the host sends the first and receives the second, the guest the other way round."""
    row = SessionRow(
        id="01KZTWOWAYS00000000000001",
        role="host",
        state="transferring",
        tunnel_id=None,
        peer_device=None,
        token_expires=None,
        chosen=[],
        offered_files=4,
        wanted_files=3,
        sent_files=1,
        sent_bytes=100,
        rate_bps=None,
        dest_folder_id=None,
        started_at=1,
        ended_at=None,
        end_reason=None,
        two_way=True,
        back_offered=9,
        back_wanted=8,
        back_files=7,
        back_bytes=700,
    )
    facts = LiveFacts(
        "CODE42",
        None,
        300,
        150,
        800,
        None,
        0,
        two_way=True,
        back_wanted_bytes=900,
        back_moved_bytes=800,
        back_rate_bps=80,
        back_moving=True,
        moving=True,
    )
    sending, receiving = _directions(row, facts)
    assert sending is not None and receiving is not None
    assert (sending.offered_files, sending.files, sending.bytes, sending.wanted_bytes) == (
        4,
        1,
        150,
        300,
    )
    assert (receiving.offered_files, receiving.files, receiving.bytes) == (9, 7, 800)
    assert (receiving.rate_bps, receiving.moving) == (80, True)
    # The guest reads the same two directions the other way round, but for the received count,
    # which each side says only on the direction it receives (`received_files`).
    guest_sending, guest_receiving = _directions(replace(row, role="guest"), facts)
    assert guest_sending is not None and guest_receiving is not None
    assert guest_sending == receiving.model_copy(update={"received_files": None})
    assert guest_receiving == sending.model_copy(update={"received_files": facts.received_files})
    assert receiving.received_files == facts.back_received_files
    assert sending.received_files is None
    assert _directions(replace(row, two_way=False), facts) == (None, None)
    # One way from the guest to the host: the host only receives and the guest only sends, the
    # guest's files, never the host's empty first figures.
    assert _directions(replace(row, only="receive"), facts) == (None, receiving)
    only_sending, nothing = _directions(replace(row, role="guest", only="send"), facts)
    assert nothing is None and only_sending == guest_sending


#: The two tables as version two had them, written out: today's CREATE holds every later column.
_SESSIONS_AT_2 = """
CREATE TABLE swap_sessions (
  id            TEXT PRIMARY KEY,
  role          TEXT NOT NULL CHECK (role IN ('host', 'guest')),
  state         TEXT NOT NULL CHECK (state IN (
    'waiting', 'connected', 'offered', 'transferring', 'done', 'ended', 'failed')),
  tunnel_id     TEXT,
  peer_device   TEXT,
  token_expires INTEGER,
  chosen        TEXT NOT NULL DEFAULT '[]',
  offered_files INTEGER NOT NULL DEFAULT 0,
  wanted_files  INTEGER NOT NULL DEFAULT 0,
  sent_files    INTEGER NOT NULL DEFAULT 0,
  sent_bytes    INTEGER NOT NULL DEFAULT 0,
  rate_bps      INTEGER,
  dest_folder_id TEXT,
  started_at    INTEGER NOT NULL,
  ended_at      INTEGER,
  end_reason    TEXT,
  cut_off_at    INTEGER
)
"""
_MANIFESTS_AT_2 = """
CREATE TABLE swap_manifests (
  session_id   TEXT NOT NULL REFERENCES swap_sessions(id) ON DELETE CASCADE,
  file_key     TEXT NOT NULL,
  size         INTEGER NOT NULL,
  chunk_size   INTEGER NOT NULL,
  done         TEXT NOT NULL DEFAULT '[]',
  digest       TEXT,
  staged_path  TEXT,
  updated_at   INTEGER NOT NULL,
  PRIMARY KEY (session_id, file_key)
) WITHOUT ROWID
"""


async def test_both_ways_a_swap_table_from_before_gains_its_columns_and_keeps_its_rows(
    tmp_path: Path,
) -> None:
    """Version two's table, as somebody who upgrades has it: the columns are added where they
    are missing, nothing is rebuilt, and a row from before reads as a swap one way."""
    from sift.slices.swap import schema

    database = await _database(tmp_path / "old.sqlite3")
    try:
        async with database.write() as connection:
            await connection.execute("DROP TABLE swap_manifests")
            await connection.execute("DROP TABLE swap_sessions")
            await connection.execute(_SESSIONS_AT_2)
            await connection.execute(_MANIFESTS_AT_2)
            await connection.execute(
                "INSERT INTO swap_sessions (id, role, state, started_at, sent_files) VALUES"
                " ('01KZOLDSESSION00000000002', 'guest', 'done', 1, 4)"
            )
            await schema.initialize(connection, on_disk=2)
            # Run again, as a half-finished step would be: a column already there is left alone.
            await schema.initialize(connection, on_disk=2)
        row = await SessionStore(database).get("01KZOLDSESSION00000000002")
        assert row is not None and row.sent_files == 4
        assert (row.two_way, row.back_offered, row.back_files, row.back_bytes) == (False, 0, 0, 0)
    finally:
        await database.close()


@_needs_psk
async def test_a_host_that_only_receives_offers_nothing_and_takes_the_guests_files(
    tmp_path: Path,
) -> None:
    """Start under Receive: the host offers nothing and sends nothing, the guest only sends, the
    host weighs and takes what it is offered, and History says each side's way."""
    theirs = tmp_path / "guest-files"
    theirs.mkdir()
    one = theirs / "g1.bin"
    one.write_bytes(os.urandom(7000))
    async with _both_ways(tmp_path, {}, {"g1": one}, receive=True) as rig:
        await rig.connected()
        host_row, guest_row = await rig.host.row(), await _row_once_two_way(rig.guest)
        assert (host_row.two_way, host_row.only) == (True, "receive")
        assert (guest_row.two_way, guest_row.only) == (True, "send")
        await rig.host.sessions.answer_code(rig.host.id, True)
        await rig.guest.sessions.answer_code(
            rig.guest.id, True, viewer=GUEST_VIEWER, chosen=[Chosen(kind="person", id="g")]
        )
        await _until(lambda: rig.host.facts().screen)
        assert rig.host.offers_made == [], "nothing of the host's library is read to offer"
        assert rig.guest.facts().screen is None, "the guest is offered nothing"
        await rig.host.sessions.take(rig.host.id, Taken())
        await rig.finished()

        assert set(rig.host.landed) == {"g1"} and rig.guest.landed == {}
        host_row, guest_row = await rig.host.row(), await rig.guest.row()
        for row in (host_row, guest_row):
            assert (row.state, row.end_reason) == ("done", "done")
            assert (row.sent_files, row.back_files) == (0, 1)
        # History says each side's way: the host received the one file, the guest sent it.
        for side, only in ((rig.host, "receive"), (rig.guest, "send")):
            ended = await side.sessions.store.database.fetch_all(
                "SELECT payload FROM workbench_decisions WHERE verb = 'swap_ended'", ()
            )
            assert [json.loads(one["payload"]) for one in ended] == [
                {
                    "role": "host" if only == "receive" else "guest",
                    "device": (await side.row()).peer_device,
                    "reason": "done",
                    "files": 1,
                    "only": only,
                }
            ]


async def _row_once_two_way(side: _Side) -> SessionRow:
    async def two_way() -> SessionRow | None:
        row = await side.row()
        return row if row.two_way else None

    return await until(two_way, "the swap is both ways")


@_needs_psk
async def test_the_guests_offer_waits_for_the_hosts_they_match(tmp_path: Path) -> None:
    """THE CODE RELEASES THE OFFER both ways: the guest's own They match is not enough for its
    offer to be read or sent; the host's They match is."""
    theirs = tmp_path / "guest-files"
    theirs.mkdir()
    one = theirs / "g1.bin"
    one.write_bytes(os.urandom(3000))
    async with _both_ways(tmp_path, {}, {"g1": one}, receive=True) as rig:
        await rig.connected()
        await _row_once_two_way(rig.guest)
        await rig.guest.sessions.answer_code(
            rig.guest.id, True, viewer=GUEST_VIEWER, chosen=[Chosen(kind="person", id="g")]
        )
        for _ in range(20):
            await asyncio.sleep(0.02)
        assert rig.guest.offers_made == [], "nothing of the guest's library is read yet"
        assert rig.host.facts().screen is None, "and nothing reaches the host"
        await rig.host.sessions.answer_code(rig.host.id, True)
        await _until(lambda: rig.host.facts().screen)
        assert len(rig.guest.offers_made) == 1


@_needs_psk
async def test_the_guests_offer_waits_for_its_own_they_match(tmp_path: Path) -> None:
    """The host's They match is not enough either: the guest's offer waits for its own, which says
    what it sends."""
    theirs = tmp_path / "guest-files"
    theirs.mkdir()
    one = theirs / "g1.bin"
    one.write_bytes(os.urandom(3000))
    async with _both_ways(tmp_path, {}, {"g1": one}, receive=True) as rig:
        await rig.connected()
        await _row_once_two_way(rig.guest)
        await rig.host.sessions.answer_code(rig.host.id, True)
        for _ in range(20):
            await asyncio.sleep(0.02)
        assert rig.guest.offers_made == [] and rig.host.facts().screen is None
        await rig.guest.sessions.answer_code(
            rig.guest.id, True, viewer=GUEST_VIEWER, chosen=[Chosen(kind="person", id="g")]
        )
        await _until(lambda: rig.host.facts().screen)
        assert rig.guest.offers_made[0][1] == [Chosen(kind="person", id="g")]
