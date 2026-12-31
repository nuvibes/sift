# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything a wall matches, added to a Photo Set or taken out of it: what the task does with each
page. They go in at the end, newest first."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from sift.kernel.access import Repository
from sift.kernel.access.job_lines import Kept
from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.ledger import Actor
from sift.kernel.selections import Action, Actions, Press, words_of_one_thing
from sift.slices.photo_sets.service import PhotoSetService

PHOTO_SET_ITEMS: Final = "photo_set_items"

GONE: Final = "Sift couldn't find that Photo Set. It may have been deleted."


def register_actions(actions: Actions, *, service: PhotoSetService, access: Repository) -> None:
    """Declare what may be done to a whole selection here. Called once, at start."""

    async def items(press: Press) -> Sequence[str]:
        photo_set_id = press.asked["photo_set_id"]
        if await access.visible_photo_set(press.viewer, photo_set_id) is None:
            raise JobFailedPermanently(GONE)
        actor = Actor.user(press.viewer.id)
        acts = press.carried.setdefault("acts", {})
        changed: list[str] = []
        if press.asked["add"]:
            await service.add(photo_set_id, press.files, actor=actor, landed=changed, acts=acts)
        else:
            await service.remove(photo_set_id, press.files, actor=actor, gone=changed, acts=acts)
        return changed

    def thing(photo_set_id: str) -> Kept:
        return Kept("photo_set", photo_set_id, "a Photo Set")

    def taken_back(carried: Mapping[str, Any]) -> tuple[str, str] | None:
        # One act however many pages, as the press is of one Photo Set.
        return next(("photo_set_change", act) for act in carried["acts"].values())

    actions.register(
        Action(
            name=PHOTO_SET_ITEMS,
            admins_only=True,
            title=lambda asked: words_of_one_thing(thing(asked["photo_set_id"]), asked, done=False),
            done=lambda asked: words_of_one_thing(thing(asked["photo_set_id"]), asked, done=True),
            carry_out=items,
            undo=taken_back,
        )
    )
