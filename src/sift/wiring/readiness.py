# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether a pass can run on this machine just now, and why not, in each feature's own words."""

from __future__ import annotations

from dataclasses import replace

from sift.kernel.jobs import Readiness
from sift.kernel.jobs.families import ModelsOf
from sift.kernel.ml.child import STILL_CHECKING
from sift.slices import faces, semantic, watermarks
from sift.slices.faces.service_base import FACES_SWITCHED_OFF

SMART_SEARCH_OFF = "Smart Search is turned off. Turn it on in Settings > Smart Search."
#: The row says the way to the download beside it.
SMART_SEARCH_MODELS = (
    "The Smart Search models haven't been downloaded yet. "
    "This will run as soon as they are downloaded."
)


async def meaning_cannot_run(meaning: semantic.SemanticService) -> str | None:
    """Why Smart Search cannot describe a file just now, for a "Run task" press."""
    readiness = await meaning.readiness()
    if readiness.ready:
        return None
    # Readiness leaves the problem empty only when the feature is off.
    return readiness.problem or SMART_SEARCH_OFF


async def marks_cannot_run(marks: watermarks.WatermarkService) -> str | None:
    """Why a watermark cannot be read on this machine just now, for a "Run task" press."""
    ready, problem = await marks.ready()
    if ready:
        return None
    return problem or "Reading watermarks is turned off. Turn it on in Settings > Watermarks."


async def recognition_can_run(service: faces.FaceService) -> Readiness:
    """Whether a face scan can do anything on this machine, and the first thing in the way."""
    if not await service.enabled():
        return Readiness(ready=False, problem=FACES_SWITCHED_OFF)
    # Before the problem, so an answer landing between the two is never lost by both.
    checking = await service.device_checking()
    problem = await service.device_problem()
    if problem is not None:
        return Readiness(ready=False, problem=problem)
    if not await service.ready():
        return Readiness(ready=False, problem=faces.MODELS_NOT_INSTALLED, lacks=ModelsOf.FACES)
    if checking:
        # Held rather than handed out: on a runtime that cannot start, each file would fail.
        return Readiness(ready=False, problem=STILL_CHECKING)
    return Readiness(ready=True)


async def identify_can_run(
    service: faces.FaceService, marks: watermarks.WatermarkService
) -> Readiness:
    """If the pass can do its own work: faces, or in part where only watermarks can be read."""
    answer = await recognition_can_run(service)
    if answer.ready:
        return answer
    return replace(answer, part=await marks_cannot_run(marks) is None)


async def meaning_can_run(service: semantic.SemanticService) -> Readiness:
    """Whether a file can be described here, in Smart Search's own words, never silent."""
    state = await service.readiness()
    if state.checking:
        return Readiness(ready=False, problem=STILL_CHECKING)
    if state.ready:
        return Readiness(ready=True)
    if state.why is semantic.SmartSearchWhy.NO_MODELS:
        return Readiness(ready=False, problem=SMART_SEARCH_MODELS, lacks=ModelsOf.SEMANTIC)
    return Readiness(ready=False, problem=state.problem or SMART_SEARCH_OFF)
