# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tags, stars, hearts and pins over everything a wall matches: what the task does with each page.

A rating, a heart and a pin are one person's own, and the task's row is on a page every admin
reads, so its words never say which opinion it was."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from sift.kernel.access.job_lines import Kept
from sift.kernel.access.made_person import press_putting_on
from sift.kernel.content import UserStateStore
from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.ledger import Actor
from sift.kernel.seams import ReindexSeam
from sift.kernel.selections import Action, Actions, Press, Words
from sift.kernel.vocabulary import TAGS_ON_FILES_QUEUE
from sift.slices.tags_ratings.service import TagService

TAGS: Final = "tags"
RATING: Final = "rating"
FAVORITE: Final = "favorite"
PIN: Final = "pin"

GONE: Final = "Sift couldn't find that Tag. It may have been deleted."


def _tag_words(asked: Mapping[str, Any], put: str, took: str, stop: str) -> Words:
    tags = asked["tag_ids"]
    named = Kept("tag", tags[0], "a Tag") if len(tags) == 1 else f"{len(tags):,} Tags"
    verb, onto = (put, "to") if asked["add"] else (took, "from")
    return Words(f" {onto} {{n}} file{stop}", f" {onto} {{n}} files{stop}", (f"{verb} ", named))


def _own(title: tuple[str, str], done: tuple[str, str]) -> dict[str, Any]:
    """The words of something that is only the asker's."""
    return {"title": lambda _asked: Words(*title), "done": lambda _asked: Words(*done)}


async def _tag(service: TagService, press: Press) -> Sequence[str]:
    """One page of a whole selection's tags put on or taken off."""
    # A tag deleted since the press is left out, and the task ends where every one was.
    tags = [
        one for one in press.asked["tag_ids"] if await service.get(press.viewer, one) is not None
    ]
    if not tags:
        raise JobFailedPermanently(GONE)
    landed: list[str] = []
    put_on = (
        await press_putting_on(
            service.database,
            TAGS_ON_FILES_QUEUE,
            press.viewer.id,
            begun=press.carried.get("put_on", ()),
        )
        if press.asked["add"]
        else None
    )
    await service.assign(
        press.files,
        tags,
        add=press.asked["add"],
        actor=Actor.user(press.viewer.id),
        landed=landed,
        acts=press.carried.setdefault("acts", {}),
        press=put_on,
    )
    if put_on is not None:
        press.carried["put_on"] = list(put_on.receipts.values())
    return list(dict.fromkeys(landed))


def register_actions(
    actions: Actions, *, service: TagService, user_state: UserStateStore, reindexer: ReindexSeam
) -> None:
    """Declare what may be done to a whole selection here. Called once, at start."""

    async def tag(press: Press) -> Sequence[str]:
        return await _tag(service, press)

    async def rate(press: Press) -> Sequence[str]:
        rating = press.asked["rating"]
        return await user_state.set_rating_many(press.files, press.viewer.id, rating)

    async def favorite(press: Press) -> Sequence[str]:
        wanted = press.asked["favorite"]
        return await user_state.set_favorite_many(press.files, press.viewer.id, wanted)

    async def pin(press: Press) -> Sequence[str]:
        pinned = press.asked["pinned"]
        return await user_state.set_pinned_many(press.files, press.viewer.id, pinned)

    actions.register(
        Action(
            name=TAGS,
            admins_only=True,
            title=lambda asked: _tag_words(asked, "Add", "Remove", ""),
            done=lambda asked: _tag_words(asked, "Added", "Removed", "."),
            carry_out=tag,
            settle=reindexer.touched_many,
        )
    )
    for name, carry_out, words in (
        (
            RATING,
            rate,
            _own(
                ("Save the rating of {n} file", "Save the ratings of {n} files"),
                ("Saved the rating of {n} file.", "Saved the ratings of {n} files."),
            ),
        ),
        (
            FAVORITE,
            favorite,
            _own(
                ("Update Favorites for {n} file", "Update Favorites for {n} files"),
                ("Updated Favorites for {n} file.", "Updated Favorites for {n} files."),
            ),
        ),
        (
            PIN,
            pin,
            _own(
                ("Update the pin on {n} file", "Update the pins on {n} files"),
                ("Updated the pin on {n} file.", "Updated the pins on {n} files."),
            ),
        ),
    ):
        actions.register(Action(name=name, admins_only=False, carry_out=carry_out, **words))
