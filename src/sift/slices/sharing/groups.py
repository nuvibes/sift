# SPDX-License-Identifier: AGPL-3.0-or-later
"""Groups of guests: creating one, who is in it, and sharing a thing with all of them at once."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Final

from sift.kernel.access import (
    AccessError,
    Effect,
    Named,
    ObjectType,
    Recording,
    Repository,
    Viewer,
    visibility_deferred,
)
from sift.kernel.access.merging import staying
from sift.kernel.access.repository.guest_groups import (
    GroupGrant,
    GroupMember,
    GroupNameTaken,
    GuestGroup,
    Lost,
)
from sift.kernel.db import Database
from sift.kernel.log import security_event
from sift.kernel.messages import HELD_TOGETHER, Kind, Thing, post_message, post_shared
from sift.kernel.sql_splice import splice

__all__ = [
    "CannotBeGranted",
    "GroupDetail",
    "GroupNameTaken",
    "GroupSharing",
    "NoSuchGroup",
    "NotAGuest",
]

#: The record's word for a group of guests.
GROUP: Final = "guest_group"

_ROLES = "SELECT id, username, role FROM users WHERE id IN (SELECT value FROM json_each(?))"

#: What a group shares, for the messages a guest joining it is sent.
_SHARED_BY = splice(
    "SELECT object_type, object_id FROM acl_group_grants"
    " WHERE group_id = ? AND effect = 'share' AND {{STAYS}}",
    STAYS=staying("object_type", "object_id"),
)

#: Messages a write, when a guest joins a group that shares many things.
TOLD_PER_WRITE = 100


def given(effect: Effect) -> str:
    """The act of making a grant: sharing a thing, or keeping it private."""
    return "shared" if effect is Effect.SHARE else "restricted"


def taken_back(effect: Effect) -> str:
    """The act of taking a grant back."""
    return "unshared" if effect is Effect.SHARE else "unrestricted"


class NoSuchGroup(Exception):
    """There is no group with that id."""


class CannotBeGranted(Exception):
    """The object named cannot carry a grant of that shape."""


class NotAGuest(Exception):
    """A user named for a group is an admin, or is not there."""


@dataclass(frozen=True, slots=True)
class GroupDetail:
    """One group, who is in it, and what removing it would take away."""

    group: GuestGroup
    members: list[GroupMember]
    lost: Lost


class GroupSharing:
    """The group half of the sharing service. `checked` proves a thing is there and may be shared,
    `about` names it for a message and `named` for History, `fold_soon` files what a large press left owed: the sharing
    service's own, so a group is held to what a guest is."""

    def __init__(
        self,
        database: Database,
        access: Repository,
        *,
        checked: Callable[[ObjectType, str | None], Awaitable[None]],
        about: Callable[[ObjectType, str | None], Thing],
        named: Callable[[ObjectType, str | None], Awaitable[Named]],
        fold_soon: Callable[[], Awaitable[None]],
    ) -> None:
        self._db = database
        self._access = access
        self._checked = checked
        self._about = about
        self._named = named
        self._fold_soon = fold_soon

    async def listed(self) -> list[GuestGroup]:
        return await self._access.guest_groups()

    async def detail(self, group_id: str) -> GroupDetail:
        found = await self._access.guest_groups(group_id)
        if not found:
            raise NoSuchGroup(group_id)
        return GroupDetail(
            group=found[0],
            members=await self._access.group_members(group_id),
            lost=await self._access.lost_with_group(group_id),
        )

    async def create(self, viewer: Viewer, name: str) -> GuestGroup:
        made = await self._access.create_group_by(viewer.id, name)
        security_event("sharing.group_created", group_id=made.id, by=viewer.id)
        return made

    async def rename(self, viewer: Viewer, group_id: str, name: str) -> GroupDetail:
        if not await self._access.rename_group_by(viewer.id, group_id, name):
            raise NoSuchGroup(group_id)
        security_event("sharing.group_renamed", group_id=group_id)
        return await self.detail(group_id)

    async def remove(self, viewer: Viewer, group_id: str) -> None:
        """Remove a group. Every guest in it loses, in this write, what only it gave them."""
        group = (await self.detail(group_id)).group

        def said(reached: list[str]) -> Recording:
            del reached
            return Recording(
                user_id=viewer.id, verb="removed", subjects=(Named(GROUP, group.id, group.name),)
            )

        if await self._deferring(lambda: self._access.remove_group(group_id, said=said)) is None:
            raise NoSuchGroup(group_id)
        security_event("sharing.group_removed", group_id=group_id, by=viewer.id)
        await self._fold_soon()

    async def add(self, viewer: Viewer, group_id: str, user_ids: list[str]) -> GroupDetail:
        """Put guests in a group, one line of History for the press. Refused whole where one of
        them is an admin or is not there."""
        group = (await self.detail(group_id)).group
        wanted = list(dict.fromkeys(user_ids))
        rows = await self._db.fetch_all(_ROLES, (json.dumps(wanted),))
        names = {str(row["id"]): str(row["username"]) for row in rows if row["role"] == "guest"}
        if len(names) != len(wanted):
            raise NotAGuest

        def said(added: list[str]) -> Recording | None:
            if not added:
                return None
            return Recording(
                user_id=viewer.id,
                verb="added",
                subjects=tuple(Named("login", one, names[one]) for one in added),
                object=Named(GROUP, group.id, group.name),
            )

        added = await self._deferring(
            lambda: self._access.add_to_group(group_id, wanted, said=said)
        )
        security_event("sharing.group_joined", group_id=group_id, users=len(added or ()))
        await self._tell_what_is_shared(group_id, added or [])
        await self._fold_soon()
        return await self.detail(group_id)

    async def take_out(self, viewer: Viewer, group_id: str, user_id: str) -> GroupDetail:
        """Take one guest out. What only the group gave them is gone when this answers."""
        group = (await self.detail(group_id)).group
        rows = await self._db.fetch_all(_ROLES, (json.dumps([user_id]),))
        name = str(rows[0]["username"]) if rows else None

        def said(taken: list[str]) -> Recording | None:
            if not taken:
                return None
            return Recording(
                user_id=viewer.id,
                verb="removed",
                subjects=(Named(GROUP, group.id, group.name),),
                object=Named("login", user_id, name),
            )

        await self._deferring(
            lambda: self._access.take_out_of_group(group_id, [user_id], said=said)
        )
        security_event("sharing.group_left", group_id=group_id, subject_user_id=user_id)
        await self._fold_soon()
        return await self.detail(group_id)

    async def on(self, object_type: ObjectType, object_id: str | None) -> list[GroupGrant]:
        """The groups this thing was given to or kept from."""
        return await self._access.groups_on(object_type, object_id)

    async def share(
        self,
        viewer: Viewer,
        group_id: str,
        object_type: ObjectType,
        object_id: str | None,
        effect: Effect,
    ) -> None:
        """Share a thing with a group or keep it from one, replacing the opposite, as one line."""
        group = (await self.detail(group_id)).group
        await self._checked(object_type, object_id)
        opposite = Effect.RESTRICT if effect is Effect.SHARE else Effect.SHARE
        made = await self._recording(viewer, given(effect), object_type, object_id, group)

        async def press() -> list[str] | None:
            await self._access.take_from_group(group_id, object_type, object_id, opposite)
            return await self._access.give_group(
                group_id, object_type, object_id, effect, said=lambda reached: made
            )

        reached = await self._deferring(press)
        if reached is None:
            raise NoSuchGroup(group_id)
        security_event(
            "sharing.group_granted",
            group_id=group_id,
            object_type=object_type.value,
            object_id=object_id,
            effect=effect.value,
        )
        if effect is Effect.SHARE:
            about = self._about(object_type, object_id)
            async with self._db.write() as connection:
                for user_id in reached:
                    await post_message(connection, user_id, Kind.SHARED, about)
        await self._fold_soon()

    async def revoke(
        self,
        viewer: Viewer,
        group_id: str,
        object_type: ObjectType,
        object_id: str | None,
        effect: Effect,
    ) -> None:
        """Take a thing back from a group, effective on each guest's very next request."""
        group = (await self.detail(group_id)).group
        taken = await self._recording(viewer, taken_back(effect), object_type, object_id, group)
        await self._deferring(
            lambda: self._access.take_from_group(
                group_id, object_type, object_id, effect, said=lambda reached: taken
            )
        )
        security_event(
            "sharing.group_revoked",
            group_id=group_id,
            object_type=object_type.value,
            object_id=object_id,
            effect=effect.value,
        )
        await self._fold_soon()

    async def give_the_rest(self, group_id: str) -> None:
        """What earlier writes left the group's guests owed, a page a write."""
        await self._deferring(lambda: self._access.give_the_rest(group_id))

    async def _deferring[T](self, press: Callable[[], Awaitable[T]]) -> T:
        """Run one press as the sharing press runs: a widening too large to decide in it is filed
        after it, a narrowing never is."""
        await self._db.execute(visibility_deferred.MAY_DEFER)
        try:
            return await press()
        except AccessError as exc:
            raise CannotBeGranted(str(exc)) from exc
        finally:
            await self._db.execute(visibility_deferred.NO_DEFER)

    async def _recording(
        self,
        viewer: Viewer,
        verb: str,
        object_type: ObjectType,
        object_id: str | None,
        group: GuestGroup,
    ) -> Recording:
        """One line for the press, whoever is in the group: the thing, and the group by name."""
        return Recording(
            user_id=viewer.id,
            verb=verb,
            subjects=(await self._named(object_type, object_id),),
            object=Named(GROUP, group.id, group.name),
        )

    async def _tell_what_is_shared(self, group_id: str, users: list[str]) -> None:
        """What the group shares, to each guest who just joined it: one message a kind of thing,
        so a group that shares many pushes none of their other unread messages out."""
        if not users:
            return
        of_kind: dict[str, list[str]] = {}
        for row in await self._db.fetch_all(_SHARED_BY, (group_id,)):
            about = self._about(ObjectType(str(row["object_type"])), str(row["object_id"]) or None)
            of_kind.setdefault(about.kind, []).append(about.id)
        for user_id in users:
            for kind, ids in of_kind.items():
                into: str | None = None
                for start in range(0, len(ids), TOLD_PER_WRITE):
                    page = ids[start : start + TOLD_PER_WRITE]
                    async with self._db.write() as connection:
                        if kind in HELD_TOGETHER:
                            into = await post_shared(connection, user_id, kind, page, into=into)
                        else:
                            for each in page:
                                await post_message(
                                    connection, user_id, Kind.SHARED, Thing(kind, each)
                                )
                    await asyncio.sleep(0)
