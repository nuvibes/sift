# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence

from sift.kernel.access import (
    Viewer,
    attribute_assets_recording_on,
    detach_person_on,
    gone_from_hidden,
    person_is_bare_on,
    remove_alias_on,
    remove_person_on,
    unlink_username_from_person_on,
)
from sift.kernel.access.sentences import plural
from sift.kernel.audience import EVERY_ADMIN, Audience
from sift.kernel.changes import About, announce, announce_now
from sift.kernel.db import Connection
from sift.kernel.ledger import Object as LedgerObject
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import Subject
from sift.slices.suggestions.service_base import (
    AUTOMATIC,
    FILED_FROM_A_NAME,
    FILED_QUEUE,
    FILENAMES_QUEUE,
    TAKEN_BACK,
    FolderTakenOff,
    UsernameTakenOff,
    Written,
)
from sift.slices.suggestions.service_folders import FolderRuleMixin
from sift.slices.suggestions.store import NameFiling

log = get_logger(__name__)


def _taken_back_sentence(name: str, place: str, files: int) -> str:
    if files:
        return f"Removed {plural(files, 'file', 'files')} in the folder {place} from {name}"
    return f"Removed the folder {place} from {name}"


class UndoMixin(FolderRuleMixin):
    async def take_back(self, written: Written, *, claim_id: str) -> bool:
        if written.created_people:
            async with self._store.write() as connection:
                await gone_from_hidden.keep(connection, "person", *written.created_people)
        by_username = await self._lift_files(written)
        async with self._store.write() as connection:
            await self._faces.unname_faces(connection, written.faces)
            if written.alias is not None:
                person_id, alias = written.alias
                await remove_alias_on(connection, person_id=person_id, alias=alias)
            if written.username_linked is not None:
                username_id, person_id = written.username_linked
                await unlink_username_from_person_on(
                    connection, username_id=username_id, person_id=person_id
                )
            for folder_id, person_id in written.remembered:
                await self._store.forget_folder_person_on(
                    connection, folder_id=folder_id, person_id=person_id
                )
            announce(
                await self._told(
                    connection,
                    people=[person_id for _, person_id in written.attributed]
                    + list(written.created_people),
                    usernames=list(by_username)
                    + ([written.username_linked[0]] if written.username_linked else []),
                ),
                About.LIBRARY,
            )
            for person_id in written.created_people:
                if await person_is_bare_on(connection, person_id):
                    await remove_person_on(connection, person_id)
            reopened = await self._store.reopen_on(connection, claim_id)
            await self._store.let_names_in_on(connection, written.names_left_out)
            for namesake_id, _folder in written.namesakes:
                await self._store.reopen_on(connection, namesake_id)

        await self._unteach_after(written)

        log.info("suggestions.taken_back", files=len(written.attributed), faces=len(written.faces))
        return reopened

    async def _lift_files(self, written: Written) -> dict[str, list[str]]:
        by_person: dict[str, list[str]] = {}
        for asset_id, person_id in written.attributed:
            by_person.setdefault(person_id, []).append(asset_id)
        for person_id, files in by_person.items():

            async def detach(
                connection: Connection, page: list[str], person: str = person_id
            ) -> Audience:
                await detach_person_on(connection, asset_ids=page, person_id=person)
                return await self._told(connection, people=[person])

            await self._in_paced_writes(files, detach)
        by_username: dict[str, list[str]] = {}
        for asset_id, username_id in written.filed:
            by_username.setdefault(username_id, []).append(asset_id)
        for username_id, under in by_username.items():

            async def unfile(
                connection: Connection, page: list[str], name: str = username_id
            ) -> Audience:
                await self._store.unfile_on(
                    connection, username_id=name, source=AUTOMATIC, asset_ids=page
                )
                return await self._told(connection, usernames=[name])

            await self._in_paced_writes(under, unfile)
        return by_username

    async def _unteach_after(self, written: Written) -> None:
        remembered = {person_id for _folder, person_id in written.remembered}
        if written.faces and len(remembered) == 1:
            await self._faces.unteach(written.faces, next(iter(remembered)))
        withdrawn = 0
        for _claim, folder_id in written.namesakes:
            for person_id in remembered:
                withdrawn += await self._faces.withdraw_proposals(folder_id, person_id)
        if withdrawn:
            announce_now(EVERY_ADMIN, About.LIBRARY)

    async def take_back_silent(
        self,
        viewer: Viewer,
        *,
        folder_id: str,
        person_id: str,
        names: Mapping[str, str] | None = None,
        created: bool = False,
    ) -> bool:
        taken = await self._take_folder_back(
            viewer, folder_id=folder_id, person_id=person_id, names=names, created=created
        )
        return taken.files > 0 or taken.forgot

    async def take_back_folder(
        self, viewer: Viewer, *, folder_id: str, person_id: str
    ) -> FolderTakenOff:
        return await self._take_folder_back(
            viewer, folder_id=folder_id, person_id=person_id, record=True
        )

    async def _take_folder_back(
        self,
        viewer: Viewer,
        *,
        folder_id: str,
        person_id: str,
        record: bool = False,
        names: Mapping[str, str] | None = None,
        created: bool = False,
    ) -> FolderTakenOff:
        nothing = FolderTakenOff(files=0, forgot=False, decision_id=None)
        if await self._access.get_folder(viewer, folder_id) is None:
            return nothing
        if person_id not in await self._access.visible_people(viewer, [person_id]):
            return nothing
        under = await self._store.assets_under(folder_id)
        filed = await self._store.filed_by_a_folder(person_id, under, source=AUTOMATIC)
        allowed = await self._access.visible_of(viewer, filed)
        taking = [one for one in filed if one in allowed]
        linked = await self._store.folder_person_stands(folder_id, person_id)
        if not taking and not linked:
            return nothing
        decision_id: str | None = None
        async with self._store.write() as connection:
            removed = await detach_person_on(connection, asset_ids=taking, person_id=person_id)
            forgot = await self._store.forget_folder_person_on(
                connection, folder_id=folder_id, person_id=person_id
            )
            refused = await self._store.refuse_folder_person_on(
                connection, folder_id=folder_id, person_id=person_id
            )
            await self._store.leave_names_out_on(connection, folder_id, names or {})
            if record and self._recorder is not None:
                name = await self._store.person_name_on(connection, person_id)
                place = await self._store.folder_said_on(connection, folder_id)
                title = _taken_back_sentence(name, place, len(taking))
                decision_id = await self._recorder.record_on(
                    connection,
                    queue=FILED_QUEUE,
                    user_id=viewer.id,
                    title=title,
                    detail=f"{title}.",
                    payload=json.dumps(
                        {
                            "kind": TAKEN_BACK,
                            "folder_id": folder_id,
                            "person_id": person_id,
                            "assets": taking,
                            "linked": forgot,
                            "refused": refused,
                        }
                    ),
                    subjects=[
                        Subject(kind="folder", id=folder_id),
                        *(Subject(kind="asset", id=one) for one in taking),
                        Subject(kind="person", id=person_id),
                    ],
                    verb="removed",
                    object=LedgerObject(kind="person", id=person_id, name=name or None),
                )
            announce(await self._told(connection, people=[person_id]), About.LIBRARY)
            if created and await person_is_bare_on(connection, person_id):
                await remove_person_on(connection, person_id)
        if await self._faces.withdraw_proposals(folder_id, person_id):
            announce_now(EVERY_ADMIN, About.LIBRARY)
        log.info("suggestions.folder_taken_back", folder_id=folder_id, files=removed)
        return FolderTakenOff(files=removed, forgot=forgot, decision_id=decision_id)

    async def put_folder_back(
        self,
        viewer: Viewer,
        *,
        folder_id: str,
        person_id: str,
        asset_ids: Sequence[str],
        linked: bool,
        refused: bool,
    ) -> bool:
        if await self._access.get_folder(viewer, folder_id) is None:
            return False
        if person_id not in await self._access.visible_people(viewer, [person_id]):
            return False
        allowed = await self._access.visible_of(viewer, list(asset_ids))
        async with self._store.write() as connection:
            written = await attribute_assets_recording_on(
                connection,
                asset_ids=[one for one in asset_ids if one in allowed],
                person_id=person_id,
                source=AUTOMATIC,
            )
            relinked = linked and await self._store.remember_folder_person_on(
                connection, folder_id=folder_id, person_id=person_id
            )
            if refused:
                await self._store.forget_folder_refusal_on(
                    connection, folder_id=folder_id, person_id=person_id
                )
            announce(await self._told(connection, people=[person_id]), About.LIBRARY)
        if relinked and await self._faces.looking():
            faces = await self._faces.faces_in(folder_id)
            if await self._propose_main_group(folder_id, person_id, faces):
                announce_now(EVERY_ADMIN, About.LIBRARY)
        return bool(written or relinked)

    async def take_back_filings(self, *, username_id: str, asset_ids: Sequence[str]) -> bool:
        if not asset_ids:
            return False
        async with self._store.write() as connection:
            removed = await self._store.unfile_from_a_name_on(
                connection, username_id=username_id, sources=FILED_FROM_A_NAME, asset_ids=asset_ids
            )
            if removed:
                await self._store.refuse_filename_on(connection, asset_ids)
                announce(await self._told(connection, usernames=[username_id]), About.LIBRARY)
        return removed > 0

    async def take_back_username(self, viewer: Viewer, *, username_id: str) -> UsernameTakenOff:
        nothing = UsernameTakenOff(files=0, decision_id=None)
        username = await self._access.visible_username(viewer, username_id)
        if username is None:
            return nothing
        filed = await self._store.filed_from_a_name_under(username_id, FILED_FROM_A_NAME)
        allowed = await self._access.visible_of(viewer, [one.asset_id for one in filed])
        taking = [one for one in filed if one.asset_id in allowed]
        if not taking:
            return nothing
        already = await self._store.refused_filenames()
        refusing = [one.asset_id for one in taking if one.asset_id not in already]
        where = f" on {username.site_name}" if username.site_name else ""
        files = "1 file" if len(taking) == 1 else f"{len(taking):,} files"
        title = f"Removed {files} from {username.name}{where}"
        decision_id: str | None = None
        async with self._store.write() as connection:
            await self._store.unfile_from_a_name_on(
                connection,
                username_id=username_id,
                sources=FILED_FROM_A_NAME,
                asset_ids=[one.asset_id for one in taking],
            )
            await self._store.refuse_filename_on(connection, refusing)
            if self._recorder is not None:
                decision_id = await self._recorder.record_on(
                    connection,
                    queue=FILENAMES_QUEUE,
                    user_id=viewer.id,
                    title=title,
                    detail=f"{title}.",
                    payload=json.dumps(
                        {
                            "kind": "declined",
                            "username_id": username_id,
                            "name": username.name,
                            "site": username.site_name,
                            "files": [
                                [one.asset_id, one.source, one.decided_at, one.post_id]
                                for one in taking
                            ],
                            "refused": refusing,
                        }
                    ),
                    subjects=[
                        Subject(kind="username", id=username_id),
                        *(Subject(kind="asset", id=one.asset_id) for one in taking),
                    ],
                    verb="removed",
                    object=LedgerObject(kind="username", id=username_id, name=username.name),
                )
            announce(await self._told(connection, usernames=[username_id]), About.LIBRARY)
        log.info("suggestions.username_taken_back", files=len(taking))
        return UsernameTakenOff(files=len(taking), decision_id=decision_id)

    async def put_username_back(
        self,
        viewer: Viewer,
        *,
        username_id: str,
        filings: Sequence[NameFiling],
        refused: Sequence[str],
    ) -> bool:
        if not filings:
            return False
        if await self._access.visible_username(viewer, username_id) is None:
            return False
        allowed = await self._access.visible_of(viewer, [one.asset_id for one in filings])
        coming_back = [one for one in filings if one.asset_id in allowed]
        if not coming_back:
            return False
        async with self._store.write() as connection:
            written = await self._store.refile_from_a_name_on(connection, username_id, coming_back)
            if written:
                await self._store.unrefuse_filename_on(
                    connection, [one for one in refused if one in allowed]
                )
                announce(await self._told(connection, usernames=[username_id]), About.LIBRARY)
        return written > 0
