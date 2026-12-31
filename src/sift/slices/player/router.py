# SPDX-License-Identifier: AGPL-3.0-or-later
"""The playback endpoints: the routes that return the media itself.

Every path comes from the access layer, denied and missing are one 404, and every byte is
`private, no-cache`, so no shared cache can answer without the permission check.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import FileResponse
from pydantic import Field

from sift.kernel import lanes, places, places_kept, places_served, wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.attention import PLAYED
from sift.kernel.content import (
    Asset,
    ContentStore,
    DerivativeKind,
    Location,
    LocationStatus,
    UserStateStore,
    VerdictProduct,
)
from sift.kernel.content.opened import OpenedFile, open_path, open_to_watch
from sift.kernel.front_door import on_sifts_own_device
from sift.kernel.ingress import Reason, media_name
from sift.kernel.jobs import PRESSED_PRIORITY, JobQueue, registered_families
from sift.kernel.jobs.failure_words import why_left_out
from sift.kernel.jobs.families import Family
from sift.kernel.long_paths import system_path
from sift.kernel.media_sources import CopiesAway, MissingAsset, NoReadableCopy, resolve
from sift.kernel.mp4 import NEEDS_REPAIR_BYTES
from sift.kernel.reach import refuse_one
from sift.kernel.serving import keeps, serve_file
from sift.kernel.storage_waits import HeardPath, heard
from sift.kernel.threads import on_serving_thread
from sift.kernel.told_outside import path_told
from sift.kernel.wire import Wire
from sift.kernel.wiring import HARDWARE, QUEUE, SETTINGS, SETTINGS_HUB, part_of
from sift.slices import media_jobs
from sift.slices.auth import csrf_protect, current_viewer, viewer_on
from sift.slices.player import policy, router_hls, router_sittings, tuning
from sift.slices.player.qualities import Quality, _qualities
from sift.slices.player.router_common import _CACHE_PRIVATE, _missing, _open, _player, log
from sift.slices.player.router_sittings import _resume_where
from sift.slices.player.service import (
    ByteRange,
    OpenMarks,
    PlayerService,
    Sent,
    byte_range,
    capped,
    doubt,
    doubted,
    plan_query,
    plan_said_if_slow,
    read_opened,
    watched,
)

router = APIRouter(tags=["player"])
router.include_router(router_hls.router)
router.include_router(router_sittings.router)


#: A stream whose first bytes took longer than this, in seconds, says where the time went.


def _needs_repair(asset: Asset) -> bool:
    """Whether this file's audio sits so far from its video that skipping through it stutters."""
    gap = asset.interleave_gap
    return gap is not None and gap >= NEEDS_REPAIR_BYTES


def _why_the_copy(asset: Asset) -> policy.Copy:
    """Which problem this file's second copy was written for, read off the stored asset."""
    return policy.Copy.REPAIRED if _needs_repair(asset) else policy.Copy.REPACKAGED


class Capabilities(Wire):
    """What the browser reported it can decode and read: only the client knows."""

    video_codecs: list[str] = Field(default_factory=list, max_length=32)
    #: The codecs also decoded at ten bits; empty reads as eight bits only, which converts.
    video_codecs_10bit: list[str] = Field(default_factory=list, max_length=32)
    audio_codecs: list[str] = Field(default_factory=list, max_length=32)
    containers: list[str] = Field(default_factory=list, max_length=32)
    #: Codecs the browser only said "maybe" to, planned as no; said in the plan's log line.
    video_codecs_maybe: list[str] = Field(default_factory=list, max_length=32)


class PlaybackPlan(Wire):
    """How this file will be played, and what the player should say about it."""

    route: str
    reason: str
    #: Which second copy this is, when a copy is played: the route says `remux` for both.
    copy_kind: str | None = None
    url: str
    scale_height: int | None = None
    projected_realtime: float | None = None
    streamable: bool = True
    duration_ms: int | None = None
    #: Where to start, in milliseconds, or None for the beginning.
    resume_ms: int | None = None
    #: How long the file must be on screen to count as a view, by the rule that judges the report
    #: (`policy.watch_needed`), so a tile can update without waiting for the player to close.
    view_at_ms: int = 0

    #: Every size this file can be watched at, in the menu's order.
    qualities: list[Quality] = Field(default=[])

    #: Why no copy can be read now, asked as a conversion asks: `gone` (its folder answers and the
    #: file is not in it) or `away` (its drive or share is not answering). None when one can.
    unreadable: Literal["gone", "away"] | None = None
    #: Whether a scan of the library folder it was in is waiting or running, which finds it if moved.
    scan_queued: bool = False


def _plan_url(base: str, plan: policy.Plan) -> str:
    """Where the browser asks for the plan's bytes."""
    # The cheap routes are the same request; `stream` picks the file.
    if plan.route in (policy.Route.DIRECT, policy.Route.REMUX, policy.Route.UNREAD):
        return f"{base}/stream"
    # The decision travels in the address, or later requests fall back to a full transcode.
    return f"{base}/hls/index.m3u8{plan_query(plan)}"


async def _recorded(
    access: Repository, viewer: Viewer, content: ContentStore, asset_id: str
) -> tuple[Asset, Path | None, tuple[str, ...]]:
    """The file, its repaired copy and the folders its copies are in, or the 404 `stream` would
    give, off Sift's own records."""
    asset = await _open(access, viewer, asset_id)
    repaired = await access.locate_derivative(viewer, asset.id, DerivativeKind.REMUX)
    present = await _present(content, asset.id)
    if repaired is None and all(one.inside_an_archive for one in present):
        # A picture in an archive is there only when the archive gives it up.
        held = await access.open_to_watch(viewer, asset.id) if present else None
        if held is None:
            raise _missing()
        held.let_go()
    return asset, repaired, tuple(one.root_id for one in present)


async def _present(content: ContentStore, asset_id: str) -> list[Location]:
    copies = await content.locations(asset_id)
    return [one for one in copies if one.status is LocationStatus.PRESENT]


async def _looked_for(
    content: ContentStore, queue: JobQueue, asset_id: str, folders: Sequence[str]
) -> tuple[Literal["gone", "away"] | None, bool, float]:
    """Why the file cannot be read, whether a scan for it is queued, and when its storage had said.

    Not asked for a file played as it is, whose own stream answers, unless a file in its folder
    would not open lately (`doubted`): the player then asks again, and Theater steps over the rest."""
    unreadable = await _unreadable(content, asset_id)
    looked = time.perf_counter()
    if unreadable is not None:
        doubt(folders)
    queued = unreadable is not None and await _scan_queued(content, queue, asset_id)
    return unreadable, queued, looked


@router.post("/assets/{asset_id}/playback", dependencies=[Depends(csrf_protect)])
async def plan_playback(
    asset_id: str,
    capabilities: Capabilities,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
    user_state: Annotated[UserStateStore, Depends(wiring.user_state)],
    player: Annotated[PlayerService, Depends(_player)],
    content: Annotated[ContentStore, Depends(wiring.content)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    fallback: bool = False,
) -> PlaybackPlan:
    """Decide how this browser should play this file: a POST, as the answer is the client's own.

    `fallback`: the element refused the file as planned, so it is converted.
    """
    asked = time.perf_counter()
    asset, repaired, folders = await _recorded(access, viewer, content, asset_id)
    opened = time.perf_counter()
    client = _client_of(capabilities)
    settings = part_of(request, SETTINGS)
    hardware = part_of(request, HARDWARE)
    max_height = await part_of(request, SETTINGS_HUB).get_app(MAX_TRANSCODE_HEIGHT_KEY)

    served = policy.as_served(asset, repaired=repaired is not None)

    await _second_copy(request, content, asset, client, repaired=repaired is not None)

    copy = _why_the_copy(asset) if repaired is not None else None
    plan = policy.decide(
        served,
        client,
        max_height=int(max_height),
        cpu_count=hardware.cpu_count,
        encoder_rate=player.encoder_rate,
        copy=copy,
        stored_container=asset.container,
        fallback=fallback,
    )
    del settings  # the plan needs none of it; kept explicit so the dependency is not re-added

    decided = time.perf_counter()
    unreadable, scan_queued, looked = None, False, None
    if repaired is None and (plan.route is not policy.Route.DIRECT or doubted(folders)):
        unreadable, scan_queued, looked = await _looked_for(content, queue, asset.id, folders)

    plan = await _unread(request, content, asset, plan, viewer)
    _say_planned(asset, capabilities, client, plan, fallback=fallback, looked=looked is not None)

    base = f"/api/assets/{asset_id}"
    url = _plan_url(base, plan)

    # Through the same rule that stored it, so a raised minimum applies now.
    state = await user_state.state_of(asset_id, viewer.id)
    resume_ms = await _resume_where(request, viewer.id, asset, state.resume_ms)
    plan_said_if_slow(asked, opened, decided, looked)

    return PlaybackPlan(
        route=plan.route.value,
        reason=plan.reason,
        # Only while the copy is what plays, so it says nothing of who else played the file.
        copy_kind=copy.value if copy is not None and plan.route is policy.Route.REMUX else None,
        url=url,
        scale_height=plan.scale_height,
        projected_realtime=plan.projected_realtime,
        streamable=plan.streamable,
        duration_ms=asset.duration_ms,
        resume_ms=resume_ms,
        view_at_ms=policy.watch_needed(asset.media_type, asset.duration_ms),
        qualities=_qualities(
            asset,
            plan,
            base=base,
            default_url=url,
            cpu_count=hardware.cpu_count,
            encoder_rate=player.encoder_rate,
        ),
        unreadable=unreadable,
        scan_queued=scan_queued,
    )


#: How long a plan waits to hear whether a copy can be opened; past it, the copy is away.
_REACH_SECONDS = 5.0


async def _unreadable(content: ContentStore, asset_id: str) -> Literal["gone", "away"] | None:
    """Whether a conversion could open this file now, by the lookup it makes, and if not, why."""
    try:
        async with asyncio.timeout(_REACH_SECONDS):
            await resolve(content, asset_id)
    except MissingAsset:
        raise _missing() from None
    except (CopiesAway, TimeoutError):
        return "away"
    except NoReadableCopy:
        return "gone"
    return None


async def _scan_queued(content: ContentStore, queue: JobQueue, asset_id: str) -> bool:
    """Whether a walk of a library folder holding a copy of this file is waiting or running."""
    roots = {location.root_id for location in await content.locations(asset_id)}
    walks = [kind for kind, family in registered_families().items() if family is Family.SCAN]
    for kind in walks:
        if any(payload.get("root_id") in roots for payload in await queue.live_payloads(kind)):
            return True
    return False


def _answer(capabilities: Capabilities, vcodec: str, *, ten_bit: bool) -> str:
    """What the report said about this codec: yes, maybe or no."""
    said = capabilities.video_codecs_10bit if ten_bit else capabilities.video_codecs
    if vcodec in (one.lower() for one in said):
        return "yes"
    if vcodec in (one.lower() for one in capabilities.video_codecs_maybe):
        return "maybe"
    return "no"


def _say_planned(
    asset: Asset,
    capabilities: Capabilities,
    client: policy.ClientCapabilities,
    plan: policy.Plan,
    *,
    fallback: bool,
    looked: bool,
) -> None:
    """One line per plan, so which route a window took can be read after the fact; `looked` is
    whether the file was looked for on its disk first."""
    vcodec = (asset.vcodec or "").lower()
    ten_bit = asset.bit_depth is not None and asset.bit_depth > 8
    log.info(
        "player.planned",
        asset_id=asset.id,
        route=plan.route.value,
        reason=policy.reason_code(asset, client, plan, fallback=fallback),
        vcodec=vcodec or None,
        container=(asset.container or "").lower() or None,
        bit_depth=asset.bit_depth,
        can_play=_answer(capabilities, vcodec, ten_bit=ten_bit) if vcodec else None,
        realtime=None if plan.projected_realtime is None else round(plan.projected_realtime, 1),
        fallback=fallback,
        looked=looked,
    )


def _client_of(capabilities: Capabilities) -> policy.ClientCapabilities:
    return policy.ClientCapabilities(
        video_codecs=frozenset(c.lower() for c in capabilities.video_codecs),
        video_codecs_10bit=frozenset(c.lower() for c in capabilities.video_codecs_10bit),
        audio_codecs=frozenset(c.lower() for c in capabilities.audio_codecs),
        containers=frozenset(c.lower() for c in capabilities.containers),
    )


async def _unread(
    request: Request, content: ContentStore, asset: Asset, plan: policy.Plan, viewer: Viewer
) -> policy.Plan:
    # An unread file is read now, ahead of the queue, unless the read already failed.
    unread = asset.media_type == "video" and asset.probed_at is None
    given_up = await content.verdict_of(asset.id, VerdictProduct.PROBE) if unread else None
    if given_up is not None and given_up.code == Reason.FORMAT_NOT_PROCESSED.value:
        # In a box the browser opens too: handed over as it is, it plays as a black picture.
        plan = policy.Plan(route=policy.Route.UNREAD, reason="", streamable=True)
    if plan.route is policy.Route.UNREAD:
        if given_up is not None and not given_up.transient:
            # A tool's own words can name a path: only an admin reads them, after the code's sentence.
            said = why_left_out(given_up.code, given_up.reason)
            if viewer.is_admin and given_up.reason != said:
                said = f"{said} Details: {given_up.reason}"
            plan = replace(plan, reason=said)
        else:
            await _read(request, asset.id)
    return plan


async def _read(request: Request, asset_id: str) -> None:
    """Ask for this file to be read, at the priority of somebody waiting for it; fire and forget.

    Asked even when a read is coming: `dedupe` raises a waiting read to this priority.
    """
    queue = part_of(request, QUEUE)
    try:
        await queue.enqueue(
            media_jobs.PROBE, {"asset_id": asset_id}, priority=PRESSED_PRIORITY, dedupe=True
        )
    except Exception as error:
        log.info("player.read_not_queued", asset_id=asset_id, detail=str(error))


async def _second_copy(
    request: Request,
    content: ContentStore,
    asset: Asset,
    client: policy.ClientCapabilities,
    *,
    repaired: bool,
) -> None:
    """A second copy is created the first time it is wanted, in the background, and kept while it
    is played: one nobody plays is dropped (`media_jobs.UNPLAYED_COPIES`)."""
    if repaired:
        await content.copy_played(asset.id)
    elif _needs_repair(asset):
        await _repackage(request, asset.id, media_jobs.BECAUSE_INTERLEAVE)
    elif policy.needs_repackaging(asset, client):
        await _repackage(request, asset.id, media_jobs.BECAUSE_CONTAINER)


async def _repackage(request: Request, asset_id: str, because: str) -> None:
    """Ask for a second copy of this file, unless one is already being created; fire and forget."""
    queue = part_of(request, QUEUE)
    payload = {"asset_id": asset_id, "because": because}
    try:
        # `is_live` covers a copy already running, which `dedupe` does not.
        if await queue.is_live(media_jobs.REMUX, payload):
            return
        await queue.enqueue(media_jobs.REMUX, payload, dedupe=True, requested_by=None)
    except Exception as error:
        log.info("player.repackage_not_queued", asset_id=asset_id, detail=str(error))


class LocalFile(Wire):
    """Where this asset's file is, for a caller that could actually open it."""

    path: str | None = None
    """The absolute path, or None when the caller is not on this machine or is a guest. See the
    route."""

    shared_path: str | None = None
    r"""The same file named in a way that means the same thing on ANY computer, or None.

    THIS IS WHAT MAKES A DRAG ON A SECOND COMPUTER COST NOTHING. A library on a network share is
    reachable from every machine that can see the share, so there is no reason for a second Sift to
    copy a video across the network in order to hand it to something running beside it: it can
    hand over the share path and let the receiving application read it exactly as the first machine
    would.

    ONLY A UNC PATH QUALIFIES, and the distinction is the whole safety of it. `\\nas\Media\a.mp4`
    names a server and a share, so it is the same file wherever it is opened. `D:\Media\a.mp4` is a
    different file on every computer that happens to have a D: drive, and handing one of those to
    another machine is how a drag quietly produces somebody else's video.

    It is answered to remote callers, which the plain `path` deliberately is not. What it discloses
    is the name of a share on the local network, to somebody the library has already agreed may
    watch and download the file itself, and the caller still has to be able to reach that share.
    """

    filename: str
    """What the file is called. Answered in both cases: it is what a fetched copy gets named."""

    size_bytes: int | None = None
    """So a download can show progress. None when the row has never been probed. For a file that
    holds a place, the size of the copy without it, which is what arrives."""

    holds_a_place: bool = False
    """The file says where it was made, so it never leaves as it is: `path` and `shared_path` are
    None, whoever asks, and the shell fetches the copy without the place from `/outgoing`
    instead of the original from `/stream`."""


def _machine_independent(path: Path) -> str | None:
    r"""The path, when it names the same file on any computer (UNC); otherwise None.

    `\\?\` and `\\.\` name a local device, so they are excluded. None from outside the home
    network, where no share can be reached.
    """
    text = path_told(str(path))
    if not text.startswith("\\\\"):
        return None
    if text.startswith("\\\\?\\") or text.startswith("\\\\.\\"):
        return None
    return text


@router.get("/assets/{asset_id}/local-file")
async def local_file(
    asset_id: str,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> LocalFile:
    """Where the file is, so the desktop shell can drag it into another application.

    The path comes from `Repository.locate`; `path` is None off this machine, and a guest is given
    neither path, so their drag is always a copy.
    """
    # Not through `_open`: the vault's owner is told what stopped a deliberate drag.
    asset = await access.open_asset(viewer, asset_id)
    if asset is None:
        raise await refuse_one(access, viewer, asset_id, _missing)
    await _may_take_it_out(request, viewer)
    located = await access.locate(viewer, asset.id)
    if located is None:
        raise _missing()
    # The name on disk is an admin's; anybody else is told the name it was imported under.
    filename = (
        located.name
        if viewer.is_admin
        else media_name(asset.original_filename or located.name, located)
    )

    # A file that says where it was made is never dragged as it is: the shell fetches `outgoing`.
    try:
        unplaced = await _heard(located, places.size_without_places)
    except places.CannotRemovePlaces as refusal:
        raise _cannot_take_the_place_out() from refusal
    except (OSError, lanes.StoppedAnswering):
        raise _missing() from None
    if unplaced is not None:
        return LocalFile(
            filename=filename,
            size_bytes=unplaced,
            holds_a_place=True,
        )

    return LocalFile(
        path=str(located) if viewer.is_admin and on_sifts_own_device(request) else None,
        # A network share reachable from both machines saves copying the file across.
        shared_path=_machine_independent(located) if viewer.is_admin else None,
        filename=filename,
        size_bytes=asset.size_bytes,
    )


#: The words save to device refuses with, so a drag and Copy image say the same.
SAVING_TURNED_OFF = "an admin has turned off saving files to your device"
_SAVE_TO_DEVICE_KEY = "guests.can_save_to_device"


async def _may_take_it_out(request: Request, viewer: Viewer) -> None:
    """A file leaves Sift for a guest only while saving to their device is turned on."""
    if viewer.is_admin:
        return
    if not await part_of(request, SETTINGS_HUB).get_app(_SAVE_TO_DEVICE_KEY):
        raise HTTPException(status.HTTP_403_FORBIDDEN, SAVING_TURNED_OFF)


def _cannot_take_the_place_out() -> HTTPException:
    """The refusal of a file whose location cannot be taken out: it does not leave with it."""
    return HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "Sift couldn't remove the GPS location from this file, so the file can't be copied "
        "out of Sift.",
    )


@router.get("/assets/{asset_id}/outgoing")
async def outgoing(
    asset_id: str,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> Response:
    """The file as it may leave Sift: its own bytes, or a copy with every location taken out.

    What a drag out and Copy image fetch; same authority as `stream`, and for a guest only while
    saving to their device is turned on.
    """
    asset = await _open(access, viewer, asset_id)
    await _may_take_it_out(request, viewer)
    path = await access.locate(viewer, asset.id)
    try:
        if path is None or not await _heard(path, lambda one: os.path.isfile(system_path(one))):
            raise _missing()
        media_type = asset.mime or "application/octet-stream"
        if request.method == "HEAD":
            await _heard(path, places.places_in)
    except places.CannotRemovePlaces as refusal:
        raise _cannot_take_the_place_out() from refusal
    except lanes.StoppedAnswering:
        raise _missing() from None
    unplaced = None if request.method == "HEAD" else await _the_copy(request, path)
    return FileResponse(
        system_path(unplaced or path), media_type=media_type, headers=dict(_CACHE_PRIVATE)
    )


async def _heard[T](path: Path, work: Callable[[Path], T]) -> T:
    """`work` on a file, on a serving thread, given up when the file's storage stops answering."""
    return await heard(path, lambda waited: work(HeardPath(path, waited)), on=on_serving_thread)


@router.head("/assets/{asset_id}/outgoing", include_in_schema=False)
async def outgoing_head(
    asset_id: str,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> Response:
    """The same question as `outgoing` without the bytes; 422 when the location cannot go."""
    return await outgoing(asset_id, request, access, viewer)


@router.get("/assets/{asset_id}/stream")
async def stream(
    asset_id: str,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> Response:
    """The file itself, over HTTP range requests. No ffmpeg runs.

    To anyone but an admin, never with a place in it: blanked where it lies as it is read
    (`places_served`), or the door's copy where a blank would change the file's length, or a 422
    where nobody can say the file carries none. Who is asking is asked again during a long send.
    """
    asked = time.perf_counter()
    asset = await _open(access, viewer, asset_id)
    opened = time.perf_counter()
    # A file whose audio sits far from its video is served from its repaired copy, and as it is
    # where that copy does not open: the fault is then in what Sift keeps, never the library's.
    repaired = await access.locate_derivative(viewer, asset.id, DerivativeKind.REMUX)
    derived = time.perf_counter()
    listed: list[float] = []
    held = None if repaired is None else await _kept_opened(repaired)
    from_copy = held is not None
    if held is None:
        held = await access.open_to_watch(viewer, asset.id, listed=listed)
    if held is None:
        doubt([one.root_id for one in await _present(part_of(request, wiring.CONTENT), asset.id)])
        raise _missing()
    marks = OpenMarks(asked, opened, derived, (listed or [derived])[0], time.perf_counter())
    try:
        return await _streamed(request, access, viewer, asset, held, marks, from_copy)
    except BaseException:
        held.let_go()
        raise


async def _kept_opened(path: Path) -> OpenedFile | None:
    """A copy Sift keeps, open; None for one that is not there."""
    try:
        return await open_to_watch(path, partial(open_path, path))
    except (OSError, lanes.StoppedAnswering):
        return None


async def _streamed(
    request: Request,
    access: Repository,
    viewer: Viewer,
    asset: Asset,
    held: OpenedFile,
    marks: OpenMarks,
    repaired: bool,
) -> Response:
    """The answer that sends an open file, which it closes; one that sends nothing closes it now."""
    blanks, copy = (
        (None, None) if viewer.is_admin else await _unplaced(request, held.path, held.stat)
    )
    if copy is not None:
        held.let_go()
        kept = await _kept_opened(copy)
        if kept is None:
            raise _missing()
        held = kept

    size = held.stat.st_size
    raw_range = request.headers.get("range")
    try:
        span = byte_range(raw_range, size)
    except ValueError:
        held.let_go()
        return Response(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            headers={"Content-Range": f"bytes */{size}", **_CACHE_PRIVATE},
        )

    # A repaired copy is always MP4, so the type is what is sent.
    media_type = policy.REPAIRED_MIME if repaired else (asset.mime or "application/octet-stream")
    # `Accept-Ranges` lets the player seek.
    headers = {"Accept-Ranges": "bytes", **_CACHE_PRIVATE}
    # A picture opened isn't a clip playing.
    played = PLAYED.now if asset.media_type == "video" else None

    def sent(span: ByteRange) -> AsyncIterator[bytes]:
        read = read_opened(held, span, gone=request.is_disconnected, played=played)
        allowed = _while_allowed(read, request, access, viewer, asset.id)
        return watched(held.path, places_served.blanked(allowed, span.start, blanks), marks)

    if span is None:
        headers["Content-Length"] = str(size)
        whole = byte_range(f"bytes=0-{size - 1}", size) if size else None
        if whole is None:
            held.let_go()
            return Response(
                status_code=status.HTTP_200_OK,
                headers=headers,
                media_type=media_type,
            )
        return Sent(
            held,
            sent(whole),
            status_code=status.HTTP_200_OK,
            media_type=media_type,
            headers=headers,
        )

    span = capped(span, raw_range, tuning.MAX_OPEN_RANGE_BYTES)
    headers["Content-Range"] = span.content_range
    headers["Content-Length"] = str(span.length)
    return Sent(
        held,
        sent(span),
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type=media_type,
        headers=headers,
    )


async def _unplaced(
    request: Request, path: Path, stat: os.stat_result
) -> tuple[places_served.Blanks | None, Path | None]:
    """How a file reaches somebody who is not an admin: the blanks laid over it as it is read, or
    the door's copy to send instead; neither for a file with no place."""
    try:
        blanks = await heard(
            path,
            lambda waited: places_served.blanks_for(HeardPath(path, waited), stat),
            on=on_serving_thread,
        )
        return blanks, None
    except places_served.NeedsACopy:
        return None, await _the_copy(request, path)
    except places.CannotRemovePlaces as refusal:
        raise _cannot_take_the_place_out() from refusal
    except (OSError, lanes.StoppedAnswering):
        raise _missing() from None


async def _the_copy(request: Request, path: Path) -> Path | None:
    """The door's kept copy of a file with its places taken out; None when it holds none."""
    folder = wiring.settings(request).cache_dir / places.OUTGOING_FOLDER
    try:
        return await _heard(path, lambda asked: places_kept.kept_copy(asked, folder))
    except places.CannotRemovePlaces as refusal:
        raise _cannot_take_the_place_out() from refusal
    except lanes.StoppedAnswering:
        raise _missing() from None


async def _while_allowed(
    chunks: AsyncIterator[bytes],
    request: Request,
    access: Repository,
    viewer: Viewer,
    asset_id: str,
) -> AsyncIterator[bytes]:
    """A long send's chunks, stopped when its session ends, its user is turned off or demoted, or
    the file is no longer theirs to have: asked again every `RECHECK_BYTES` or `RECHECK_SECONDS`.
    """
    sent = 0
    asked = time.monotonic()
    async for chunk in chunks:
        sent += len(chunk)
        if sent >= tuning.RECHECK_BYTES or time.monotonic() - asked >= tuning.RECHECK_SECONDS:
            sent, asked = 0, time.monotonic()
            if not await _still_allowed(request, access, viewer, asset_id):
                log.info("player.stream_stopped_no_longer_allowed", asset_id=asset_id)
                return
        yield chunk


async def _still_allowed(
    request: Request, access: Repository, viewer: Viewer, asset_id: str
) -> bool:
    """Whether the session behind this send would still be given the file now, as it was."""
    found = await viewer_on(request)
    now = found.viewer
    if found.locked or now is None or now.id != viewer.id or now.is_admin != viewer.is_admin:
        return False
    return await access.can_view(now, asset_id)


# HEAD on every route that answers with bytes, out of the schema and delegating to the GET.
@router.head("/assets/{asset_id}/stream", include_in_schema=False)
async def stream_head(
    asset_id: str,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> Response:
    return await stream(asset_id, request, access, viewer)


@router.get("/assets/{asset_id}/rendition")
async def rendition(
    asset_id: str,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> Response:
    """A photograph as a JPEG, for a browser that cannot draw the original. No decoder runs.

    Only a still's copy is answered; a 404 covers every kind of miss.
    """
    try:
        served = await access.serve_derivative(viewer, asset_id, DerivativeKind.RENDITION)
    except ValueError:
        # A row naming a path outside the cache: nothing to serve.
        raise _missing() from None
    if served is None or served.path.suffix.lower() != ".jpg":
        raise _missing()
    return await serve_file(
        request,
        served.path,
        media_type="image/jpeg",
        headers=keeps(request, version=served.version, concealed=served.concealed),
    )


MAX_TRANSCODE_HEIGHT_KEY = "playback.max_transcode_height"

#: How much disk the converted copies may take up.
CACHE_MAX_GB_KEY = "playback.cache_max_gb"
LOOP_MODE_KEY = "playback.loop_mode"
VOLUME_KEY = "playback.volume"
MUTED_KEY = "playback.muted"
DWELL_PICTURES_KEY = "playback.dwell_pictures"
