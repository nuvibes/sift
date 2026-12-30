# SPDX-License-Identifier: AGPL-3.0-or-later
"""A selection of things shared with one guest, kept from them, or taken back, as one press."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Any, cast

from sift.kernel.access import (
    Effect,
    Named,
    ObjectType,
    Viewer,
    visibility_deferred,
    visibility_withdrawing,
)
from sift.kernel.access.granted import held_on_files
from sift.kernel.access.repository.store import make_grant, take_grant
from sift.kernel.audience import Audience
from sift.kernel.cache_stamp import bump_cache_stamp
from sift.kernel.changes import About, announce, announce_taken
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PRESS_HOLD_TARGET_MS
from sift.kernel.ledger import Actor, Object, record_event, record_press
from sift.kernel.log import security_event
from sift.kernel.messages import (
    HELD_TOGETHER,
    Kind,
    Thing,
    post_message,
    post_shared,
    take_back_many_on,
)
from sift.kernel.vocabulary import Subject, SubjectKind
from sift.slices.sharing.groups import given, taken_back

#: A thing a grant names: its kind, and its id (none for the whole library).
Shared = tuple[ObjectType, str | None]


@dataclass(frozen=True, slots=True)
class _Press:
    """One press: who made it, the guest it is about, and what it does to each thing."""

    by: str
    guest: Object
    effect: Effect
    back: bool
    #: What its writes, and the pages of a task's press, share: `at` its moment, `act` its one act
    #: on files in History and `told` the guest's message about each kind of thing.
    carried: dict[str, Any] = field(default_factory=dict)

    @property
    def at(self) -> int:
        at: int = self.carried.setdefault("at", int(time.time()))
        return at

    @property
    def verb(self) -> str:
        return taken_back(self.effect) if self.back else given(self.effect)

    @property
    def dropped(self) -> Effect:
        """The grant that goes: the one taken back, or the opposite of the one made."""
        if self.back:
            return self.effect
        return Effect.RESTRICT if self.effect is Effect.SHARE else Effect.SHARE

    @property
    def takes(self) -> bool:
        """Whether it can only show the guest less."""
        return self.back == (self.effect is Effect.SHARE)


class SelectionSharing:
    """The selection half of the sharing service. `named` names a thing for History, `about` for a
    message, and `fold_soon` files what a large press left owed: the sharing service's own."""

    def __init__(
        self,
        database: Database,
        *,
        named: Callable[[ObjectType, str | None], Awaitable[Named]],
        about: Callable[[ObjectType, str | None], Thing],
        fold_soon: Callable[[], Awaitable[None]],
    ) -> None:
        self._db = database
        self._named = named
        self._about = about
        self._fold_soon = fold_soon

    async def files(
        self,
        viewer: Viewer,
        files: Sequence[str],
        guest: Named,
        effect: Effect,
        *,
        back: bool,
        carried: dict[str, Any] | None = None,
    ) -> list[str]:
        """Do to these files, already checked, what `press` does, less those it would leave as they
        are; the files it changed."""
        held = await held_on_files(self._db, files, guest.id)
        # Made is this effect alone, and taken back is without it.
        changed = [
            one
            for one in files
            if (effect.value in held.get(one, ()) if back else held.get(one) != {effect.value})
        ]
        if changed:
            things = [(ObjectType.ITEM, one) for one in changed]
            await self.press(viewer, things, guest, effect, back=back, carried=carried)
        return changed

    async def press(
        self,
        viewer: Viewer,
        things: Sequence[Shared],
        guest: Named,
        effect: Effect,
        *,
        back: bool,
        carried: dict[str, Any] | None = None,
    ) -> None:
        """Do to each thing, already checked, what a press on it alone does. One write, unless it
        holds the writer past its target: the rest then follow in the next. The files of what it
        takes back in quantity are gone before this returns."""
        press = _Press(
            viewer.id,
            Object("login", guest.id, guest.name),
            effect,
            back,
            {} if carried is None else carried,
        )
        left = [(one, await self._named(*one)) for one in things]
        # A guest whose files go in pages is told once, by the last.
        with visibility_withdrawing.taking_from(guest.id) if press.takes else nullcontext():
            while left:
                done = await self._page(press, left)
                for (object_type, object_id), _name in left[:done]:
                    security_event(
                        "sharing.revoked" if back else "sharing.granted",
                        object_type=object_type.value,
                        object_id=object_id,
                        subject_user_id=guest.id,
                        effect=effect.value,
                    )
                left = left[done:]
            await visibility_withdrawing.finish_taking(self._db)
        await self._fold_soon()

    async def _page(self, press: _Press, left: Sequence[tuple[Shared, Named]]) -> int:
        """One write: how many of `left` it did, one at the least."""
        done = 0
        async with self._db.write() as connection:
            began = time.monotonic()
            await connection.execute(visibility_deferred.MAY_DEFER)
            if press.takes:
                await connection.execute(visibility_deferred.MAY_PAGE)
            for one, _named in left:
                await self._do(connection, press, one)
                done += 1
                if (time.monotonic() - began) * 1000 >= PRESS_HOLD_TARGET_MS:
                    break
            await self._recorded(connection, press, left[:done])
            await self._messaged(connection, press, [one for one, _named in left[:done]])
            await connection.execute(visibility_deferred.NO_DEFER)
            told = await bump_cache_stamp(connection, press.guest.id)
            guest = press.guest.id
            if press.takes and not await visibility_withdrawing.takes_later(connection, guest):
                announce_taken(told)
            else:
                announce(told, About.LIBRARY)
        return done

    async def _do(self, connection: Connection, press: _Press, one: Shared) -> None:
        """One thing's grant."""
        object_type, object_id = one
        guest = press.guest.id
        await take_grant(connection, object_type, object_id, guest, press.dropped)
        if not press.back:
            now = int(time.time())
            await make_grant(connection, object_type, object_id, guest, press.effect, now)

    async def _recorded(
        self, connection: Connection, press: _Press, done: Sequence[tuple[Shared, Named]]
    ) -> None:
        """One write's things in History: the files on the press's one act, each other thing on an
        act of the press's moment."""
        files = [named.id for (object_type, _id), named in done if object_type is ObjectType.ITEM]
        if files:
            press.carried["act"] = await record_press(
                connection,
                actor=Actor.user(press.by),
                verb=press.verb,
                files=files,
                object=press.guest,
                into=press.carried.get("act"),
                at=press.at,
            )
        for (object_type, _id), named in done:
            if object_type is not ObjectType.ITEM:
                await record_event(
                    connection,
                    actor=Actor.user(press.by),
                    verb=press.verb,
                    subject=Subject(
                        kind=cast(SubjectKind, named.kind), id=named.id, name=named.name
                    ),
                    object=press.guest,
                    at=press.at,
                )

    async def _messaged(
        self, connection: Connection, press: _Press, done: Sequence[Shared]
    ) -> None:
        """One write's things in the guest's messages, one a kind of thing; what was taken from
        them leaves the message it was in."""
        about: dict[str, list[str]] = {}
        for one in done:
            thing = self._about(*one)
            about.setdefault(thing.kind, []).append(thing.id)
        guest = press.guest.id
        if press.takes:
            gone = [await take_back_many_on(connection, guest, *each) for each in about.items()]
            if any(gone):
                announce(Audience.of_user(guest), About.MESSAGES)
        elif not press.back:
            told = press.carried.setdefault("told", {})
            for kind, ids in about.items():
                if kind in HELD_TOGETHER:
                    told[kind] = await post_shared(
                        connection, guest, kind, ids, into=told.get(kind)
                    )
                else:
                    for each in ids:
                        await post_message(connection, guest, Kind.SHARED, Thing(kind, each))
