# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every file a wall matches, shared with one guest, restricted, or taken back: what the task does
with each page."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from sift.kernel.access import Effect
from sift.kernel.access.job_lines import Kept
from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.selections import Action, Actions, Press, Words
from sift.slices.sharing.service import NoSuchSubject, SharingService, SubjectNotAGuest

SHARE: Final = "share"

GONE: Final = "That guest couldn't be found. The guest may have been deleted."

#: Each press, by its effect and whether it takes one back: as its title says it, and once done.
_SAID: Final[Mapping[tuple[str, bool], tuple[str, str]]] = {
    ("share", False): ("Share with ", "Shared with "),
    ("share", True): ("Stop sharing with ", "Stopped sharing with "),
    ("restrict", False): ("Restrict from ", "Restricted from "),
    ("restrict", True): ("Stop restricting from ", "Stopped restricting from "),
}


def _words(asked: Mapping[str, Any], *, done: bool) -> Words:
    stop = "." if done else ""
    before = (
        _SAID[asked["effect"], asked["back"]][done],
        Kept("login", asked["subject_user_id"], "a guest"),
    )
    return Words(f": {{n}} file{stop}", f": {{n}} files{stop}", before)


def register_actions(actions: Actions, *, service: SharingService) -> None:
    """Declare what may be done to a whole selection here. Called once, at start."""

    async def grant(press: Press) -> Sequence[str]:
        try:
            return await service.on_files(
                press.viewer,
                press.files,
                press.asked["subject_user_id"],
                Effect(press.asked["effect"]),
                back=press.asked["back"],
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
