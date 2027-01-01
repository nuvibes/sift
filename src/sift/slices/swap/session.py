# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import hmac
import os
import time
from collections.abc import Awaitable, Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sift.kernel.access import Viewer
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobContext, JobFailedPermanently, register_handler
from sift.kernel.jobs.families import OwnEstimate, estimate_itself
from sift.kernel.log import get_logger
from sift.kernel.secret_store import SecretStore
from sift.kernel.tunnels import TunnelError
from sift.kernel.wiring import Part
from sift.slices.swap import leftovers, lock, session_view, staging
from sift.slices.swap.device import (
    DeviceLocked,
    device_of,
)
from sift.slices.swap.frames import Chunk as Chunk
from sift.slices.swap.frames import Conn as Conn
from sift.slices.swap.frames import ProtocolError as ProtocolError
from sift.slices.swap.guest import (
    GuestSession,
    _BackSending,
)
from sift.slices.swap.handshake import (
    _STATE_OF as _STATE_OF,
)
from sift.slices.swap.handshake import (
    CHOOSE_FIRST,
    DEVICE_KEY,
    DEVICE_KEY_GONE,
    ENDED_BY_YOU,
    FAILED_WORDS,
    FOLDER_FIELD,
    HELLO_WAIT_SECONDS,
    IDLE_SECONDS,
    LOCKED,
    LOST,
    NO_FOLDER,
    NO_TUNNEL,
    NOT_TAKEN,
    PASTED_FIELD,
    PAUSED,
    PING_SECONDS,
    RATE_WINDOW_SECONDS,
    REDIAL_GAP_MOST,
    REFUSED,
    REHOST_AFTER_SECONDS,
    REJOIN_AFTER_SECONDS,
    RETRY_SECONDS,
    SAME_SERVER,
    SWAP_SESSION,
    TUNNEL_DOWN,
    TUNNEL_FIELD,
    WAITING_NOTE,
    WATCHDOG_SECONDS,
    SwapRefused,
    no_room_words,
)
from sift.slices.swap.handshake import (
    CUT_OFF_NOTE as CUT_OFF_NOTE,
)
from sift.slices.swap.handshake import (
    DISK_FULL as DISK_FULL,
)
from sift.slices.swap.handshake import (
    ENDED_BY_THEM as ENDED_BY_THEM,
)
from sift.slices.swap.handshake import (
    EXPIRED as EXPIRED,
)
from sift.slices.swap.handshake import (
    OLDER as OLDER,
)
from sift.slices.swap.handshake import (
    PACE_WINDOWS as PACE_WINDOWS,
)
from sift.slices.swap.handshake import (
    REASON_DONE as REASON_DONE,
)
from sift.slices.swap.handshake import (
    REASONS as REASONS,
)
from sift.slices.swap.handshake import (
    REDIAL_LIMIT as REDIAL_LIMIT,
)
from sift.slices.swap.handshake import (
    STREAMS_CAP as STREAMS_CAP,
)
from sift.slices.swap.handshake import (
    STREAMS_START as STREAMS_START,
)
from sift.slices.swap.handshake import (
    USED as USED,
)
from sift.slices.swap.handshake import (
    WRONG_DEVICE as WRONG_DEVICE,
)
from sift.slices.swap.host import (
    HostSession,
)
from sift.slices.swap.live import (
    Ladder as Ladder,
)
from sift.slices.swap.live import (
    Watchdog as Watchdog,
)
from sift.slices.swap.live import (
    _Live,
    _remove,
)
from sift.slices.swap.manifest import (
    files_of_group,
    held_as,
    keys_skipped,
)
from sift.slices.swap.models import (
    Chosen,
    ManifestFile,
    SwapRoom,
)
from sift.slices.swap.ports import (
    Assess,
    Egress,
    ExitOf,
    FaceModel,
    Hoster,
    Hosting,
    Jobs,
    Land,
    LandFingerprints,
    LeftOutPage,
    MakeOffer,
    PathOf,
    Prepare,
    ReadRoute,
    ServerOf,
    Taken,
    Weigh,
    _no_exit,
    _no_fingerprints,
    _no_model,
    _no_server,
    _not_wired,
    _read_within,
)
from sift.slices.swap.probe import Probes
from sift.slices.swap.receiving import (
    _Receiving,
)
from sift.slices.swap.session_extras import (
    LiveExtras,
    LiveFacts,
    running,
)
from sift.slices.swap.session_tunnel import GuestTunnelMixin
from sift.slices.swap.store import LiveJob, SessionRow, SessionStore
from sift.slices.swap.token import Token, TokenRefused, mint, parse

__all__ = [
    "CUT_OFF_NOTE",
    "DISK_FULL",
    "ENDED_BY_THEM",
    "ENDED_BY_YOU",
    "EXPIRED",
    "FAILED_WORDS",
    "FOLDER_FIELD",
    "LOCKED",
    "LOST",
    "NO_FOLDER",
    "NO_TUNNEL",
    "OLDER",
    "PACE_WINDOWS",
    "REASONS",
    "REASON_DONE",
    "REDIAL_LIMIT",
    "REFUSED",
    "SAME_SERVER",
    "SESSIONS",
    "STREAMS_CAP",
    "STREAMS_START",
    "SWAP_SESSION",
    "TUNNEL_FIELD",
    "USED",
    "WAITING_NOTE",
    "WRONG_DEVICE",
    "_STATE_OF",
    "Chunk",
    "Conn",
    "GuestSession",
    "HostSession",
    "Ladder",
    "LiveFacts",
    "ProtocolError",
    "Started",
    "SwapRefused",
    "SwapSessions",
    "Taken",
    "Watchdog",
    "register_handlers",
]

log = get_logger(__name__)


MANIFEST_KEPT_SECONDS = 7 * 24 * 60 * 60

END_ANSWER_SECONDS = 2.0


@dataclass(frozen=True, slots=True)
class Started:
    session_id: str
    token: Token


def _said_started(live: HostSession) -> None:
    log.info("swap.started", swap=live.short_id, swap_row=live.id)


StillAsked = Callable[
    [str, Sequence[Chosen]], Awaitable[tuple[Sequence[Chosen], Collection[str] | None]]
]
SentWhole = Callable[[str, Sequence[str]], Awaitable[None]]


async def _all_of_it(
    session_id: str, chosen: Sequence[Chosen]
) -> tuple[Sequence[Chosen], Collection[str] | None]:
    return chosen, None


async def _nobody_told(session_id: str, asset_ids: Sequence[str]) -> None:
    return None


class SwapSessions(GuestTunnelMixin):
    def __init__(
        self,
        store: SessionStore,
        secrets: SecretStore,
        *,
        jobs: Jobs,
        hoster: Hoster,
        egress: Egress,
        read_route: ReadRoute,
        staging: Path,
        prepare: Prepare,
        make_offer: MakeOffer | None = None,
        assess: Assess | None = None,
        land: Land | None = None,
        land_fingerprints: LandFingerprints | None = None,
        face_model: FaceModel | None = None,
        exit_of: ExitOf | None = None,
        server_of: ServerOf | None = None,
        path_of: PathOf | None = None,
        weigh: Weigh | None = None,
        left_out_files: LeftOutPage | None = None,
        workdir: Callable[[str], Path] | None = None,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], float] = time.time,
        watchdog_seconds: float = WATCHDOG_SECONDS,
        ping_seconds: float = PING_SECONDS,
        rate_window: float = RATE_WINDOW_SECONDS,
        hello_wait: float = HELLO_WAIT_SECONDS,
        retry_seconds: float = RETRY_SECONDS,
        idle_seconds: float = IDLE_SECONDS,
        rehost_after: float = REHOST_AFTER_SECONDS,
        rejoin_after: float = REJOIN_AFTER_SECONDS,
        redial_gap_most: float = REDIAL_GAP_MOST,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.store = store
        self.secrets = secrets
        self.jobs = jobs
        self.hoster = hoster
        self.egress = egress
        self.probes = Probes(hoster, egress, clock)
        self.read_route = read_route
        self.staging = staging
        self.prepare = prepare
        self.make_offer: MakeOffer = make_offer or _not_wired("the offer")
        self.still_asked: StillAsked = _all_of_it
        self.sent_whole: SentWhole = _nobody_told
        self.assess: Assess = assess or _not_wired("the diff")
        self.land: Land = land or _not_wired("the landing")
        self.land_fingerprints: LandFingerprints = land_fingerprints or _no_fingerprints
        self.face_model: FaceModel = face_model or _no_model
        self.exit_of: ExitOf = exit_of or _no_exit
        self.server_of: ServerOf = server_of or _no_server
        self.path_of: PathOf = path_of or _not_wired("the host's files")
        self.weigh: Weigh = weigh or _not_wired("the weighing")
        self.left_out_files: LeftOutPage = left_out_files or _not_wired("the files left out")
        self._workdir = workdir
        self.clock = clock
        self._now = now
        self.watchdog_seconds = watchdog_seconds
        self.ping_seconds = ping_seconds
        self.rate_window = rate_window
        self.hello_wait = hello_wait
        self.retry_seconds = retry_seconds
        self.idle_seconds = idle_seconds
        self.rehost_after = rehost_after
        self.rejoin_after = rejoin_after
        self.redial_gap_most = redial_gap_most
        self.sleep = sleep
        self._live: dict[str, _Live] = {}
        self._by_job: dict[str, str] = {}
        self.said: dict[str, tuple[int | None, str | None]] = {}
        self._ending: set[asyncio.Task[None]] = set()
        self.joined = leftovers.JoinedTokens()
        self.called_off: dict[str, list[LiveJob]] = {}

    def now(self) -> int:
        return int(self._now())

    def forget(self, live: _Live) -> None:
        if isinstance(live, GuestSession) and (live.peer is not None or live.reason == NOT_TAKEN):
            self.joined.add(live.secret)
        self._live.pop(live.id, None)
        self.said.pop(live.id, None)
        if live.job_id is not None:
            self._by_job.pop(live.job_id, None)

    def live(self, session_id: str) -> _Live | None:
        return self._live.get(session_id)

    def any_live(self) -> bool:
        return bool(self._live)

    def workdir_of(self, live: _Live) -> Path:
        if live.context is not None:
            with contextlib.suppress(RuntimeError):
                return live.context.workspace
        if self._workdir is not None:
            return self._workdir(live.id)
        return self.staging / "outgoing" / live.id

    def staged_is_ours(self, path: str | None) -> bool:
        if not path:
            return False
        try:
            return Path(path).resolve().is_relative_to(self.staging.resolve())
        except (OSError, ValueError):
            return False

    async def start(
        self,
        *,
        viewer: Viewer,
        chosen: Sequence[Chosen],
        tunnel_id: str,
        share_boxes: bool,
        master_key: bytes | None,
        two_way: bool = False,
        receive: bool = False,
        dest_folder_id: str | None = None,
        for_device: str | None = None,
    ) -> Started:
        if not lock.PSK_AVAILABLE:
            raise SwapRefused(lock.NOT_HERE)
        if master_key is None:
            raise SwapRefused(LOCKED)
        if two_way and not dest_folder_id:
            raise SwapRefused(NO_FOLDER, field=FOLDER_FIELD)
        await self._refuse_while_paused()
        device = await self._own_device(master_key)
        session_id = new_id()
        live = HostSession(
            self,
            session_id,
            os.urandom(32),
            tunnel_id=tunnel_id,
            viewer=viewer,
            chosen=chosen,
            share_boxes=share_boxes,
            two_way=two_way,
            receive=receive,
            dest_folder_id=dest_folder_id,
            for_device=for_device,
        )
        live.server = await asyncio.start_server(
            live.on_connection, "127.0.0.1", 0, limit=lock.UNLOCKED_BUFFER
        )
        port = live.port = int(live.server.sockets[0].getsockname()[1])
        try:
            hosting = await self.hoster.host_on(
                tunnel_id,
                target_port=port,
                master_key=master_key,
                on_moved=live.hosting_moved,
                on_lost=live.hosting_lost,
            )
        except TunnelError as error:
            await live.teardown()
            raise SwapRefused(str(error)) from None
        except BaseException:
            await live.teardown()
            raise
        live.hosting = True
        try:
            token, job_id = await self._mint_and_queue(
                live,
                device,
                hosting,
                viewer,
                chosen,
                two_way=two_way,
                only="receive" if receive else None,
                dest_folder_id=dest_folder_id,
            )
        except BaseException:
            await live.end(LOST, tell=False)
            raise
        live.job_id = job_id
        self._by_job[job_id] = session_id
        _said_started(live)
        return Started(session_id, token)

    async def _mint_and_queue(
        self,
        live: HostSession,
        device: str,
        hosting: Hosting,
        viewer: Viewer,
        chosen: Sequence[Chosen],
        *,
        two_way: bool,
        only: str | None = None,
        dest_folder_id: str | None,
    ) -> tuple[Token, str]:
        session_id, tunnel_id = live.id, live.tunnel_id
        server = await _read_within(self.server_of, tunnel_id)
        try:
            token = mint(
                hosting.public_ipv4,
                hosting.external_port,
                device,
                self.now(),
                secret=live.secret,
                server=server,
            )
        except (TokenRefused, ValueError) as error:
            raise SwapRefused(
                "This tunnel can't start a Swap. Select a tunnel to a P2P VPN server with port"
                " forwarding turned on."
            ) from error
        live.token = token
        await self.store.create(
            session_id,
            role="host",
            started_at=live.started_at,
            started_by=viewer.id,
            tunnel_id=tunnel_id,
            token_expires=token.expires,
            chosen=[one.model_dump(mode="json") for one in chosen],
            dest_folder_id=dest_folder_id if two_way else None,
            two_way=two_way,
            only=only,
        )
        self._live[session_id] = live
        job_id = await self.jobs.enqueue(
            SWAP_SESSION,
            {"session_id": session_id},
            max_attempts=1,
            requested_by=viewer.id,
        )
        return token, job_id

    async def join(
        self,
        *,
        viewer_id: str,
        token_text: str,
        dest_folder_id: str,
        master_key: bytes | None,
        tunnel_id: str | None = None,
    ) -> str:
        if not lock.PSK_AVAILABLE:
            raise SwapRefused(lock.NOT_HERE)
        if master_key is None:
            raise SwapRefused(LOCKED)
        try:
            token = parse(token_text, self.now())
        except TokenRefused as error:
            raise SwapRefused(str(error), field=PASTED_FIELD) from None
        for live in self._live.values():
            if isinstance(live, GuestSession) and hmac.compare_digest(live.secret, token.secret):
                live.join_again(token)
                log.info("swap.joined_again", swap=live.short_id, swap_row=live.id)
                return live.id
        self.joined.refuse_again(token.secret)
        route = tunnel_id or await self.read_route()
        if route is None or route == "direct":
            raise SwapRefused(NO_TUNNEL, field=TUNNEL_FIELD)
        await self._refuse_while_paused()
        device = await self._own_device(master_key)
        if token.host_device == device:
            raise SwapRefused(
                "This is your own token. Send it to the person you're swapping with.",
                field=PASTED_FIELD,
            )
        switched_on = await self._tunnel_ready(route, token, master_key)
        session_id = new_id()
        live = GuestSession(self, session_id, token, route=route, dest_folder_id=dest_folder_id)
        live.switched_on = switched_on
        try:
            await self.store.create(
                session_id,
                role="guest",
                started_at=live.started_at,
                started_by=viewer_id,
                tunnel_id=route,
                peer_device=token.host_device,
                token_expires=token.expires,
                dest_folder_id=dest_folder_id,
            )
        except BaseException:
            await self.switch_off(route, switched_on)
            raise
        self._live[session_id] = live
        try:
            job_id = await self.jobs.enqueue(
                SWAP_SESSION,
                {"session_id": session_id},
                max_attempts=1,
                requested_by=viewer_id,
            )
        except BaseException:
            await live.end(LOST, tell=False)
            raise
        live.job_id = job_id
        self._by_job[job_id] = session_id
        log.info("swap.joined", swap=live.short_id, swap_row=live.id)
        return session_id

    async def _own_device(self, master_key: bytes) -> str:
        try:
            return (await device_of(self.store, self.secrets, master_key)).id
        except DeviceLocked:
            log.info("swap.refused_device_locked")
            raise SwapRefused(DEVICE_KEY_GONE) from None

    async def _refuse_while_paused(self) -> None:
        holds = getattr(self.jobs, "holds", None)
        if holds is None:
            return
        pause = await holds()
        if pause.everything or SWAP_SESSION in pause.types:
            log.info("swap.refused_while_paused")
            raise SwapRefused(PAUSED)

    async def answer_code(
        self,
        session_id: str,
        match: bool,
        *,
        viewer: Viewer | None = None,
        chosen: Sequence[Chosen] = (),
        share_boxes: bool = True,
    ) -> None:
        live = self._live.get(session_id)
        if live is None or live.code is None:
            raise SwapRefused("There's no code to compare yet.")
        if not match:
            await live.end(REFUSED)
            return
        if not isinstance(live, HostSession) and isinstance(live.other_way, _BackSending):
            if not chosen or viewer is None:
                raise SwapRefused(CHOOSE_FIRST)
            live.other_way.choose(viewer, chosen, share_boxes)
        await live.matched_here()

    async def take(self, session_id: str, taken: Taken) -> None:
        live = self._live.get(session_id)
        receiving = None if live is None else live.receiving_half()
        if receiving is None or receiving.offer is None:
            raise SwapRefused("There's no offer to answer yet.")
        room = await receiving.room_for(self._wanted_sizes(receiving, taken))
        if room is not None and not room.fits:
            log.info(
                "swap.no_room", swap=receiving.live.short_id, needed=room.needed, free=room.free
            )
            raise SwapRefused(no_room_words(room.folder))
        _Live.settle(receiving.taken, taken)

    async def end(self, session_id: str) -> None:
        live = self._live.get(session_id)
        if live is not None:
            ending = asyncio.ensure_future(live.end(ENDED_BY_YOU))
            self._ending.add(ending)
            ending.add_done_callback(self._ending.discard)
            await asyncio.wait({ending}, timeout=END_ANSWER_SECONDS)
            return
        await self.store.end(session_id, state="ended", reason=ENDED_BY_YOU, now=self.now())

    async def weigh_answer(self, session_id: str, taken: Taken) -> tuple[int, int, SwapRoom | None]:
        live = self._live.get(session_id)
        receiving = None if live is None else live.receiving_half()
        if receiving is None:
            raise SwapRefused("There's no offer to answer yet.")
        sizes = self._wanted_sizes(receiving, taken)
        return len(sizes), sum(sizes), await receiving.room_for(sizes)

    @staticmethod
    def _wanted_sizes(receiving: _Receiving, taken: Taken) -> list[int]:
        if receiving.offer is None or receiving.answer is None:
            raise SwapRefused("There's no offer to answer yet.")
        sizes = {one.key: one.size for one in receiving.offer.files}
        wanted = dict.fromkeys(receiving.answer(taken).wanted)
        return [sizes[key] for key in wanted if key in sizes]

    def facts(self, session_id: str) -> LiveFacts | None:
        live = self._live.get(session_id)
        if live is None:
            return None
        token = live.token.text if isinstance(live, HostSession) and live.token else None
        receiving = live.receiving_half()
        back = live.other_way
        added, finished = session_view.added_of(live)
        back_added, back_finished = session_view.added_of(back)
        return LiveFacts(
            added_files=added,
            back_added_files=back_added,
            finished=finished,
            back_finished=back_finished,
            ending=live.ending,
            code=live.code,
            token=token if live.code is None or _hosted_anew(live) else None,
            wanted_bytes=live.wanted_bytes,
            moved_bytes=live.moved_bytes,
            rate_bps=live.pace_bps,
            screen=None if receiving is None else receiving.screen,
            unwanted=0 if receiving is None else receiving.unwanted,
            two_way=back is not None,
            answered=receiving is not None and receiving.diff is not None,
            back_wanted_bytes=0 if back is None else back.wanted_bytes,
            back_moved_bytes=0 if back is None else back.moved_bytes,
            back_rate_bps=None if back is None else back.pace_bps,
            back_moving=back is not None and back.transferring,
            moving=live.transferring,
            received_files=len(live.verified) if isinstance(live, _Receiving) else 0,
            back_received_files=len(back.verified) if isinstance(back, _Receiving) else 0,
            streams=running(_streams_of(live, back=False)),
            back_streams=running(_streams_of(live, back=True)),
        )

    async def row(self, session_id: str) -> SessionRow | None:
        return await self.store.get(session_id)

    def extras(self, session_id: str) -> LiveExtras | None:
        live = self._live.get(session_id)
        return None if live is None else session_view.extras_of(live)

    def group_files(
        self, session_id: str, key: str, *, offset: int, limit: int
    ) -> tuple[list[ManifestFile], int]:
        live = self._live.get(session_id)
        if live is None:
            raise SwapRefused("There's no offer to read yet.")
        receiving, sending = live.receiving_half(), live.sending_half()
        if receiving is not None and receiving.offer is not None and receiving.groups is not None:
            screen = receiving.screen
            held = held_as({} if screen is None else {one.key: one.reason for one in screen.held})
            return files_of_group(
                receiving.offer, receiving.groups, key, held=held, offset=offset, limit=limit
            )
        if sending is not None and sending.offer is not None and sending.groups is not None:
            return files_of_group(
                sending.offer, sending.groups, key, held=None, offset=offset, limit=limit
            )
        raise SwapRefused("There's no offer to read yet.")

    def with_groups(self, session_id: str, taken: Taken, skipped_groups: Sequence[str]) -> Taken:
        if not skipped_groups:
            return taken
        live = self._live.get(session_id)
        receiving = None if live is None else live.receiving_half()
        if receiving is None or receiving.offer is None or receiving.groups is None:
            raise SwapRefused("There's no offer to answer yet.")
        people, unticked = keys_skipped(receiving.offer, receiving.groups, skipped_groups)
        return Taken(
            skipped=taken.skipped | people, unticked=taken.unticked | unticked, ticked=taken.ticked
        )

    def try_now(self, session_id: str) -> None:
        live = self._live.get(session_id)
        if not isinstance(live, GuestSession) or not live.try_now():
            raise SwapRefused("This Swap isn't waiting to be joined again.")

    def time_left(self) -> OwnEstimate:
        moving = [one for one in self._live.values() if one.moving and one.cut_at is None]
        if not moving:
            return OwnEstimate(waiting=True)
        lefts = [
            int(max(0, flow.wanted_bytes - flow.moved_bytes) * 8 / flow.pace_bps)
            for one in moving
            for flow in one.flows()
            if flow.transferring and flow.pace_bps
        ]
        return OwnEstimate(seconds=max(lefts) if lefts else None)

    async def task(self, context: JobContext) -> None:
        reason = await self.run(context)
        if reason in FAILED_WORDS:
            raise JobFailedPermanently(FAILED_WORDS[reason])

    async def run(self, context: JobContext) -> str | None:
        session_id = context.require_str("session_id", "This task needs to know which swap to run.")
        row = await self.store.get(session_id)
        if row is None or not row.live:
            return None
        live = self._live.get(session_id)
        if live is None:
            await self.store.end(session_id, state="failed", reason=LOST, now=self.now())
            return LOST
        try:
            device = await device_of(self.store, self.secrets, await context.master_key())
        except DeviceLocked:
            log.info("swap.device_locked", swap=live.short_id)
            await live.end(DEVICE_KEY, tell=False)
            return live.reason
        live.attach(device, context)
        await live.say(WAITING_NOTE)
        await self.sweep_manifests()
        try:
            await live.drive()
        except asyncio.CancelledError:
            await asyncio.shield(live.end(ENDED_BY_YOU))
            raise
        except Exception as error:
            said = str(error) if isinstance(error, TunnelError) else None
            log.warning(
                "swap.session_failed", swap=live.short_id, error=type(error).__name__, detail=said
            )
            unjoined = said is not None and live.role == "guest" and live.peer is None
            await live.end(TUNNEL_DOWN if unjoined else LOST, tell=False)
        finally:
            live.device = None
        if live.reason is None:
            await live.end(LOST, tell=False)
        await live.finished.wait()
        return live.reason

    async def on_settled(self, job_id: str) -> None:
        session_id = self._by_job.get(job_id)
        live = None if session_id is None else self._live.get(session_id)
        if live is not None and live.reason is None:
            await live.end(ENDED_BY_YOU)

    async def settle_after_restart(self) -> list[str]:
        ended = []
        for session_id in await self.store.unfinished():
            if session_id in self._live:
                continue
            if await self.store.end(session_id, state="failed", reason=LOST, now=self.now()):
                ended.append(session_id)
        if ended:
            log.info("swap.ended_by_restart", swaps=len(ended))
        await self.sweep_staging()
        with contextlib.suppress(Exception):
            await leftovers.repair_landings(self.store.database)
        return ended

    async def sweep_staging(self) -> int:
        named = await self.store.staged_paths()
        removed = await asyncio.to_thread(staging.sweep_named, self.staging, named)
        if removed:
            log.info("swap.staging_swept", files=removed)
        return removed

    async def sweep_manifests(self) -> int:
        swept = 0
        before = self.now() - MANIFEST_KEPT_SECONDS
        for manifest in await self.store.stale_manifests(before):
            if manifest.session_id in self._live:
                continue
            if await asyncio.to_thread(self.staged_is_ours, manifest.staged_path):
                await asyncio.to_thread(_remove, Path(str(manifest.staged_path)))
            await self.store.drop_manifest(manifest.session_id, manifest.file_key)
            swept += 1
        return swept

    async def release_files(self, asset_ids: Sequence[str]) -> int:
        return await leftovers.release_files(self.store, self.jobs, asset_ids, self.called_off)

    async def restore_files(self, stayed: Sequence[str], asked: Sequence[str]) -> int:
        return await leftovers.queue_again(self.jobs, self.called_off, stayed, asked)

    async def clear_staged(self, session_id: str) -> int:
        if session_id in self._live:
            return 0
        return await leftovers.clear_staged(self.store, session_id, self.staged_is_ours, _remove)


def _hosted_anew(live: _Live) -> bool:
    return isinstance(live, HostSession) and live.cut_at is not None and live.hosted_anew


def _streams_of(live: _Live, *, back: bool) -> Iterable[asyncio.Task[Any]]:
    if isinstance(live, HostSession):
        return live.streams_in if back else live.stream_tasks
    if isinstance(live, GuestSession):
        return (live.back_streams if back else live.streams).values()
    return ()  # pragma: no cover


SESSIONS: Part[SwapSessions] = Part("swap_sessions")


def register_handlers(sessions: SwapSessions) -> None:
    register_handler(SWAP_SESSION, sessions.task, name="Swapping with another Sift", watched=True)
    estimate_itself(SWAP_SESSION, sessions.time_left)
