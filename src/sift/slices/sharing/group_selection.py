# SPDX-License-Identifier: AGPL-3.0-or-later
"""A selection of things shared with one group of guests, kept from it, or taken back, as one
press."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence
from contextlib import nullcontext

from sift.kernel.access import (
    Effect,
    Named,
    ObjectType,
    Viewer,
    groups,
    visibility_deferred,
    visibility_withdrawing,
)
from sift.kernel.audience import NOBODY
from sift.kernel.cache_stamp import bump_cache_stamp
from sift.kernel.changes import About, announce, announce_taken
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PRESS_HOLD_TARGET_MS
from sift.kernel.ledger import Object
from sift.kernel.log import security_event
from sift.kernel.messages import HELD_TOGETHER, Kind, Thing, post_message, post_shared
from sift.slices.sharing.groups import GROUP, GroupDetail, NoSuchGroup
from sift.slices.sharing.selection import Press, Shared, recorded


class GroupSelectionSharing:
    """The half of the sharing service for a selection and a group. `named` names a thing for
    History, `about` for a message, `give_the_rest` gives a group's guests what a write left owed
    them, and `fold_soon` files what a large press left."""

    def __init__(
        self,
        database: Database,
        *,
        named: Callable[[ObjectType, str | None], Awaitable[Named]],
        about: Callable[[ObjectType, str | None], Thing],
        give_the_rest: Callable[[str], Awaitable[None]],
        fold_soon: Callable[[], Awaitable[None]],
    ) -> None:
        self._db = database
        self._named = named
        self._about = about
        self._give_the_rest = give_the_rest
        self._fold_soon = fold_soon

    async def press(
        self,
        viewer: Viewer,
        things: Sequence[Shared],
        found: GroupDetail,
        effect: Effect,
        *,
        back: bool,
    ) -> None:
        """Do to each thing, already checked, what a press on it alone does. One write, unless it
        holds the writer past its target: the rest then follow in the next."""
        press = Press(viewer.id, Object(GROUP, found.group.id, found.group.name), effect, back)
        left = [(one, await self._named(*one)) for one in things]
        users = [one.user_id for one in found.members]
        with visibility_withdrawing.taking_from(*users) if press.takes else nullcontext():
            while left:
                done = await self._page(press, left)
                for (object_type, object_id), _name in left[:done]:
                    security_event(
                        "sharing.group_revoked" if back else "sharing.group_granted",
                        group_id=found.group.id,
                        object_type=object_type.value,
                        object_id=object_id,
                        effect=effect.value,
                    )
                left = left[done:]
            await visibility_withdrawing.finish_taking(self._db)
        if not back:
            await self._give_the_rest(found.group.id)
        await self._fold_soon()

    async def _page(self, press: Press, left: Sequence[tuple[Shared, Named]]) -> int:
        """One write: how many of `left` it did, one at the least."""
        done = 0
        async with self._db.write() as connection:
            began = time.monotonic()
            await connection.execute(visibility_deferred.MAY_DEFER)
            members: list[str] = []
            for one, _named in left:
                members = await self._do(connection, press, one)
                done += 1
                if (time.monotonic() - began) * 1000 >= PRESS_HOLD_TARGET_MS:
                    break
            await recorded(connection, press, left[:done])
            await connection.execute(visibility_deferred.NO_DEFER)
            told = later = NOBODY
            for user_id in members:
                if press.effect is Effect.SHARE and not press.back:
                    await self._messaged(connection, press, user_id, left[:done])
                moved = await bump_cache_stamp(connection, user_id)
                if press.takes and await visibility_withdrawing.takes_later(connection, user_id):
                    later |= moved
                else:
                    told |= moved
            if later:
                announce(later, About.LIBRARY)
            if told and press.takes:
                announce_taken(told)
            elif told:
                announce(told, About.LIBRARY)
        return done

    async def _do(self, connection: Connection, press: Press, one: Shared) -> list[str]:
        """One thing's grant to the group: who is in it."""
        (object_type, object_id), group = one, str(press.whom.id)
        kind = object_type.value
        members = await groups.take_back(connection, group, kind, object_id, press.dropped.value)
        if press.back:
            return members
        now = int(time.time())
        reached = await groups.give(connection, group, kind, object_id, press.effect.value, now)
        if reached is None:
            raise NoSuchGroup(group)
        return reached

    async def _messaged(
        self,
        connection: Connection,
        press: Press,
        user_id: str,
        done: Sequence[tuple[Shared, Named]],
    ) -> None:
        """One write's things in one guest's messages, one message a kind of thing."""
        about: dict[str, list[str]] = {}
        for one, _named in done:
            thing = self._about(*one)
            about.setdefault(thing.kind, []).append(thing.id)
        told = press.carried.setdefault("told", {})
        for kind, ids in about.items():
            if kind in HELD_TOGETHER:
                into = told.get((user_id, kind))
                told[user_id, kind] = await post_shared(connection, user_id, kind, ids, into=into)
            else:
                for each in ids:
                    await post_message(connection, user_id, Kind.SHARED, Thing(kind, each))
