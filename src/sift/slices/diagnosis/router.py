# SPDX-License-Identifier: AGPL-3.0-or-later
"""Start, Stop, the kept recordings and their export, and the network probe; admin only."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi import Path as InPath
from starlette.routing import BaseRoute

from sift.kernel import wiring
from sift.kernel.access import Viewer
from sift.kernel.front_door import on_sifts_own_device
from sift.kernel.hardware import HardwareReport
from sift.kernel.log import get_logger
from sift.kernel.threads import in_turn
from sift.kernel.wiring import HARDWARE, SETTINGS, part_of, part_or_none
from sift.slices.auth import require_admin
from sift.slices.diagnosis import kept
from sift.slices.diagnosis.models import (
    BrowserHalf,
    KeptRecording,
    RecordedDevice,
    RecorderState,
    Recording,
    RecordingRunning,
    RecordingStarted,
    RecordingStop,
)
from sift.slices.diagnosis.recorder import RECORDER, AlreadyRecording, NotRecording
from sift.slices.diagnosis.sources import reader

router = APIRouter(tags=["diagnosis"])
log = get_logger(__name__)

#: The fixed size of the throughput probe's body.
PROBE_BYTES = 1024 * 1024

#: What a browser names a request by when it is none of the server's own routes.
OTHER_ROUTE = "other"

RecordingId = Annotated[str, InPath(pattern=r"^[0-9A-HJKMNP-TV-Z]{26}$")]
Admin = Annotated[Viewer, Depends(require_admin)]

_NOT_FOUND = "That recording is no longer kept."


def _leaves(routes: list[BaseRoute]) -> Iterator[str]:
    for one in routes:
        # An included router is a wrapper here, its routes held underneath.
        included = getattr(one, "original_router", None)
        if included is not None:
            yield from _leaves(included.routes)
        elif hasattr(one, "routes") and not hasattr(one, "methods"):
            yield from _leaves(one.routes)
        elif isinstance(path := getattr(one, "path", None), str):
            yield path


def route_templates(routes: list[BaseRoute]) -> list[str]:
    """Every route by the name its log line gives it: the template, without the mount's prefix."""
    return sorted(set(_leaves(routes)))


def by_template(browser: BrowserHalf, known: set[str]) -> dict[str, Any]:
    """The browser's half, each request named only by a route template the server declares."""
    kept_half = browser.model_dump()
    for one in kept_half["requests"]:
        if one["route"] not in known:
            one["route"], one["correlation_id"] = OTHER_ROUTE, None
    return kept_half


def sifts_own_device(report: HardwareReport) -> RecordedDevice:
    """The device running Sift, its memory as Settings > Performance says it."""
    memory = report.installed_ram_bytes or report.total_ram_bytes
    return RecordedDevice(
        cores=report.cpu_count,
        memory_gb=round(memory / 1024**3) if memory else None,
        runs_sift=True,
    )


def _finisher(data_dir: Path) -> Any:
    async def finish(document: dict[str, Any]) -> dict[str, Any]:
        await asyncio.to_thread(kept.save, data_dir, document)
        shown = await in_turn(kept.detail, document)
        log.info(
            "diagnosis.recorded",
            recording=document["id"],
            findings=[one["name"] for one in shown["findings"]],
            explained=shown["explained_share"],
        )
        return shown

    return finish


@router.get("/diagnosis/probe", status_code=status.HTTP_204_NO_CONTENT)
async def probe(_admin: Admin) -> Response:
    """Answers nothing at once: a browser times the round trip."""
    return Response(status_code=status.HTTP_204_NO_CONTENT, headers={"cache-control": "no-store"})


@router.get(
    "/diagnosis/probe/download",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def probe_download(_admin: Admin) -> Response:
    """A fixed size that does not compress, so a browser times the network's own rate."""
    return Response(
        os.urandom(PROBE_BYTES),
        media_type="application/octet-stream",
        headers={"cache-control": "no-store"},
    )


@router.get("/diagnosis", response_model=RecorderState)
async def state(request: Request, _admin: Admin) -> RecorderState:
    running = RECORDER.running
    data_dir = Path(part_of(request, SETTINGS).data_dir)
    listed = await asyncio.to_thread(kept.listed, data_dir)
    return RecorderState(
        running=None
        if running is None
        else RecordingRunning(
            id=running.id,
            started_at=running.started_at.isoformat(),
            seconds_left=round(max(0.0, running.ends_at - time.monotonic()), 1),
            ended_by_itself=running.ended_by_itself,
        ),
        kept=[KeptRecording(**one) for one in listed],
    )


@router.post("/diagnosis/start", response_model=RecordingStarted)
async def start(request: Request, _admin: Admin) -> RecordingStarted:
    """One recording at a time per installation."""
    data_dir = Path(part_of(request, SETTINGS).data_dir)
    read = reader(
        backlog=part_or_none(request, wiring.BACKLOG),
        threads=part_or_none(request, wiring.THREADS),
        reads=part_or_none(request, wiring.READS),
        pool=part_or_none(request, wiring.POOL),
        lanes=part_or_none(request, wiring.LANES),
    )
    try:
        running = RECORDER.start(
            read, _finisher(data_dir), frozenset(route_templates(request.app.routes))
        )
    except AlreadyRecording:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A recording is already running. Stop it first."
        ) from None
    return RecordingStarted(
        id=running.id,
        started_at=running.started_at.isoformat(),
        most_seconds=RECORDER.most_seconds,
        routes=route_templates(request.app.routes),
    )


@router.post("/diagnosis/{recording_id}/stop", response_model=Recording)
async def stop(
    request: Request, recording_id: RecordingId, body: RecordingStop, _admin: Admin
) -> dict[str, Any]:
    browser = None
    if body.browser is not None:
        browser = by_template(body.browser, set(route_templates(request.app.routes)))
        if on_sifts_own_device(request):
            browser["device"] = sifts_own_device(part_of(request, HARDWARE)).model_dump()
    data_dir = Path(part_of(request, SETTINGS).data_dir)
    try:
        shown: dict[str, Any] = await RECORDER.stop(recording_id, browser, _finisher(data_dir))
    except NotRecording:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That recording isn't running.") from None
    return shown


@router.get("/diagnosis/{recording_id}", response_model=Recording)
async def one(request: Request, recording_id: RecordingId, _admin: Admin) -> dict[str, Any]:
    data_dir = Path(part_of(request, SETTINGS).data_dir)
    document = await asyncio.to_thread(kept.load, data_dir, recording_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NOT_FOUND)
    return await in_turn(kept.detail, document)


@router.get(
    "/diagnosis/{recording_id}/export",
    response_class=Response,
    responses={200: {"content": {"application/json": {}}}},
)
async def export(request: Request, recording_id: RecordingId, _admin: Admin) -> Response:
    """Save as a file: the redacted copy, names hidden whatever the log's own setting says."""
    data_dir = Path(part_of(request, SETTINGS).data_dir)
    document = await asyncio.to_thread(kept.load, data_dir, recording_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NOT_FOUND)
    body = await in_turn(kept.exported, document)
    return Response(
        body,
        media_type="application/json",
        headers={"content-disposition": 'attachment; filename="sift-recording.json"'},
    )
