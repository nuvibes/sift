# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, status
from fastapi.websockets import WebSocketDisconnect
from pydantic import Field

from sift.kernel.access import Viewer
from sift.kernel.changes import About, AssetOpinion, ChangeBus, RemoteCommand, Subscription
from sift.kernel.http import origin_is_allowed
from sift.kernel.jobs.glance import QueueGlance
from sift.kernel.log import get_logger
from sift.kernel.wire import Wire
from sift.kernel.wiring import CHANGES, QUEUE_GLANCE, SETTINGS, part_of, part_or_none
from sift.slices.auth import current_viewer, viewer_on
from sift.slices.live import tuning

log = get_logger(__name__)

router = APIRouter(prefix="/live", tags=["live"])

_POLICY_VIOLATION = status.WS_1008_POLICY_VIOLATION


class LiveState(Wire):
    """Where a user's view stands; one shape for both addresses, so its type is generated."""

    about: list[About]
    marker: str
    opinions: list[AssetOpinion] = Field(default_factory=list)
    more_opinions: bool = False
    commands: list[RemoteCommand] = Field(default_factory=list)
    queue: QueueGlance | None = None


REPAIRED = tuple(about for about in About if about not in {About.OPINIONS, About.REMOTE})


def _marker(bus: ChangeBus, viewer: Viewer) -> str:
    return bus.mark_for(viewer.id, admin=viewer.is_admin)


async def _close(websocket: WebSocket, code: int) -> None:
    try:
        await websocket.close(code=code)
    except (WebSocketDisconnect, RuntimeError):
        return


@router.get("")
async def live_state(
    request: Request,
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> LiveState:
    """Where this user's view stands right now; 429 when at the live connection limit."""
    bus = part_of(request, CHANGES)
    if bus.open_for(viewer.id) >= tuning.MAX_CONNECTIONS_PER_USER:
        log.warning("live.state_refused_too_many", open_for_user=bus.open_for(viewer.id))
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too many live connections are open for this user",
            headers={"Retry-After": str(tuning.FULL_AGAIN_SECONDS)},
        )
    return LiveState(
        about=[],
        marker=_marker(bus, viewer),
        opinions=[],
        more_opinions=False,
    )


@router.websocket("/stream")
async def stream_changes(websocket: WebSocket) -> None:
    """Tell this browser when what it is drawing has changed, re-checking the user on every beat."""
    settings = part_of(websocket, SETTINGS)
    if not origin_is_allowed(
        websocket.headers.get("origin"),
        websocket.headers.get("host"),
        tuple(settings.cors_origins),
    ):
        log.warning("live.stream_rejected_origin")
        await _close(websocket, _POLICY_VIOLATION)
        return

    found = await viewer_on(websocket)
    if found.locked or found.viewer is None:
        await _close(websocket, _POLICY_VIOLATION)
        return
    viewer = found.viewer

    bus = part_of(websocket, CHANGES)
    if bus.open_for(viewer.id) >= tuning.MAX_CONNECTIONS_PER_USER:
        log.warning("live.stream_refused_too_many", open_for_user=bus.open_for(viewer.id))
        await _close(websocket, _POLICY_VIOLATION)
        return

    since = websocket.query_params.get("since")
    await websocket.accept()
    subscription = bus.subscribe(viewer.id)
    try:
        await _feed(websocket, subscription, bus, since=since)
    finally:
        bus.release(subscription)


async def _feed(
    websocket: WebSocket, subscription: Subscription, bus: ChangeBus, *, since: str | None
) -> None:
    told: QueueGlance | None = None
    look_until = 0.0
    while True:
        found = await viewer_on(websocket)
        if found.locked or found.viewer is None:
            log.info("live.stream_closed_no_longer_allowed")
            await _close(websocket, _POLICY_VIOLATION)
            return

        marker = _marker(bus, found.viewer)
        pending = subscription.take(as_admin=found.viewer.is_admin)
        waiting = list(pending.about)
        if since is not None and since != marker:
            waiting = sorted({*waiting, *REPAIRED})
        since = None

        moved, queue = About.JOBS in waiting, None
        if (moved or time.monotonic() < look_until) and not pending.commands:
            queue = await _queue_for(websocket, found.viewer)
            if queue is not None and not moved and queue != told:
                waiting = sorted({*waiting, About.JOBS})
            told = queue or told
            if moved or not _under_way(told):
                look_until = (
                    time.monotonic() + tuning.LOOKED_AT_AGAIN_SECONDS if _under_way(told) else 0.0
                )

        if waiting:
            message = LiveState(
                about=waiting,
                marker=marker,
                opinions=list(pending.opinions),
                more_opinions=pending.more_opinions,
                commands=list(pending.commands),
                queue=queue if About.JOBS in waiting else None,
            )
            if not await _send(websocket, message):
                return
        if not await _rest(websocket, subscription.wake):
            return


def _under_way(told: QueueGlance | None) -> bool:
    return told is not None and (told.importing.files + told.arriving + told.working) > 0


async def _queue_for(websocket: WebSocket, viewer: Viewer) -> QueueGlance | None:
    glance = part_or_none(websocket, QUEUE_GLANCE)
    if glance is None or not viewer.is_admin:
        return None
    try:
        async with asyncio.timeout(tuning.GLANCE_DEADLINE_SECONDS):
            return await glance(viewer)
    except Exception as exc:
        log.warning("live.queue_not_read", error=str(exc) or type(exc).__name__)
        return None


async def _rest(websocket: WebSocket, wake: asyncio.Event) -> bool:
    # quirk: Starlette tells of a tab that closed quietly only to a read of its WebSocket
    received = asyncio.ensure_future(websocket.receive())
    woken = asyncio.ensure_future(wake.wait())
    try:
        done, _ = await asyncio.wait(
            {received, woken}, timeout=tuning.BEAT_SECONDS, return_when=asyncio.FIRST_COMPLETED
        )
    finally:
        for waiting in (received, woken):
            if not waiting.done():
                waiting.cancel()
    if received in done:
        # quirk: An asyncio task keeps its failure to itself until its result is read
        received.result()
        return False
    return True


async def _send(websocket: WebSocket, state: LiveState) -> bool:
    try:
        async with asyncio.timeout(tuning.SEND_DEADLINE_SECONDS):
            await websocket.send_json(state.model_dump(mode="json"))
    except TimeoutError:
        log.info("live.stream_closed_too_slow")
        await _close(websocket, status.WS_1013_TRY_AGAIN_LATER)
        return False
    except (WebSocketDisconnect, RuntimeError):
        # quirk: Starlette raises RuntimeError, not a disconnect, when a WebSocket is torn down in the middle of a send
        return False
    return True
