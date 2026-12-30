# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large share taken back, or a large thing restricted, finished by a task.

The press writes the grant and answers; from then on no file is shown by it, and the files a guest
still has of it go a page a write. The task reads what is left from the pages, never from its
payload, so one that starts after the last page, or after a stop, finds nothing left and says so.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from sift.kernel.access import Effect, Viewer
from sift.kernel.access.job_lines import Kept, Run, kept, plain
from sift.kernel.access.visibility_withdrawing import Left
from sift.kernel.jobs import JobContext, JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.slices.sharing.service import SharingService

#: The task, by the name the queue knows it by.
TAKE_BACK_SHARES: Final = "take_back_shares"

#: Each press, by its effect and whether it takes one back: as its title says it, and once done.
SAID: Final[Mapping[tuple[str, bool], tuple[str, str]]] = {
    ("share", False): ("Share with ", "Shared with "),
    ("share", True): ("Stop sharing with ", "Stopped sharing with "),
    ("restrict", False): ("Restrict from ", "Restricted from "),
    ("restrict", True): ("Stop restricting from ", "Stopped restricting from "),
}

A_GROUP: Final = "a group"


def a_guest(user_id: str) -> Kept:
    return Kept("login", user_id, "a guest")


@dataclass(frozen=True, slots=True)
class Pressed:
    """A press as its row says it: who it was about, and the one thing it named, if one."""

    effect: Effect
    back: bool
    whom: Run
    thing: Run | None = None

    def took_from(self, left: Left) -> frozenset[str]:
        """Whom the press left files to take from: none where it can only show more, and only the
        guest it named, as another press's pages may be going meanwhile."""
        if self.back != (self.effect is Effect.SHARE):
            return frozenset()
        return left.users & {self.whom.id} if isinstance(self.whom, Kept) else left.users

    def line(self, *, done: bool) -> list[Run]:
        about: list[Run] = [] if self.thing is None else [": ", self.thing]
        return [SAID[self.effect.value, self.back][done], self.whom, *about, *(["."] * done)]


async def hand_over(queue: JobQueue, by: Viewer, left: Left, pressed: Pressed) -> str | None:
    """The task that takes what the press left, or none where it left nothing."""
    users = pressed.took_from(left)
    if not users:
        return None
    title, note = pressed.line(done=False), pressed.line(done=True)
    return await queue.enqueue(
        TAKE_BACK_SHARES,
        {
            "users": sorted(users),
            "title": plain(title),
            "ended": {"note": plain(note), "keeps": kept(title=title, note=note)},
            **kept(title=title),
        },
        requested_by=by.id,
    )


def register(service: SharingService) -> None:
    """Claim the task. Called once, at start."""

    async def take(context: JobContext) -> None:
        await service.finish_taking(context.payload["users"])
        ended = context.payload["ended"]
        await context.keep(ended["keeps"])
        await context.set_note(ended["note"])

    register_handler(
        TAKE_BACK_SHARES, take, name="Taking back shared files", family=Family.OTHER, alone=True
    )
