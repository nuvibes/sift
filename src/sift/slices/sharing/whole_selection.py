# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every file a wall matches, shared with one guest, restricted, or taken back: what the task does
with each page."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from sift.kernel.access import Effect
from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.selections import Action, Actions, Press, Words
from sift.slices.sharing import taking_task
from sift.slices.sharing.service import NoSuchSubject, SharingService, SubjectNotAGuest
from sift.slices.sharing.taking_task import SAID, a_guest

SHARE: Final = "share"

GONE: Final = "That guest couldn't be found. The guest may have been deleted."


def _words(asked: Mapping[str, Any], *, done: bool) -> Words:
    stop = "." if done else ""
    before = (
        SAID[asked["effect"], asked["back"]][done],
        a_guest(asked["subject_user_id"]),
    )
    return Words(f": {{n}} file{stop}", f": {{n}} files{stop}", before)


def register_actions(actions: Actions, *, service: SharingService) -> None:
    """Declare what may be done to a whole selection here, and claim the task a large press is
    finished by. Called once, at start."""
    taking_task.register(service)

    async def grant(press: Press) -> Sequence[str]:
        try:
            return await service.on_files(
                press.viewer,
                press.files,
                press.asked["subject_user_id"],
                Effect(press.asked["effect"]),
                back=press.asked["back"],
                carried=press.carried,
            )
        except NoSuchSubject as exc:
            raise JobFailedPermanently(GONE) from exc
        except SubjectNotAGuest as exc:
            raise JobFailedPermanently(str(exc)) from exc

    actions.register(
        Action(
            name=SHARE,
            admins_only=True,
            title=lambda asked: _words(asked, done=False),
            done=lambda asked: _words(asked, done=True),
            carry_out=grant,
        )
    )
