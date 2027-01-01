# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from sift.kernel import wiring
from sift.kernel.access import Viewer
from sift.kernel.wiring import Part, hold, part_of, part_or_none
from sift.slices.auth import current_viewer
from sift.slices.insights.path import PathService
from sift.slices.insights.path_models import Path

router = APIRouter(tags=["insights"])

SERVICE: Part[PathService] = Part("insights_path")


def _service(request: Request) -> PathService:
    found = part_or_none(request, SERVICE)
    if found is not None:
        return found
    built = PathService(
        part_of(request, wiring.DATABASE),
        part_of(request, wiring.WORKBENCH),
        library=part_of(request, wiring.LIBRARY),
    )
    hold(request, SERVICE, built)
    return built


@router.get("/insights/path")
async def read_path(
    service: Annotated[PathService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> Path:
    """Get to know Sift, judged now: every learning path with its goals."""
    return await service.summary(viewer)
