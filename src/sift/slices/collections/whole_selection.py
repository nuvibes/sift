# SPDX-License-Identifier: AGPL-3.0-or-later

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

GONE: Final = "Sift couldn't find that Collection. It may have been deleted."

_A_COLLECTION = "a Collection"


def may_edit(viewer: Viewer, collection: CollectionView) -> bool:
    if viewer.is_admin:
        return collection.guest_owner is None
    return collection.owner_id == viewer.id


def register_actions(
    actions: Actions, *, service: CollectionService, access: Repository, reindexer: ReindexSeam
) -> None:

    async def items(press: Press) -> Sequence[str]:
        collection_id = press.asked["collection_id"]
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
            settle=reindexer.touched_many,
        )
    )
