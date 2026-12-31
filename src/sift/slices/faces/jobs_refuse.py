# SPDX-License-Identifier: AGPL-3.0-or-later
"""A No over a long run of one person's faces, as a task: the press is answered with the count
immediately and the refusal runs here, a page a write, where the Task Queue shows it."""

from __future__ import annotations

from sift.kernel.jobs import JobContext, register_handler
from sift.kernel.log import get_logger
from sift.slices.faces.jobs import FACE_FILED_ANSWER
from sift.slices.faces.service import FaceService

log = get_logger(__name__)

FACE_REFUSE = "face_refuse"

#: The most faces an answer over a person covers inside the request; a longer No is this task and
#: a longer Yes is `jobs_agree.FACE_AGREE`.
IN_REQUEST_AT_MOST = 200


async def refuse(context: JobContext, *, service: FaceService) -> None:
    """Refuse the faces the press named (`track_ids`) as its person, as the user who pressed. A
    face answered since the press is left as it was answered (the run reads them again)."""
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
    """Yes or No over the files the press named (`asset_ids`), as the user who pressed. The
    service narrows them again, so a file answered since the press is left as it was answered."""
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
    """The tasks a long No about a person runs as; beside `register_agreeing`."""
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
