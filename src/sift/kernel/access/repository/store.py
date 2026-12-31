# SPDX-License-Identifier: AGPL-3.0-or-later
"""The repository itself: one object, and every scoped read in Sift goes through it.

The reads live one module per thing read (`read_files`, `read_people`, ...); what is here is the
one object they make up, so there is one object that knows who is asking, and the writes that
change what one user may see.
"""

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
    """A thing an event is about, as the record keeps it: its kind, its id, what it was CALLED.

    The name is a snapshot, never a lookup: a revoked grant or a vaulted file resolves to nothing.
    """

    kind: str
    id: str
    name: str | None = None


@dataclass(frozen=True, slots=True)
class Recording:
    """One ledger event, to be written in the same transaction as the change beside it.

    Plain strings, which `_write_for` turns into the ledger's own types; a kind spelled wrong is
    caught there at run time.
    """

    #: The signed-in user who took the act. Every recording made here is somebody's: a pass
    #: does not conceal a file or share one.
    user_id: str
    verb: str
    subjects: tuple[Named, ...]
    object: Named | None = None
    #: The moment of the press it is an act of, where that press writes over several pages.
    at: int | None = None


#: The record of a group write, built from the guests it reached; None records nothing.
Said = Callable[[list[str]], Recording | None]

#: `MAX_PAGE_SIZE` is re-exported from `kernel.paging`, where the routes' ceiling is the same fact.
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
    """The permission-scoped read path. One per database.

    Held on the application rather than reached for through a global, so a test can hand it a
    different database instead of reaching in to swap one out.
    """

    async def set_asset_vault(self, viewer: Viewer, asset_id: str, *, vault: bool) -> bool:
        """Put one file in the vault or take it back out. False if there is nothing to write to.

        False is "not there" and "not yours" alike, or it would confirm a hidden file exists. Only
        an unlocked vault resolves a concealed row here, as `open_asset`: a placeholder is a way of
        looking, and a write from behind it would be the reveal. So taking a file back out needs no
        rule of its own: whoever resolves it has proved the PIN.
        """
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
            # One already so is neither written nor recorded, as in a press on several.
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
        """Put a selection in the vault or take it back out. Answers what it was allowed to touch,
        and the files it changed: one already so is neither written nor recorded. `at` is the
        moment of a press this is one page of, so History tells the press as one.

        The list form of the write above, resolving the selection itself through `actionable_of`
        (the resolution IS the permission), so it allows exactly what the single write would. The
        `Actionable` says why the rest were left out.
        """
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
                # One event per file, since a file's own page asks when THIS file went out of
                # sight. No names: the files still exist.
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
        """The same, for a folder, which carries everything under it.

        One write covers a tree, every copy of every file under it. Resolved through the folder
        query with `reveal` closed, for the reason the one above gives.
        """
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
            # The FOLDER, not everything under it: the folder was the act.
            events=[
                Recording(
                    user_id=viewer.id,
                    verb="hidden" if vault else "revealed",
                    subjects=(Named("folder", folder_id, str(rows[0]["name"])),),
                )
            ],
            # And as this user's own opinion, which outlives `hidden_at` being cleared on a reveal.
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
        """Share or restrict one object for one person.

        Re-granting returns the existing row: the control says the state, so pressing it twice is
        not an error. `event` is what somebody DID, built by the sharing feature, which knows the
        user's name; optional, since arranging permissions is not an act.
        """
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
        """Take one grant back. `event` is the record of it (see `grant` for why it is optional).

        The row is deleted, so the record is the only trace the share was made. Where a group the
        user is in still gives it, the row stays as the group's.
        """
        self._check_object(object_type, object_id)
        # The one that most has to be atomic. Taking a share away and leaving that user's
        # pictures reachable from their own browser is the revoke not having happened.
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
        """Before these folders' rows go with files still on record under them (`folders_gone`)."""
        await folders_gone.keep_held(self._db, folder_ids, root_id=root_id)

    async def forget_object(self, object_type: ObjectType, object_id: str) -> None:
        """Drop every grant naming an object that is being deleted.

        `acl_grants.object_id` can carry no foreign key, so nothing cascades: deleting an object
        without calling this leaves grants applying to whatever next has that id.
        """
        self._check_object(object_type, object_id)
        async with self._db.write() as connection:
            named = await connection.execute_fetchall(
                _DELETE_OBJECT_GRANTS, (object_type.value, object_id)
            )
            await groups.forget(connection, object_type.value, object_id)
            # Only the users a grant named see differently once it goes; nobody else is told.
            told = NOBODY
            for user_id in sorted({str(row["subject_user_id"]) for row in named}):
                told = told | await bump_cache_stamp(connection, user_id)
            if told:
                announce_taken(told)

    async def forget_items(self, asset_ids: Sequence[str]) -> None:
        """Drop every grant naming files that have ended, in one write; none where no grant does.

        The batch form of `forget_object` for the one kind of object that ends in bulk. No picture
        counter is raised: the files are gone from every listing already, and the counter is for
        concealment (see `remove_asset_if_unplaced` for why a delete does not raise it).
        """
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
        """Share or restrict one object for a group, which is for each guest in it. Answers the
        guests, None for no such group."""
        self._check_object(object_type, object_id)

        async def give(connection: Connection, now: int) -> list[str] | None:
            return await groups.give(
                connection, group_id, object_type.value, object_id, effect.value, now
            )

        reached = await self._write_for_groups(give, said, taken=lambda: effect is Effect.RESTRICT)
        if reached is not None:
            await self._give_the_rest(group_id)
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
        """Take one grant back from a group. A guest keeps it only where it was also made to them
        or to another group they are in."""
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
        """Put guests in a group, each given what it holds. Answers the ones added: never an
        admin, nor a guest already in it."""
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
            await self._give_the_rest(group_id)
        return added

    async def take_out_of_group(
        self, group_id: str, user_ids: Sequence[str], *, said: Said | None = None
    ) -> list[str]:
        """Take guests out of a group. What only the group gave them is gone in the same write."""

        async def take(connection: Connection, now: int) -> list[str]:
            del now
            return [
                one
                for one in dict.fromkeys(user_ids)
                if await groups.remove_member(connection, group_id, one)
            ]

        return await self._write_for_groups(take, said, taken=lambda: True) or []

    async def create_group_by(self, user_id: str, name: str) -> GuestGroup:
        """`create_group`, with its line in History."""

        async def wrote(connection: Connection, made: GuestGroup) -> None:
            line = Recording(
                user_id=user_id, verb="added", subjects=(Named(GUEST_GROUP, made.id, made.name),)
            )
            await _record(connection, (line,))

        return await self.create_group(name, wrote=wrote)

    async def rename_group_by(self, user_id: str, group_id: str, name: str) -> bool:
        """`rename_group`, with its line in History: the name it has, and the one it had."""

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
        """Remove a group and take back everything it was given. Answers who was in it, None for
        no such group."""

        async def remove(connection: Connection, now: int) -> list[str] | None:
            del now
            return await groups.remove_group(connection, group_id)

        return await self._write_for_groups(remove, said, taken=lambda: True)

    async def _give_the_rest(self, group_id: str) -> None:
        """The shares a press left owed its guests, a page a write, each sized by what the last
        held the writer for. A stop part way leaves the rest to the next start."""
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
        """One write of the group rules, the record `said` makes of whom it reached, and the
        note for each of them. `taken`, asked once it has run: whether it can take from them."""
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
        events: Sequence[Recording] = (),
        opinion: OpinionWrite | None = None,
        write: AbstractAsyncContextManager[Connection] | None = None,
    ) -> None:
        """A write that changes what one user may see, and the note that says so. `write` is the
        write it is made in where it is not a plain one.

        One transaction, so no window leaves old pictures readable after the change. `events` ride
        in it too, since these acts leave nothing else behind. `opinion` is read BEFORE the
        statement, because after the upsert nothing remembers the value it replaced.
        """
        async with write or self._db.write() as connection:
            before = (
                None
                if opinion is None
                else await opinion_before(
                    connection,
                    subject_kind=opinion.subject_kind,
                    subject_id=opinion.subject_id,
                    user_id=opinion.user_id,
                    kind=opinion.kind,
                )
            )
            await connection.execute(sql, params)
            if opinion is not None:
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
    """One grant made to a user directly, in the caller's write: the row there already, or a new
    one. The caller checks the object and tells the user."""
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
    """One grant taken back, in the caller's write. Where a group the user is in still gives it,
    the row stays as the group's."""
    named = {
        "type": object_type.value,
        "object": object_id,
        "user": user_id,
        "effect": effect.value,
    }
    await connection.execute(groups.KEEP_FOR_THE_GROUP, named)
    await connection.execute(groups.DROP_UNLESS_A_GROUP_GIVES, named)


async def _record(connection: Connection, events: Sequence[Recording]) -> None:
    """Write each event down, on the connection of the change it is the record of."""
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
