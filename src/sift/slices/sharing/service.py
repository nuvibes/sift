# SPDX-License-Identifier: AGPL-3.0-or-later
"""Making and unmaking the grants the resolver already reads; this slice enforces nothing."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from sift.kernel.access import (
    AccessError,
    Effect,
    Named,
    ObjectType,
    Recording,
    Repository,
    Viewer,
    visibility_deferred,
    visibility_refill,
    visibility_withdrawing,
)
from sift.kernel.access.granted import folder_of_root
from sift.kernel.access.held_follows import follow_again
from sift.kernel.access.job_lines import Kept
from sift.kernel.db import Database, in_clause
from sift.kernel.ledger import NAME_NOW
from sift.kernel.log import get_logger, security_event
from sift.kernel.messages import WHOLE_LIBRARY, Kind, Thing, take_back, tell
from sift.kernel.wiring import Part
from sift.slices.sharing.group_selection import GroupSelectionSharing
from sift.slices.sharing.groups import GroupSharing, given, taken_back
from sift.slices.sharing.selection import SelectionSharing, Shared

log = get_logger(__name__)


class SharingError(Exception):
    """A grant will not be made or removed, and the message says why."""


class NoSuchSubject(SharingError):
    """There is no user with that id to share with."""


class NoSuchObject(SharingError):
    """The thing to share isn't there: a grant on it would record an act about nothing."""


class SubjectNotAGuest(SharingError):
    """The user is an admin, who sees everything: a grant would read as in force and do nothing."""


class InertGrant(SharingError):
    """The object named cannot carry a grant of that shape: an inert row would read as in force."""


_USER_ROLE = "SELECT role FROM users WHERE id = ?"

#: A collection a guest made for themselves: nobody else's to be given, so no grant names one.
_GUEST_SHELVES = (
    "SELECT c.id FROM collections c JOIN users u ON u.id = c.owner_id"
    " WHERE c.id IN (?*) AND u.role <> 'admin'"
)

_WORDS: dict[ObjectType, str] = {
    ObjectType.ITEM: "file",
    ObjectType.FOLDER: "folder",
    ObjectType.TAG: "tag",
    ObjectType.PERSON: "person",
    ObjectType.COLLECTION: "Collection",
    ObjectType.PHOTO_SET: "Photo Set",
    ObjectType.SITE: "Site",
    ObjectType.SONG: "song",
}

#: The places a hold is carried from, as `held_follows` names them.
_PLACES: dict[ObjectType, Literal["folder", "root"]] = {
    ObjectType.FOLDER: "folder",
    ObjectType.ROOT: "root",
}

#: One seek by id, never the whole user list: this runs on every press.
_USERNAME = "SELECT username FROM users WHERE id = ?"

#: The record's word for a grant's object; the whole library and a library folder: `_named`.
_SHARED_KINDS: dict[ObjectType, str] = {
    ObjectType.ITEM: "asset",
    ObjectType.FOLDER: "folder",
    ObjectType.TAG: "tag",
    ObjectType.PERSON: "person",
    ObjectType.COLLECTION: "collection",
    ObjectType.PHOTO_SET: "photo_set",
    ObjectType.SITE: "site",
    ObjectType.SONG: "song",
}

#: Names come from here, not the kernel's grants query: the resolver needs no usernames.
# By id, as the user list orders: a wall-clock second can go backwards and a ULID cannot.
_USERNAMES = "SELECT id, username, role, disabled FROM users ORDER BY id"


@dataclass(frozen=True, slots=True)
class GrantView:
    """One grant, with the name of the user it was made to."""

    subject_user_id: str
    username: str
    effect: Effect
    created_at: int
    #: Made to the user themselves, and each group that gives it, as its id and name.
    direct: bool = True
    through: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class ShareableUser:
    """A user a grant could name, for the picker beside the share control."""

    id: str
    username: str
    role: str
    disabled: bool


class SharingService:
    """Grant production. One per application, reached at `app.state.sharing`."""

    def __init__(self, database: Database, access: Repository) -> None:
        self._db = database
        self._access = access
        self._folding: asyncio.Task[None] | None = None
        self._fold_asked = False
        self.groups = GroupSharing(
            database,
            access,
            checked=self._require_shareable,
            about=_about,
            named=self._named,
            fold_soon=self._fold_soon,
        )
        self._selection = SelectionSharing(
            database, named=self._named, about=_about, fold_soon=self._fold_soon
        )
        self._group_selection = GroupSelectionSharing(
            database,
            named=self._named,
            about=_about,
            give_the_rest=self.groups.give_the_rest,
            fold_soon=self._fold_soon,
        )

    async def users(self) -> list[ShareableUser]:
        """Everybody a grant could be made to, admins included and marked, in list order."""
        rows = await self._db.fetch_all(_USERNAMES)
        return [
            ShareableUser(
                id=str(row["id"]),
                username=str(row["username"]),
                role=str(row["role"]),
                disabled=bool(row["disabled"]),
            )
            for row in rows
        ]

    async def grants_on(self, object_type: ObjectType, object_id: str | None) -> list[GrantView]:
        """Who this one thing is shared with, and who it is restricted from."""
        try:
            grants = await self._access.grants_on(object_type, object_id)
            reasons = await self._access.reasons_on(object_type, object_id)
        except AccessError as exc:
            raise InertGrant(str(exc)) from exc
        names = {user.id: user.username for user in await self.users()}
        why = {(one.user_id, one.effect): one for one in reasons}
        return [
            GrantView(
                subject_user_id=grant.subject_user_id,
                # A missing name means a deleted user raced the read; kept so it can be revoked.
                username=names.get(grant.subject_user_id, "(deleted user)"),
                effect=grant.effect,
                created_at=grant.created_at,
                direct=why[grant.subject_user_id, grant.effect].direct,
                through=why[grant.subject_user_id, grant.effect].groups,
            )
            for grant in grants
            if (grant.subject_user_id, grant.effect) in why
        ]

    async def share(
        self,
        viewer: Viewer,
        object_type: ObjectType,
        object_id: str | None,
        subject_user_id: str,
        effect: Effect,
    ) -> list[GrantView]:
        """Make one grant, replacing the opposite effect, and hand back the whole panel."""
        await self.require_guest(subject_user_id)
        await self._require_shareable(object_type, object_id)
        opposite = Effect.RESTRICT if effect is Effect.SHARE else Effect.SHARE
        made = await self._recording(viewer, given(effect), object_type, object_id, subject_user_id)
        await self._db.execute(visibility_deferred.MAY_DEFER)
        try:
            # The opposite is cleared with no event: the share's own event says what happened.
            await self._access.revoke(object_type, object_id, subject_user_id, opposite)
            await self._access.grant(object_type, object_id, subject_user_id, effect, event=made)
        except AccessError as exc:
            raise InertGrant(str(exc)) from exc
        finally:
            await self._db.execute(visibility_deferred.NO_DEFER)
        security_event(
            "sharing.granted",
            object_type=object_type.value,
            object_id=object_id,
            subject_user_id=subject_user_id,
            effect=effect.value,
        )
        if effect is Effect.SHARE:
            await tell(self._db, subject_user_id, Kind.SHARED, _about(object_type, object_id))
        else:
            await take_back(self._db, subject_user_id, _about(object_type, object_id))
        await self._fold_soon()
        return await self.grants_on(object_type, object_id)

    async def revoke(
        self,
        viewer: Viewer,
        object_type: ObjectType,
        object_id: str | None,
        subject_user_id: str,
        effect: Effect,
    ) -> list[GrantView]:
        """Take one grant back, effective on the subject's very next request."""
        await self._require_object(object_type, object_id)
        taken = await self._recording(
            viewer, taken_back(effect), object_type, object_id, subject_user_id
        )
        await self._db.execute(visibility_deferred.MAY_DEFER)
        try:
            await self._access.revoke(object_type, object_id, subject_user_id, effect, event=taken)
        except AccessError as exc:
            raise InertGrant(str(exc)) from exc
        finally:
            await self._db.execute(visibility_deferred.NO_DEFER)
        security_event(
            "sharing.revoked",
            object_type=object_type.value,
            object_id=object_id,
            subject_user_id=subject_user_id,
            effect=effect.value,
        )
        if effect is Effect.SHARE:
            await take_back(self._db, subject_user_id, _about(object_type, object_id))
        await self._restrict_lifted([(object_type, object_id)], subject_user_id, effect)
        await self._fold_soon()
        return await self.grants_on(object_type, object_id)

    async def _restrict_lifted(
        self, things: Sequence[Shared], subject_user_id: str, effect: Effect
    ) -> None:
        """A restrict on a folder or a library folder taken back: the files Sift kept private as
        they left it, and that stand under it again, are no longer private by themselves."""
        if effect is not Effect.RESTRICT:
            return
        for object_type, object_id in things:
            kind = _PLACES.get(object_type)
            if kind is not None and object_id is not None:
                await follow_again(self._db, subject_user_id, kind, object_id, "restricted")

    async def share_many(
        self, viewer: Viewer, things: Sequence[Shared], subject_user_id: str, effect: Effect
    ) -> None:
        """`share` for each of a selection, as one press: nothing is written where one of them
        cannot be shared."""
        await self.require_guest(subject_user_id)
        await self._press_many(viewer, things, subject_user_id, effect, back=False)

    async def revoke_many(
        self, viewer: Viewer, things: Sequence[Shared], subject_user_id: str, effect: Effect
    ) -> None:
        """`revoke` for each of a selection, as one press."""
        await self._press_many(viewer, things, subject_user_id, effect, back=True)

    async def on_files(
        self,
        viewer: Viewer,
        files: Sequence[str],
        subject_user_id: str,
        effect: Effect,
        *,
        back: bool,
        carried: dict[str, Any] | None = None,
    ) -> list[str]:
        """`share_many`, or `revoke_many` with `back`, for a page of a whole selection of files,
        already checked; the files it changed. `carried` is what the pages of one press share: its
        moment, its act in History and the guest's message."""
        if not back:
            await self.require_guest(subject_user_id)
        guest = Named("login", subject_user_id, await self._username(subject_user_id))
        return await self._selection.files(viewer, files, guest, effect, back=back, carried=carried)

    async def _press_many(
        self,
        viewer: Viewer,
        things: Sequence[Shared],
        subject_user_id: str,
        effect: Effect,
        *,
        back: bool,
    ) -> None:
        wanted = await self._all_there(things, shareable=not back)
        guest = Named("login", subject_user_id, await self._username(subject_user_id))
        await self._selection.press(viewer, wanted, guest, effect, back=back)
        if back:
            await self._restrict_lifted(wanted, subject_user_id, effect)

    async def press_many_on_group(
        self, viewer: Viewer, things: Sequence[Shared], group_id: str, effect: Effect, *, back: bool
    ) -> None:
        """Share each of a selection with a group, keep it from one or take it back, as one press:
        nothing is written where one of them cannot be."""
        found = await self.groups.detail(group_id)
        wanted = await self._all_there(things, shareable=not back)
        await self._group_selection.press(viewer, wanted, found, effect, back=back)

    async def _all_there(self, things: Sequence[Shared], *, shareable: bool) -> list[Shared]:
        """The things of a selection, each once, all proved to be there."""
        wanted = list(dict.fromkeys(things))
        for object_type, object_id in wanted:
            if object_id is None or object_type is ObjectType.GLOBAL:
                # A grant of a shape that can match nothing is refused by the read, as it is alone.
                await self.grants_on(object_type, object_id)
        missing = await self._missing(wanted, shareable=shareable)
        if missing is not None:
            raise NoSuchObject(f"there's no such {_WORDS[missing[0]]}: {missing[1]}")
        return wanted

    async def finish_taking(self, users: Sequence[str]) -> None:
        """For the task a large press is handed to: every file left to take, taken,
        and these users told."""
        await visibility_withdrawing.finish_taking(self._db, users)

    async def task_name_of(self, object_type: ObjectType, object_id: str | None) -> str | Kept:
        """What a press is about, as its task's row names it to whoever reads the row."""
        named = await self._named(object_type, object_id)
        if object_id is None or named.id is None:
            return "the whole library"
        return Kept(named.kind, named.id, f"a {_WORDS.get(object_type, 'folder')}")

    async def _fold_soon(self) -> None:
        """What a large press left: a narrowing's files taken before it answers, unless its caller
        hands them to a task (`visibility_withdrawing.left_to_a_task`), then a widening's
        filed and the counts folded after it, a page at a time."""
        await visibility_withdrawing.finish_taking(self._db)
        if await self._db.fetch_one(visibility_refill.ANY_PAGE) is None:
            return
        self._fold_asked = True
        if self._folding is None or self._folding.done():
            self._folding = asyncio.get_running_loop().create_task(self._fold())

    async def _fold(self) -> None:
        """The pages a press left owed, by the one paced loop (`visibility_refill.next_page`); a
        stop part way leaves the rest owed, taken up by the next press, write or start."""
        paced = visibility_refill.Paced()
        try:
            while self._fold_asked:
                self._fold_asked = False
                more = await visibility_refill.next_page(self._db, paced)
                while more:
                    await asyncio.sleep(paced.pause)
                    more = await visibility_refill.next_page(self._db, paced)
        except Exception:
            log.exception("sharing.fold_failed")

    async def _recording(
        self,
        viewer: Viewer,
        verb: str,
        object_type: ObjectType,
        object_id: str | None,
        subject_user_id: str,
    ) -> Recording:
        """What to write down, built before the write so a revoke still names the user."""
        return Recording(
            user_id=viewer.id,
            verb=verb,
            subjects=(await self._named(object_type, object_id),),
            # `login` (a user who signs in) and not `username`, which is a name on a site.
            object=Named("login", subject_user_id, await self._username(subject_user_id)),
        )

    async def _named(self, object_type: ObjectType, object_id: str | None) -> Named:
        """What a grant is about, as History names it: a library folder is the folder it is."""
        kind = _SHARED_KINDS.get(object_type)
        if object_id is None:
            return Named("grant", object_type.value, "the whole library")
        if kind is not None:
            return Named(kind, object_id)
        folder = await folder_of_root(self._db, object_id)
        return Named("grant", object_id) if folder is None else Named("folder", *folder)

    async def _username(self, subject_user_id: str) -> str | None:
        """What the user is called, for the snapshot. None when it has gone between the two."""
        row = await self._db.fetch_one(_USERNAME, (subject_user_id,))
        return None if row is None else str(row["username"])

    async def _missing(self, things: Sequence[Shared], *, shareable: bool) -> Shared | None:
        """The first of these that is not there, or none. A grant on a whole kind names nothing;
        with `shareable`, a collection a guest created for themselves is not there either."""
        asked: dict[ObjectType, list[str]] = {}
        for object_type, object_id in things:
            if object_id is not None and object_type in _SHARED_KINDS:
                asked.setdefault(object_type, []).append(object_id)
        there: set[Shared] = set()
        for object_type, ids in asked.items():
            found = await self._ids(NAME_NOW[_SHARED_KINDS[object_type]], ids)
            if shareable and object_type is ObjectType.COLLECTION:
                found -= await self._ids(_GUEST_SHELVES, ids)
            there.update((object_type, one) for one in found)
        return next(
            (one for one in things if one[0] in asked and one[1] is not None and one not in there),
            None,
        )

    async def _ids(self, statement: str, ids: Sequence[str]) -> set[str]:
        sql, values = in_clause(statement, ids)
        return {str(row["id"]) for row in await self._db.fetch_all(sql, values)}

    async def _require_object(self, object_type: ObjectType, object_id: str | None) -> None:
        """The thing a grant is about, proved to be there; a grant on a whole kind names nothing."""
        if await self._missing([(object_type, object_id)], shareable=False) is not None:
            raise NoSuchObject(f"there's no such {_WORDS[object_type]}")

    async def _require_shareable(self, object_type: ObjectType, object_id: str | None) -> None:
        """The thing is there, and is not a collection a guest created for themselves."""
        if await self._missing([(object_type, object_id)], shareable=True) is not None:
            raise NoSuchObject(f"there's no such {_WORDS[object_type]}")

    async def require_guest(self, subject_user_id: str) -> None:
        """The user a grant is about to name, proved to be one a grant can mean something to."""
        row = await self._db.fetch_one(_USER_ROLE, (subject_user_id,))
        if row is None:
            raise NoSuchSubject("there's no such user")
        if str(row["role"]) != "guest":
            raise SubjectNotAGuest(
                "An admin already sees everything, so sharing with an admin changes nothing."
            )


def _about(object_type: ObjectType, object_id: str | None) -> Thing:
    """What a message about this grant is about: the thing, or a whole library or folder."""
    kind = _SHARED_KINDS.get(object_type)
    if kind is None or object_id is None:
        return Thing("library", object_id or WHOLE_LIBRARY)
    return Thing(kind, object_id)


SERVICE: Part[SharingService] = Part("sharing")
