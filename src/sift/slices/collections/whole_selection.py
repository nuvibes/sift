# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything a wall matches, added to a Collection or taken out of it: what the task does with
each page."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from sift.kernel.access import CollectionView, Repository, Viewer
from sift.kernel.access.job_lines import Kept
from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.ledger import Actor
from sift.kernel.seams import ReindexSeam
from sift.kernel.selections import Action, Actions, Press, words_of_one_thing
from sift.slices.collections.service import CollectionService

COLLECTION_ITEMS: Final = "collection_items"

GONE: Final = "That Collection couldn't be found. It may have been deleted."

#: What it goes by where a reader is not told its name.
_A_COLLECTION = "a Collection"


def may_edit(viewer: Viewer, collection: CollectionView) -> bool:
    """Whether this viewer may change it: an admin the library's own, a guest only their own. A
    guest's own reaches an admin with its guest's Username, and only to be opened or deleted."""
    if viewer.is_admin:
        return collection.guest_owner is None
    return collection.owner_id == viewer.id


def register_actions(
    actions: Actions, *, service: CollectionService, access: Repository, reindexer: ReindexSeam
) -> None:
    """Declare what may be done to a whole selection here. Called once, at start."""

    async def items(press: Press) -> Sequence[str]:
        collection_id = press.asked["collection_id"]
        # Asked at each page, as the route asks: it may have been deleted since.
        collection = await access.visible_collection(press.viewer, collection_id)
        if collection is None or not may_edit(press.viewer, collection):
            raise JobFailedPermanently(GONE)
        actor = Actor.user(press.viewer.id)
        acts = press.carried.setdefault("acts", {})
        changed: list[str] = []
        if press.asked["add"]:
            await service.add(collection_id, press.files, actor=actor, landed=changed, acts=acts)
        else:
            await service.remove(collection_id, press.files, actor=actor, gone=changed, acts=acts)
        await reindexer.touched_many(press.files)
        return changed

    def thing(collection_id: str) -> Kept:
        return Kept("collection", collection_id, _A_COLLECTION)

    actions.register(
        Action(
            name=COLLECTION_ITEMS,
            admins_only=False,
            title=lambda asked: words_of_one_thing(
                thing(asked["collection_id"]), asked, done=False
            ),
            done=lambda asked: words_of_one_thing(thing(asked["collection_id"]), asked, done=True),
            carry_out=items,
        )
    )
