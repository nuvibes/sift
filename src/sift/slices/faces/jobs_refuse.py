# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs import JobContext, register_handler
from sift.kernel.log import get_logger
from sift.slices.faces.jobs import FACE_FILED_ANSWER
from sift.slices.faces.service import FaceService

log = get_logger(__name__)

FACE_REFUSE = "face_refuse"

IN_REQUEST_AT_MOST = 200


async def refuse(context: JobContext, *, service: FaceService) -> None:
    if not await service.enabled():
        log.info("faces.job.skipped", job=FACE_REFUSE, reason="switched off")
        return
    viewer = await service.viewer_for(context.pressed_by or "")
    person_id = str(context.payload.get("person_id") or "")
    named = context.payload.get("track_ids")
    if viewer is None or not person_id or not isinstance(named, list):
        log.info("faces.job.skipped", job=FACE_REFUSE, reason="nobody to act for")
        return
    refusing = await service.standing_to_refuse(
        viewer,
        person_id,
        named=context.payload.get("named") is True,
        only=[str(one) for one in named],
    )
    done = await service.refuse_standing(viewer, person_id, refusing, progress=context.set_progress)
    await context.set_progress(1.0)
    faces = "face" if done.changed == 1 else "faces"
    await context.set_note(f"Marked {done.changed:,} {faces} as not this Person.")


async def answer_filed(context: JobContext, *, service: FaceService) -> None:
    if not await service.enabled():
        log.info("faces.job.skipped", job=FACE_FILED_ANSWER, reason="switched off")
        return
    viewer = await service.viewer_for(context.pressed_by or "")
    person_id = str(context.payload.get("person_id") or "")
    named = context.payload.get("asset_ids")
    if viewer is None or not person_id or not isinstance(named, list):
        log.info("faces.job.skipped", job=FACE_FILED_ANSWER, reason="nobody to act for")
        return
    files = [str(one) for one in named]
    if context.payload.get("keep") is True:
        done = await service.keep_showing_others(viewer, person_id, files)
        did = "Kept the Person on"
    else:
        done = await service.take_off_showing_others(viewer, person_id, files)
        did = "Removed the Person from"
    await context.set_progress(1.0)
    await context.set_note(f"{did} {done.changed:,} {'file' if done.changed == 1 else 'files'}.")


def register_refusing(service: FaceService) -> None:
    register_handler(
        FACE_REFUSE,
        lambda context: refuse(context, service=service),
        name="Marking faces as not a person",
    )
    register_handler(
        FACE_FILED_ANSWER,
        lambda context: answer_filed(context, service=service),
        name="Answering files showing other People",
    )
