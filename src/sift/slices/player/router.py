# SPDX-License-Identifier: AGPL-3.0-or-later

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


def _needs_repair(asset: Asset) -> bool:
    gap = asset.interleave_gap
    return gap is not None and gap >= NEEDS_REPAIR_BYTES


def _why_the_copy(asset: Asset) -> policy.Copy:
    return policy.Copy.REPAIRED if _needs_repair(asset) else policy.Copy.REPACKAGED


class Capabilities(Wire):
    """What the browser reported it can decode and read: only the client knows."""

    video_codecs: list[str] = Field(default_factory=list, max_length=32)
    video_codecs_10bit: list[str] = Field(default_factory=list, max_length=32)
    audio_codecs: list[str] = Field(default_factory=list, max_length=32)
    containers: list[str] = Field(default_factory=list, max_length=32)
    video_codecs_maybe: list[str] = Field(default_factory=list, max_length=32)


class PlaybackPlan(Wire):
    """How this file will be played, and what the player should say about it."""

    route: str
    reason: str
    copy_kind: str | None = None
    url: str
    scale_height: int | None = None
    projected_realtime: float | None = None
    streamable: bool = True
    duration_ms: int | None = None
    resume_ms: int | None = None
    view_at_ms: int = 0

    qualities: list[Quality] = Field(default=[])

    unreadable: Literal["gone", "away"] | None = None
    scan_queued: bool = False


def _plan_url(base: str, plan: policy.Plan) -> str:
    if plan.route in (policy.Route.DIRECT, policy.Route.REMUX, policy.Route.UNREAD):
        return f"{base}/stream"
    return f"{base}/hls/index.m3u8{plan_query(plan)}"


async def _recorded(
    access: Repository, viewer: Viewer, content: ContentStore, asset_id: str
) -> tuple[Asset, Path | None, tuple[str, ...]]:
    asset = await _open(access, viewer, asset_id)
    repaired = await access.locate_derivative(viewer, asset.id, DerivativeKind.REMUX)
    present = await _present(content, asset.id)
    if repaired is None and all(one.inside_an_archive for one in present):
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
    del settings

    decided = time.perf_counter()
    unreadable, scan_queued, looked = None, False, None
    if repaired is None and (plan.route is not policy.Route.DIRECT or doubted(folders)):
        unreadable, scan_queued, looked = await _looked_for(content, queue, asset.id, folders)

    plan = await _unread(request, content, asset, plan, viewer)
    _say_planned(asset, capabilities, client, plan, fallback=fallback, looked=looked is not None)

    base = f"/api/assets/{asset_id}"
    url = _plan_url(base, plan)

    state = await user_state.state_of(asset_id, viewer.id)
    resume_ms = await _resume_where(request, viewer.id, asset, state.resume_ms)
    plan_said_if_slow(asked, opened, decided, looked)

    return PlaybackPlan(
        route=plan.route.value,
        reason=plan.reason,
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


_REACH_SECONDS = 5.0


async def _unreadable(content: ContentStore, asset_id: str) -> Literal["gone", "away"] | None:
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
    roots = {location.root_id for location in await content.locations(asset_id)}
    walks = [kind for kind, family in registered_families().items() if family is Family.SCAN]
    for kind in walks:
        if any(payload.get("root_id") in roots for payload in await queue.live_payloads(kind)):
            return True
    return False


def _answer(capabilities: Capabilities, vcodec: str, *, ten_bit: bool) -> str:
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
    unread = asset.media_type == "video" and asset.probed_at is None
    given_up = await content.verdict_of(asset.id, VerdictProduct.PROBE) if unread else None
    if given_up is not None and given_up.code == Reason.FORMAT_NOT_PROCESSED.value:
        # quirk: A browser plays a file it can open but not decode as a black picture
        plan = policy.Plan(route=policy.Route.UNREAD, reason="", streamable=True)
    if plan.route is policy.Route.UNREAD:
        if given_up is not None and not given_up.transient:
            said = why_left_out(given_up.code, given_up.reason)
            if viewer.is_admin and given_up.reason != said:
                said = f"{said} Details: {given_up.reason}"
            plan = replace(plan, reason=said)
        else:
            await _read(request, asset.id)
    return plan


async def _read(request: Request, asset_id: str) -> None:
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
    if repaired:
        await content.copy_played(asset.id)
    elif _needs_repair(asset):
        await _repackage(request, asset.id, media_jobs.BECAUSE_INTERLEAVE)
    elif policy.needs_repackaging(asset, client):
        await _repackage(request, asset.id, media_jobs.BECAUSE_CONTAINER)


async def _repackage(request: Request, asset_id: str, because: str) -> None:
    queue = part_of(request, QUEUE)
    payload = {"asset_id": asset_id, "because": because}
    try:
        if await queue.is_live(media_jobs.REMUX, payload):
            return
        await queue.enqueue(media_jobs.REMUX, payload, dedupe=True, requested_by=None)
    except Exception as error:
        log.info("player.repackage_not_queued", asset_id=asset_id, detail=str(error))


class LocalFile(Wire):
    """Where this asset's file is, for a caller that could actually open it."""

    path: str | None = None

    shared_path: str | None = None

    filename: str

    size_bytes: int | None = None

    holds_a_place: bool = False


def _machine_independent(path: Path) -> str | None:
    # quirk: Windows reads a path that begins \\?\ or \\.\ as a local device, not as a share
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
    asset = await access.open_asset(viewer, asset_id)
    if asset is None:
        raise await refuse_one(access, viewer, asset_id, _missing)
    await _may_take_it_out(request, viewer)
    located = await access.locate(viewer, asset.id)
    if located is None:
        raise _missing()
    filename = (
        located.name
        if viewer.is_admin
        else media_name(asset.original_filename or located.name, located)
    )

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
        shared_path=_machine_independent(located) if viewer.is_admin else None,
        filename=filename,
        size_bytes=asset.size_bytes,
    )


SAVING_TURNED_OFF = "an admin has turned off saving files to your device"
_SAVE_TO_DEVICE_KEY = "guests.can_save_to_device"


async def _may_take_it_out(request: Request, viewer: Viewer) -> None:
    if viewer.is_admin:
        return
    if not await part_of(request, SETTINGS_HUB).get_app(_SAVE_TO_DEVICE_KEY):
        raise HTTPException(status.HTTP_403_FORBIDDEN, SAVING_TURNED_OFF)


def _cannot_take_the_place_out() -> HTTPException:
    return HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "Sift couldn't remove this file's GPS location, so you can't save it to your device.",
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

    media_type = policy.REPAIRED_MIME if repaired else (asset.mime or "application/octet-stream")
    headers = {"Accept-Ranges": "bytes", **_CACHE_PRIVATE}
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
    found = await viewer_on(request)
    now = found.viewer
    if found.locked or now is None or now.id != viewer.id or now.is_admin != viewer.is_admin:
        return False
    return await access.can_view(now, asset_id)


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

CACHE_MAX_GB_KEY = "playback.cache_max_gb"
LOOP_MODE_KEY = "playback.loop_mode"
VOLUME_KEY = "playback.volume"
MUTED_KEY = "playback.muted"
DWELL_PICTURES_KEY = "playback.dwell_pictures"
