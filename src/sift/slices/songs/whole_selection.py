# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything a wall matches, put on a song or taken off it: what the task does with each page."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from sift.kernel.access import Repository
from sift.kernel.access.job_lines import Kept
from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.ledger import Actor
from sift.kernel.seams import ReindexSeam
from sift.kernel.selections import Action, Actions, Press, words_of_one_thing
from sift.slices.songs.service import SongService

SONG_FILES: Final = "song_files"

GONE: Final = "That song couldn't be found. It may have been deleted."


def register_actions(
    actions: Actions, *, service: SongService, access: Repository, reindexer: ReindexSeam
) -> None:
    """Declare what may be done to a whole selection here. Called once, at start."""

    async def files(press: Press) -> Sequence[str]:
        song_id = press.asked["song_id"]
        if await access.visible_song(press.viewer, song_id) is None:
            raise JobFailedPermanently(GONE)
        do = service.add if press.asked["add"] else service.remove
        acts = press.carried.setdefault("acts", {})
        changed = await do(song_id, press.files, actor=Actor.user(press.viewer.id), acts=acts)
        if changed:
            await reindexer.touched_many(changed)
        return changed

    def thing(song_id: str) -> Kept:
        return Kept("song", song_id, "a song")

    actions.register(
        Action(
            name=SONG_FILES,
            admins_only=True,
            title=lambda asked: words_of_one_thing(thing(asked["song_id"]), asked, done=False),
            done=lambda asked: words_of_one_thing(thing(asked["song_id"]), asked, done=True),
            carry_out=files,
        )
    )
