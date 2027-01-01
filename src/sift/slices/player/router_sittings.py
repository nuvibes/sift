# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Annotated, cast, get_args

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import Field

from sift.kernel import wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.client import Client, client_of
from sift.kernel.content import Asset, UserStateStore
from sift.kernel.content.user_state import HEAT_BUCKETS, resume_minimum_ms, resume_point
from sift.kernel.db import Database
from sift.kernel.log import get_logger
from sift.kernel.use_history import keeps_history
from sift.kernel.wire import Wire
from sift.kernel.wiring import SETTINGS_HUB, part_of
from sift.slices.auth import csrf_protect, current_viewer
from sift.slices.player import policy
from sift.slices.player.about import about_of
from sift.slices.player.plays import (
    MOST_SEEKS,
    MOST_SPEEDS,
    Inside,
    Kind,
    OpenedFrom,
    Place,
    Screen,
    record_play,
    sitting_is_here,
)
from sift.slices.player.router_common import _open

router = APIRouter()

log = get_logger(__name__)


_MAX_SITTING_MS = 24 * 60 * 60 * 1000

_AN_ID = r"^[A-Za-z0-9_-]{1,64}$"

_MOST_SEARCHED = 1000

MOST_THEATER_CELLS = 4

LONGEST_START_MS = 120_000

_SLOWEST = 0.0625
_FASTEST = 16.0


class SeekReport(Wire):
    """One move of the playhead by hand: where it was and where it went, in milliseconds."""

    from_ms: int = Field(ge=0, le=_MAX_SITTING_MS)
    to_ms: int = Field(ge=0, le=_MAX_SITTING_MS)


class ViewReport(Wire):
    """What one sitting with one file consisted of: facts only; the server draws conclusions."""

    watch_ms: int = Field(default=0, ge=0, le=_MAX_SITTING_MS)
    already_reported_ms: int | None = Field(default=None, ge=0, le=_MAX_SITTING_MS)
    position_ms: int | None = Field(default=None, ge=0, le=_MAX_SITTING_MS)
    ended: bool = False
    sitting: str | None = Field(default=None, max_length=64)
    seeks: int = Field(default=0, ge=0, le=_MAX_SITTING_MS)
    heat: dict[str, int] = Field(default_factory=dict, max_length=HEAT_BUCKETS)
    screen: Screen | None = None
    opened_from: OpenedFrom | None = None
    loop: str | None = Field(default=None, max_length=64)
    kept_filter: str | None = Field(default=None, max_length=64)
    theater_session: str | None = Field(default=None, max_length=64)
    opened_from_id: str | None = Field(default=None, max_length=64, pattern=_AN_ID)
    searched: str | None = Field(default=None, max_length=_MOST_SEARCHED)
    start_ms: int | None = Field(default=None, ge=0, le=_MAX_SITTING_MS)
    seek_log: list[SeekReport] | None = Field(default=None, max_length=MOST_SEEKS)
    speeds: dict[str, int] | None = Field(default=None, max_length=MOST_SPEEDS)
    fullscreen_ms: int | None = Field(default=None, ge=0, le=_MAX_SITTING_MS)
    completions: int | None = Field(default=None, ge=0, le=_MAX_SITTING_MS)
    magnified: bool | None = None
    started_ms: int | None = None
    cell: int | None = None


_KINDS: frozenset[str] = frozenset(get_args(Kind))


def _place_of(
    report: ViewReport, asset: Asset, client: Client, opened_from_id: str | None
) -> Place:
    kind = cast(Kind, asset.media_type) if asset.media_type in _KINDS else None
    return Place(
        screen=report.screen,
        opened_from=report.opened_from,
        kind=kind,
        loop_id=report.loop,
        kept_filter_id=report.kept_filter,
        theater_session=report.theater_session,
        opened_from_id=opened_from_id,
        device_id=client.device,
        client_kind=client.kind,
    )


_LATEST_SEARCH = (
    "SELECT id FROM search_events WHERE user_id = ? AND kind = 'query' AND subject = ?"
    " ORDER BY id DESC LIMIT 1"
)


async def _opened_from_id(database: Database, viewer: Viewer, report: ViewReport) -> str | None:
    if report.opened_from != "search":
        return report.opened_from_id
    words = " ".join((report.searched or "").split())
    if not words:
        return None
    row = await database.fetch_one(_LATEST_SEARCH, (viewer.id, words))
    return None if row is None else str(row["id"])


def _inside_of(report: ViewReport) -> Inside:
    speeds: dict[float, int] | None = None
    if report.speeds is not None:
        speeds = {}
        for key, spent in report.speeds.items():
            try:
                rate = float(key)
            except ValueError:
                continue
            if _SLOWEST <= rate <= _FASTEST and spent > 0:
                speeds[rate] = speeds.get(rate, 0) + min(int(spent), _MAX_SITTING_MS)
    return Inside(
        start_ms=report.start_ms,
        seek_log=None
        if report.seek_log is None
        else tuple((seek.from_ms, seek.to_ms) for seek in report.seek_log),
        speeds=speeds,
        fullscreen_ms=report.fullscreen_ms,
        completions=report.completions,
        magnified=report.magnified,
    )


@router.post(
    "/assets/{asset_id}/view",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def record_view(
    asset_id: str,
    report: ViewReport,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
    user_state: Annotated[UserStateStore, Depends(wiring.user_state)],
    database: Annotated[Database, Depends(wiring.database)],
) -> Response:
    """Record one sitting: the time, the place, whether it was a view, and which parts were played.

    The client reports facts; this draws every conclusion. Time, position and replays are kept
    whatever the view; a view counts on the piece that crosses `policy.counts_as_a_view`.
    """
    asset = await _open(access, viewer, asset_id)
    _log_cell_started(asset.id, report)
    resume_ms = await _resume_where(request, viewer.id, asset, report.position_ms)
    before = report.already_reported_ms
    earned_already = before is not None and policy.counts_as_a_view(
        asset.media_type, asset.duration_ms, before
    )
    earned_now = policy.counts_as_a_view(
        asset.media_type, asset.duration_ms, (before or 0) + report.watch_ms
    )
    if earned_now and not earned_already:
        await user_state.record_view(
            asset.id,
            viewer.id,
            watch_ms=report.watch_ms,
            resume_ms=resume_ms,
            completed=report.ended
            or policy.watched_to_the_end(asset.duration_ms, report.position_ms),
        )
    else:
        await user_state.record_watch_time(
            asset.id,
            viewer.id,
            watch_ms=report.watch_ms,
            resume_ms=resume_ms,
            completed=report.ended
            or policy.watched_to_the_end(asset.duration_ms, report.position_ms),
        )

    heat = _heat_from(report.heat)
    if heat:
        await user_state.add_replay_heat(asset.id, viewer.id, heat)

    if not await keeps_history(part_of(request, SETTINGS_HUB), viewer.id):
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    first = report.sitting is None or not await sitting_is_here(
        database, viewer.id, asset.id, report.sitting
    )
    await record_play(
        database,
        user_id=viewer.id,
        asset_id=asset.id,
        sitting=report.sitting,
        watch_ms=report.watch_ms,
        already_reported_ms=report.already_reported_ms,
        position_ms=report.position_ms,
        seeks=report.seeks,
        heat=heat,
        place=_place_of(
            report,
            asset,
            client_of(request),
            await _opened_from_id(database, viewer, report) if first else None,
        ),
        length_ms=asset.duration_ms,
        inside=_inside_of(report),
        about=await about_of(database, access, viewer, asset.id) if first else None,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _log_cell_started(asset_id: str, report: ViewReport) -> None:
    started, cell = report.started_ms, report.cell
    if report.screen != "theater" or started is None or cell is None:
        return
    if 0 <= started <= LONGEST_START_MS and 1 <= cell <= MOST_THEATER_CELLS:
        log.info("theater.cell_started", asset_id=asset_id, cell=cell, started_ms=started)


def _heat_from(reported: dict[str, int]) -> dict[int, int]:
    heat: dict[int, int] = {}
    for key, milliseconds in reported.items():
        try:
            bucket = int(key)
        except (TypeError, ValueError):
            continue
        if 0 <= bucket < HEAT_BUCKETS and milliseconds > 0:
            heat[bucket] = min(int(milliseconds), _MAX_SITTING_MS)
    return heat


class ReplayCurve(Wire):
    """How much of each slice of a file this user has watched, as a normalised curve."""

    heat: list[float]
    buckets: int
    worth_drawing: bool


_HEAT_WORTH_DRAWING = 1.25


@router.get("/assets/{asset_id}/replays")
async def replay_curve(
    asset_id: str,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
    user_state: Annotated[UserStateStore, Depends(wiring.user_state)],
) -> ReplayCurve:
    """The parts of this file this user keeps coming back to, per user."""
    asset = await _open(access, viewer, asset_id)
    raw = await user_state.replay_heat(asset.id, viewer.id)
    return _curve_from(raw)


def _curve_from(raw: list[int]) -> ReplayCurve:
    peak = max(raw, default=0)
    if peak <= 0:
        return ReplayCurve(heat=[0.0] * len(raw), buckets=len(raw), worth_drawing=False)

    played = [one for one in raw if one > 0]
    average = sum(played) / len(played)
    return ReplayCurve(
        heat=[one / peak for one in raw],
        buckets=len(raw),
        worth_drawing=peak >= average * _HEAT_WORTH_DRAWING,
    )


async def _resume_where(
    request: Request, user_id: str, asset: Asset, position_ms: int | None
) -> int | None:
    hub = part_of(request, SETTINGS_HUB)
    minimum_ms = await resume_minimum_ms(hub.get_user, user_id)
    return resume_point(asset.duration_ms, position_ms, minimum_ms=minimum_ms)
