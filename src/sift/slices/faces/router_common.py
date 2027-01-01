# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi import (
    HTTPException,
    Request,
    status,
)

from sift.kernel.log import get_logger
from sift.kernel.wiring import part_of
from sift.slices.faces.models_http import (
    GroupCard,
    RunScope,
    RunWrite,
    SightingView,
)
from sift.slices.faces.service import (
    FACES_SWITCHED_OFF,
    SERVICE,
    FaceService,
    GroupView,
    Sighting,
)

log = get_logger("sift.slices.faces.router")


_NOT_FOUND = "That face or group isn't here anymore."


def _service(request: Request) -> FaceService:
    return part_of(request, SERVICE)


def _missing() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, _NOT_FOUND)


def _off() -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT,
        FACES_SWITCHED_OFF,
    )


def _only(body: RunWrite | None) -> list[str] | None:
    if body is None or body.scope is RunScope.ALL:
        return None
    return body.track_ids


def _scope(body: RunWrite | None) -> str:
    return (body.scope if body is not None else RunScope.ALL).value


def _card(sighting: Sighting, art: str | None) -> SightingView:
    return SightingView(
        art=art,
        track_id=sighting.track_id,
        asset_id=sighting.asset_id,
        started_ms=sighting.started_ms,
        ended_ms=sighting.ended_ms,
        picture_ms=sighting.picture_ms,
        person_id=sighting.person_id,
        person_name=sighting.person_name,
        confidence=sighting.confidence,
        attribution=sighting.attribution,
        named_by=sighting.named_by,
        teachable=sighting.teachable,
        is_reference=sighting.is_reference,
        locked=sighting.locked,
        pile_id=sighting.pile_id,
        pile_status=sighting.pile_status,
        turned=sighting.turned,
    )


def _group(view: GroupView, art: str | None) -> GroupCard:
    return GroupCard(
        id=view.id,
        status=view.status,
        size=view.size,
        faces=[_card(face, art) for face in view.faces],
    )
