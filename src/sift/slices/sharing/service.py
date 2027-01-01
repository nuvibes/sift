# SPDX-License-Identifier: AGPL-3.0-or-later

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
from sift.kernel.refused import Answered
from sift.kernel.wiring import Part
from sift.slices.sharing.group_selection import GroupSelectionSharing
from sift.slices.sharing.groups import GroupSharing, given, taken_back
from sift.slices.sharing.selection import SelectionSharing, Shared

log = get_logger(__name__)


class SharingError(Exception):
    pass


class NoSuchSubject(Answered, SharingError):
    status = 404


class NoSuchObject(Answered, SharingError):
    status = 404


class SubjectNotAGuest(Answered, SharingError):
    status = 409


class InertGrant(Answered, SharingError):
    status = 422


_USER_ROLE = "SELECT role FROM users WHERE id = ?"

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

_PLACES: dict[ObjectType, Literal["folder", "root"]] = {
    ObjectType.FOLDER: "folder",
    ObjectType.ROOT: "root",
}

_USERNAME = "SELECT username FROM users WHERE id = ?"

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

_USERNAMES = "SELECT id, username, role, disabled FROM users ORDER BY id"


@dataclass(frozen=True, slots=True)
class GrantView:
    subject_user_id: str
    username: str
    effect: Effect
    created_at: int
    direct: bool = True
    through: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class ShareableUser:
    id: str
    username: str
    role: str
    disabled: bool


class SharingService:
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
        await self.require_guest(subject_user_id)
        await self._require_shareable(object_type, object_id)
        opposite = Effect.RESTRICT if effect is Effect.SHARE else Effect.SHARE
        made = await self._recording(viewer, given(effect), object_type, object_id, subject_user_id)
        await self._db.execute(visibility_deferred.MAY_DEFER)
        try:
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
        if effect is not Effect.RESTRICT:
            return
        for object_type, object_id in things:
            kind = _PLACES.get(object_type)
            if kind is not None and object_id is not None:
                await follow_again(self._db, subject_user_id, kind, object_id, "restricted")

    async def share_many(
        self, viewer: Viewer, things: Sequence[Shared], subject_user_id: str, effect: Effect
    ) -> None:
        await self.require_guest(subject_user_id)
        await self._press_many(viewer, things, subject_user_id, effect, back=False)

    async def revoke_many(
        self, viewer: Viewer, things: Sequence[Shared], subject_user_id: str, effect: Effect
    ) -> None:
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
        found = await self.groups.detail(group_id)
        wanted = await self._all_there(things, shareable=not back)
        await self._group_selection.press(viewer, wanted, found, effect, back=back)

    async def _all_there(self, things: Sequence[Shared], *, shareable: bool) -> list[Shared]:
        wanted = list(dict.fromkeys(things))
        for object_type, object_id in wanted:
            if object_id is None or object_type is ObjectType.GLOBAL:
                await self.grants_on(object_type, object_id)
        missing = await self._missing(wanted, shareable=shareable)
        if missing is not None:
            raise NoSuchObject(f"there's no such {_WORDS[missing[0]]}: {missing[1]}")
        return wanted

    async def finish_taking(self, users: Sequence[str]) -> None:
        await visibility_withdrawing.finish_taking(self._db, users)

    async def task_name_of(self, object_type: ObjectType, object_id: str | None) -> str | Kept:
        named = await self._named(object_type, object_id)
        if object_id is None or named.id is None:
            return "the whole library"
        return Kept(named.kind, named.id, f"a {_WORDS.get(object_type, 'folder')}")

    async def _fold_soon(self) -> None:
        await visibility_withdrawing.finish_taking(self._db)
        if await self._db.fetch_one(visibility_refill.ANY_PAGE) is None:
            return
        self._fold_asked = True
        if self._folding is None or self._folding.done():
            self._folding = asyncio.get_running_loop().create_task(self._fold())

    async def _fold(self) -> None:
        paced = visibility_refill.PACED()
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
        return Recording(
            user_id=viewer.id,
            verb=verb,
            subjects=(await self._named(object_type, object_id),),
            object=Named("login", subject_user_id, await self._username(subject_user_id)),
        )

    async def _named(self, object_type: ObjectType, object_id: str | None) -> Named:
        kind = _SHARED_KINDS.get(object_type)
        if object_id is None:
            return Named("grant", object_type.value, "the whole library")
        if kind is not None:
            return Named(kind, object_id)
        folder = await folder_of_root(self._db, object_id)
        return Named("grant", object_id) if folder is None else Named("folder", *folder)

    async def _username(self, subject_user_id: str) -> str | None:
        row = await self._db.fetch_one(_USERNAME, (subject_user_id,))
        return None if row is None else str(row["username"])

    async def _missing(self, things: Sequence[Shared], *, shareable: bool) -> Shared | None:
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
        if await self._missing([(object_type, object_id)], shareable=False) is not None:
            raise NoSuchObject(f"there's no such {_WORDS[object_type]}")

    async def _require_shareable(self, object_type: ObjectType, object_id: str | None) -> None:
        if await self._missing([(object_type, object_id)], shareable=True) is not None:
            raise NoSuchObject(f"there's no such {_WORDS[object_type]}")

    async def require_guest(self, subject_user_id: str) -> None:
        row = await self._db.fetch_one(_USER_ROLE, (subject_user_id,))
        if row is None:
            raise NoSuchSubject("there's no such user")
        if str(row["role"]) != "guest":
            raise SubjectNotAGuest(
                "Admins can already see everything, so you don't need to share with them."
            )


def _about(object_type: ObjectType, object_id: str | None) -> Thing:
    kind = _SHARED_KINDS.get(object_type)
    if kind is None or object_id is None:
        return Thing("library", object_id or WHOLE_LIBRARY)
    return Thing(kind, object_id)


SERVICE: Part[SharingService] = Part("sharing")
