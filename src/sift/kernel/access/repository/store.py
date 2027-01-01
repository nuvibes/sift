# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import cast

from sift.kernel.access import folders_gone, groups, visibility_hiding, visibility_withdrawing
from sift.kernel.access.repository.assets import (
    _SET_ASSET_VAULT_MANY,
)
from sift.kernel.access.repository.folders import (
    _SET_FOLDER_VAULT,
    visible_folders_query,
)
from sift.kernel.access.repository.grants import (
    _DELETE_ITEM_GRANTS,
    _DELETE_OBJECT_GRANTS,
    _INSERT_GRANT,
    _ITEMS_GRANTED,
)
from sift.kernel.access.repository.guest_groups import GuestGroup, GuestGroups
from sift.kernel.access.repository.read_collections import CollectionReads
from sift.kernel.access.repository.read_counts import CountReads
from sift.kernel.access.repository.read_folders import FolderReads
from sift.kernel.access.repository.read_grants import GrantReads
from sift.kernel.access.repository.read_listed_files import ListedFileReads
from sift.kernel.access.repository.read_loops import LoopReads
from sift.kernel.access.repository.read_one_file import OneFileReads
from sift.kernel.access.repository.read_people import PeopleReads
from sift.kernel.access.repository.read_photo_sets import PhotoSetReads
from sift.kernel.access.repository.read_sites import SiteReads
from sift.kernel.access.repository.read_songs import SongReads
from sift.kernel.access.repository.read_tags import TagReads
from sift.kernel.access.repository.read_waiting import WaitingReads
from sift.kernel.access.repository.views import (
    Actionable,
    Grant,
    _grant_from_row,
    _is_object_id,
)
from sift.kernel.access.sentences_pieces import GUEST_GROUP
from sift.kernel.access.viewer import Effect, ObjectType, Viewer
from sift.kernel.audience import NOBODY
from sift.kernel.cache_stamp import bump_cache_stamp
from sift.kernel.changes import About, announce, announce_taken
from sift.kernel.content.entity_state import OpinionWrite, opinion_before
from sift.kernel.content.user_state import OpinionKind, record_opinion
from sift.kernel.db import Connection, Params, Row, in_clause
from sift.kernel.db_writer import PRESS_HOLD_TARGET_MS, PagePacer
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.log import get_logger
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.vocabulary import Subject, SubjectKind

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Named:
    kind: str
    id: str
    name: str | None = None


@dataclass(frozen=True, slots=True)
class Recording:
    user_id: str
    verb: str
    subjects: tuple[Named, ...]
    object: Named | None = None
    at: int | None = None


Said = Callable[[list[str]], Recording | None]

__all__ = ["MAX_PAGE_SIZE", "Repository"]


class Repository(
    ListedFileReads,
    OneFileReads,
    FolderReads,
    TagReads,
    PeopleReads,
    SiteReads,
    CollectionReads,
    PhotoSetReads,
    SongReads,
    LoopReads,
    CountReads,
    GrantReads,
    GuestGroups,
    WaitingReads,
):
    async def set_asset_vault(self, viewer: Viewer, asset_id: str, *, vault: bool) -> bool:
        row = await self._one(viewer, asset_id, reveal=1 if viewer.show_hidden else 0)
        if row is None:
            self._log_denied(viewer, asset_id)
            return False
        now = self._now()
        async with self._db.write() as connection:
            changed = await connection.execute_fetchall(
                _SET_ASSET_VAULT_MANY,
                {
                    "asset_ids": json.dumps([asset_id]),
                    "viewer": viewer.id,
                    "hidden": 1 if vault else 0,
                    "hidden_at": now if vault else None,
                    "now": now,
                },
            )
            if list(changed):
                event = Recording(
                    user_id=viewer.id,
                    verb="hidden" if vault else "revealed",
                    subjects=(Named("asset", asset_id),),
                )
                await _record(connection, [event])
                announce(await bump_cache_stamp(connection, viewer.id), About.LIBRARY)
        return True

    async def set_asset_vault_many(
        self, viewer: Viewer, asset_ids: Sequence[str], *, vault: bool, at: int | None = None
    ) -> tuple[Actionable, list[str]]:
        actionable = await self.actionable_of(viewer, asset_ids)
        if not actionable.allowed:
            return actionable, []
        now = self._now()
        async with self._db.write() as connection:
            rows = await connection.execute_fetchall(
                _SET_ASSET_VAULT_MANY,
                {
                    "asset_ids": json.dumps(list(actionable.allowed)),
                    "viewer": viewer.id,
                    "hidden": 1 if vault else 0,
                    "hidden_at": now if vault else None,
                    "now": now,
                },
            )
            moved = {str(row["asset_id"]) for row in rows}
            changed = [one for one in actionable.allowed if one in moved]
            if changed:
                events = [
                    Recording(
                        user_id=viewer.id,
                        verb="hidden" if vault else "revealed",
                        subjects=(Named("asset", one),),
                        at=at,
                    )
                    for one in changed
                ]
                await _record(connection, events)
                announce(await bump_cache_stamp(connection, viewer.id), About.LIBRARY)
        return actionable, changed

    async def set_folder_vault(self, viewer: Viewer, folder_id: str, *, vault: bool) -> bool:
        if not _is_object_id(folder_id):
            return False
        rows = await self._db.fetch_all(
            visible_folders_query(admin=viewer.is_admin, named=True),
            {
                "viewer": viewer.id,
                "is_admin": 1 if viewer.is_admin else 0,
                "folder_id": folder_id,
                "folder_ids": None,
                "parent_id": None,
                "root_id": None,
                "top_level": 0,
                "places": None,
                "reveal": 1 if viewer.show_hidden else 0,
            },
        )
        if not rows:
            self._log_denied(viewer, folder_id)
            return False
        now = self._now()
        await self._write_for(
            viewer.id,
            _SET_FOLDER_VAULT,
            {
                "folder_id": folder_id,
                "viewer": viewer.id,
                "hidden": 1 if vault else 0,
                "hidden_at": now if vault else None,
                "now": now,
            },
            events=[
                Recording(
                    user_id=viewer.id,
                    verb="hidden" if vault else "revealed",
                    subjects=(Named("folder", folder_id, str(rows[0]["name"])),),
                )
            ],
            opinion=OpinionWrite(
                user_id=viewer.id,
                subject_kind="folder",
                subject_id=folder_id,
                kind=OpinionKind.HIDE,
                after=1 if vault else 0,
            ),
            write=visibility_hiding.pressed(self._db, viewer.id, "folder", folder_id, hidden=vault),
        )
        return True

    async def grant(
        self,
        object_type: ObjectType,
        object_id: str | None,
        subject_user_id: str,
        effect: Effect,
        *,
        event: Recording | None = None,
    ) -> Grant:
        self._check_object(object_type, object_id)

        write = self._pressed(subject_user_id, taking=effect is Effect.RESTRICT)
        async with write or self._db.write() as connection:
            row = await make_grant(
                connection, object_type, object_id, subject_user_id, effect, self._now()
            )
            await _record(connection, () if event is None else (event,))
            announce(await bump_cache_stamp(connection, subject_user_id), About.LIBRARY)
        granted = _grant_from_row(row)
        log.info(
            "access.granted",
            object_type=granted.object_type.value,
            object_id=granted.object_id,
            subject_user_id=granted.subject_user_id,
            effect=granted.effect.value,
        )
        return granted

    async def revoke(
        self,
        object_type: ObjectType,
        object_id: str | None,
        subject_user_id: str,
        effect: Effect,
        *,
        event: Recording | None = None,
    ) -> None:
        self._check_object(object_type, object_id)
        write = self._pressed(subject_user_id, taking=effect is Effect.SHARE)
        async with write or self._db.write() as connection:
            await take_grant(connection, object_type, object_id, subject_user_id, effect)
            await _record(connection, () if event is None else (event,))
            announce(await bump_cache_stamp(connection, subject_user_id), About.LIBRARY)
        log.info(
            "access.revoked",
            object_type=object_type.value,
            object_id=object_id,
            subject_user_id=subject_user_id,
            effect=effect.value,
        )

    def _pressed(
        self, user_id: str, *, taking: bool
    ) -> AbstractAsyncContextManager[Connection] | None:
        return visibility_withdrawing.pressed(self._db, user_id) if taking else None

    async def keep_what_folders_held(
        self, folder_ids: Sequence[str], *, root_id: str | None = None
    ) -> None:
        await folders_gone.keep_held(self._db, folder_ids, root_id=root_id)

    async def forget_object(self, object_type: ObjectType, object_id: str) -> None:
        self._check_object(object_type, object_id)
        async with self._db.write() as connection:
            named = await connection.execute_fetchall(
                _DELETE_OBJECT_GRANTS, (object_type.value, object_id)
            )
            await groups.forget(connection, object_type.value, object_id)
            told = NOBODY
            for user_id in sorted({str(row["subject_user_id"]) for row in named}):
                told = told | await bump_cache_stamp(connection, user_id)
            if told:
                announce_taken(told)

    async def forget_items(self, asset_ids: Sequence[str]) -> None:
        files = json.dumps([one for one in dict.fromkeys(asset_ids) if _is_object_id(one)])
        rows = await self._db.fetch_all(_ITEMS_GRANTED, {"files": files})
        wanted = [str(row["object_id"]) for row in rows]
        if not wanted:
            return
        async with self._db.write() as connection:
            for start in range(0, len(wanted), MAX_PAGE_SIZE):
                page = wanted[start : start + MAX_PAGE_SIZE]
                for statement in (_DELETE_ITEM_GRANTS, groups.FORGET_ITEMS):
                    sql, values = in_clause(statement, page)
                    await connection.execute(sql, values)

    async def give_group(
        self,
        group_id: str,
        object_type: ObjectType,
        object_id: str | None,
        effect: Effect,
        *,
        said: Said | None = None,
    ) -> list[str] | None:
        self._check_object(object_type, object_id)

        async def give(connection: Connection, now: int) -> list[str] | None:
            return await groups.give(
                connection, group_id, object_type.value, object_id, effect.value, now
            )

        reached = await self._write_for_groups(give, said, taken=lambda: effect is Effect.RESTRICT)
        if reached is not None:
            await self.give_the_rest(group_id)
        return reached

    async def take_from_group(
        self,
        group_id: str,
        object_type: ObjectType,
        object_id: str | None,
        effect: Effect,
        *,
        said: Said | None = None,
    ) -> list[str]:
        self._check_object(object_type, object_id)

        async def take(connection: Connection, now: int) -> list[str]:
            del now
            return await groups.take_back(
                connection, group_id, object_type.value, object_id, effect.value
            )

        return await self._write_for_groups(take, said, taken=lambda: effect is Effect.SHARE) or []

    async def add_to_group(
        self, group_id: str, user_ids: Sequence[str], *, said: Said | None = None
    ) -> list[str]:
        restricts = False

        async def add(connection: Connection, now: int) -> list[str]:
            nonlocal restricts
            restricts = bool(await connection.execute_fetchall(_GROUP_RESTRICTS, (group_id,)))
            return [
                one
                for one in dict.fromkeys(user_ids)
                if await groups.add_member(connection, group_id, one, now)
            ]

        added = await self._write_for_groups(add, said, taken=lambda: restricts) or []
        if added:
            await self.give_the_rest(group_id)
        return added

    async def take_out_of_group(
        self, group_id: str, user_ids: Sequence[str], *, said: Said | None = None
    ) -> list[str]:

        async def take(connection: Connection, now: int) -> list[str]:
            del now
            return [
                one
                for one in dict.fromkeys(user_ids)
                if await groups.remove_member(connection, group_id, one)
            ]

        return await self._write_for_groups(take, said, taken=lambda: True) or []

    async def create_group_by(self, user_id: str, name: str) -> GuestGroup:

        async def wrote(connection: Connection, made: GuestGroup) -> None:
            line = Recording(
                user_id=user_id, verb="added", subjects=(Named(GUEST_GROUP, made.id, made.name),)
            )
            await _record(connection, (line,))

        return await self.create_group(name, wrote=wrote)

    async def rename_group_by(self, user_id: str, group_id: str, name: str) -> bool:

        async def wrote(connection: Connection, was: str, now: str) -> None:
            line = Recording(
                user_id=user_id,
                verb="renamed",
                subjects=(Named(GUEST_GROUP, group_id, now),),
                object=Named(GUEST_GROUP, group_id, was),
            )
            await _record(connection, (line,))

        return await self.rename_group(group_id, name, wrote=wrote)

    async def remove_group(self, group_id: str, *, said: Said | None = None) -> list[str] | None:

        async def remove(connection: Connection, now: int) -> list[str] | None:
            del now
            return await groups.remove_group(connection, group_id)

        return await self._write_for_groups(remove, said, taken=lambda: True)

    async def give_the_rest(self, group_id: str) -> None:
        pacer = PagePacer(groups.FIRST_PAGE, most=groups.MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        asked = pacer.size
        given = [group_id] * asked
        while len(given) == asked:
            asked = pacer.size
            async with self._db.write() as connection:
                began = time.monotonic()
                given = await groups.give_page(connection, self._now(), group_id, asked)
                told = NOBODY
                for user_id in sorted(set(given)):
                    told = told | await bump_cache_stamp(connection, user_id)
                if told:
                    announce(told, About.LIBRARY)
            pacer.held((time.monotonic() - began) * 1000)
            await asyncio.sleep(pacer.pause)

    async def _write_for_groups(
        self,
        change: Callable[[Connection, int], Awaitable[list[str] | None]],
        said: Said | None,
        *,
        taken: Callable[[], bool],
    ) -> list[str] | None:
        async with self._db.write() as connection:
            reached = await change(connection, self._now())
            if reached is None:
                return None
            event = None if said is None else said(reached)
            if event is not None:
                await _record(connection, (event,))
            told = NOBODY
            for user_id in reached:
                told = told | await bump_cache_stamp(connection, user_id)
            if told and taken():
                announce_taken(told)
            elif told:
                announce(told, About.LIBRARY)
            return reached

    async def _write_for(
        self,
        user_id: str,
        sql: str,
        params: Params,
        *,
        events: Sequence[Recording],
        opinion: OpinionWrite,
        write: AbstractAsyncContextManager[Connection],
    ) -> None:
        async with write as connection:
            before = await opinion_before(
                connection,
                subject_kind=opinion.subject_kind,
                subject_id=opinion.subject_id,
                user_id=opinion.user_id,
                kind=opinion.kind,
            )
            await connection.execute(sql, params)
            await record_opinion(
                connection,
                user_id=opinion.user_id,
                subject_kind=opinion.subject_kind,
                subject_id=opinion.subject_id,
                kind=opinion.kind,
                before=before,
                after=opinion.after,
                at=self._now(),
            )
            await _record(connection, events)
            announce(await bump_cache_stamp(connection, user_id), About.LIBRARY)


_GROUP_RESTRICTS = (
    "SELECT 1 FROM acl_group_grants WHERE group_id = ? AND effect = 'restrict' LIMIT 1"
)


async def make_grant(
    connection: Connection,
    object_type: ObjectType,
    object_id: str | None,
    user_id: str,
    effect: Effect,
    now: int,
) -> Row:
    values = (new_id(), object_type.value, object_id, user_id, effect.value, now)
    [row] = await connection.execute_fetchall(_INSERT_GRANT, values)
    await groups.made_direct(connection, str(row["id"]))
    return row


async def take_grant(
    connection: Connection,
    object_type: ObjectType,
    object_id: str | None,
    user_id: str,
    effect: Effect,
) -> None:
    named = {
        "type": object_type.value,
        "object": object_id,
        "user": user_id,
        "effect": effect.value,
    }
    await connection.execute(groups.KEEP_FOR_THE_GROUP, named)
    await connection.execute(groups.DROP_UNLESS_A_GROUP_GIVES, named)


async def _record(connection: Connection, events: Sequence[Recording]) -> None:
    for one in events:
        await record_event(
            connection,
            actor=Actor.user(one.user_id),
            verb=one.verb,
            subject=[
                Subject(kind=cast(SubjectKind, each.kind), id=each.id, name=each.name)
                for each in one.subjects
            ],
            object=(
                None
                if one.object is None
                else Object(
                    kind=cast(SubjectKind, one.object.kind),
                    id=one.object.id,
                    name=one.object.name,
                )
            ),
            at=one.at,
        )
