# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files a pass filed for somebody that show only other people, gathered by person and by the
folder each sits in, with the two answers over a folder's files or a person's.

A folder nobody answered and no name on its path points at the person was filed by faces alone:
those rows lead, and the person's own answer covers them. Under a folder named for the person the
person may simply be out of the frame, so each such row is its own press."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sift.kernel.access import Viewer
from sift.kernel.cover_frame import CoverFrame
from sift.kernel.filed_showing_others import FiledShowingOthers, FilesAnswered
from sift.kernel.serving import face_version
from sift.slices.suggestions.service_folders import FolderRuleMixin

#: Files by the person and the folder they are listed under.
_Placed = dict[tuple[str, str], set[str]]


#: The most files one answer reaches inside the request; more is a task.
IN_REQUEST_AT_MOST = 200


@dataclass(frozen=True, slots=True)
class OthersFolder:
    """One folder's files filed for one person that show only other people."""

    folder_id: str
    folder: str
    path: str
    #: The files asked about: every face on them carries a name.
    files: int
    #: The files left out of the question until their last face is named.
    waiting: int
    #: A folder on the path is named for the person, or somebody answered the folder as them.
    named_for: bool


@dataclass(frozen=True, slots=True)
class OthersPerson:
    """One person's such files: the folders faces alone led to, then the ones named for them."""

    person_id: str
    person: str
    #: What the person's own answer covers: the files under the folders not named for them, each
    #: counted once, and how many folders that is.
    files: int
    folders: int
    waiting: int
    rows: tuple[OthersFolder, ...]
    cover_asset_id: str | None = None
    cover_upload_id: str | None = None
    cover_at_ms: int | None = None
    cover_frame: CoverFrame | None = None
    cover_track_id: str | None = None
    art: str | None = None


class ShowingOthersMixin(FolderRuleMixin):
    """The list, and a Yes or a No over one of its folders or over a person."""

    async def showing_others(self, viewer: Viewer) -> list[OthersPerson]:
        """Everybody with such files, the most files faces alone led to first."""
        found = await self._faces.showing_others(viewer)
        if not found:
            return []
        asked, waiting, named = await self._placed(found)
        folders = await self._access.visible_folders_of(
            viewer, sorted({folder_id for _person, folder_id in asked})
        )
        people = await self._access.visible_people(
            viewer, sorted({person_id for person_id, _folder in asked})
        )
        listed: list[OthersPerson] = []
        for person_id, person in people.items():
            rows = [
                OthersFolder(
                    folder_id=folder_id,
                    folder=folders[folder_id].name,
                    path=folders[folder_id].rel_path,
                    files=len(files),
                    waiting=len(waiting.get((person_id, folder_id), ())),
                    named_for=named[person_id, folder_id],
                )
                for (who, folder_id), files in asked.items()
                if who == person_id and folder_id in folders
            ]
            if not rows:
                continue
            rows.sort(key=lambda row: (row.named_for, -row.files, row.path, row.folder_id))
            led = [row for row in rows if not row.named_for]
            covered: set[str] = set()
            for row in led:
                covered |= asked[person_id, row.folder_id]
            still: set[str] = set()
            for (who, _folder), files in waiting.items():
                if who == person_id:
                    still |= files
            listed.append(
                OthersPerson(
                    person_id=person_id,
                    person=person.name,
                    files=len(covered),
                    folders=len(led),
                    waiting=len(still),
                    rows=tuple(rows),
                    cover_asset_id=person.cover_asset_id,
                    cover_upload_id=person.cover_upload_id,
                    cover_at_ms=person.cover_at_ms,
                    cover_frame=person.cover_frame,
                    cover_track_id=person.cover_track_id,
                    art=face_version(viewer.cache_stamp),
                )
            )
        listed.sort(key=lambda one: (-one.files, one.person.casefold(), one.person_id))
        return listed

    async def showing_others_total(self, viewer: Viewer) -> int:
        """How many rows the list holds for this viewer: each folder of each person."""
        return sum(len(one.rows) for one in await self.showing_others(viewer))

    async def _placed(
        self, found: Sequence[FiledShowingOthers]
    ) -> tuple[_Placed, _Placed, dict[tuple[str, str], bool]]:
        """The files asked about and the files waiting, by person and the folder each is listed
        under, and which of those folders are named for the person. A file with a copy in a
        folder named for the person is listed there alone, so no other press reaches it."""
        where = await self._store.folders_holding([one.asset_id for one in found])
        named = await self._named_for(
            {(one.person_id, folder) for one in found for folder in where.get(one.asset_id, ())}
        )
        asked: _Placed = {}
        waiting: _Placed = {}
        for one in found:
            holding = where.get(one.asset_id, set())
            own = {folder for folder in holding if named[one.person_id, folder]}
            kept = waiting if one.waits else asked
            for folder in own or holding:
                kept.setdefault((one.person_id, folder), set()).add(one.asset_id)
        return asked, waiting, named

    async def _named_for(self, pairs: Iterable[tuple[str, str]]) -> dict[tuple[str, str], bool]:
        """Whether each (person, folder) is a folder named or answered for the person, by the
        pass's own reading (`_led_by_faces`)."""
        return {
            (person_id, folder_id): await self._is_named_for(folder_id, person_id)
            for person_id, folder_id in pairs
        }

    async def _is_named_for(self, folder_id: str, person_id: str) -> bool:
        """A folder answered as somebody else is not named for this person: it is where a face
        alone can have filed them."""
        claims = await self._store.claims_for(folder_id)
        return any(
            one.kind == "person" and one.state == "confirmed" and one.person_id == person_id
            for one in claims
        ) or await self._on_a_path_named_for(folder_id, person_id)

    async def answer_showing_others(
        self, viewer: Viewer, person_id: str, *, folder_id: str | None, keep: bool
    ) -> FilesAnswered:
        """Yes (`keep` False) takes the person off the files and keeps them off; No keeps them
        there by this viewer's word. Over one folder's files, or with no folder over every folder
        faces alone led to. The files are read again here, never taken from the press."""
        found = [
            one
            for one in await self._faces.showing_others(viewer)
            if one.person_id == person_id and not one.waits
        ]
        asked, _waiting, named = await self._placed(found)
        if folder_id is not None:
            files = sorted(asked.get((person_id, folder_id), ()))
        else:
            files = sorted(
                {
                    asset_id
                    for (_person, folder), held in asked.items()
                    if not named[_person, folder]
                    for asset_id in held
                }
            )
        if not files:
            return FilesAnswered(changed=0)
        if len(files) > IN_REQUEST_AT_MOST:
            await self._faces.start_showing_others(viewer, person_id, files, keep=keep)
            return FilesAnswered(changed=len(files), running=True)
        if keep:
            return await self._faces.keep_showing_others(viewer, person_id, files)
        return await self._faces.take_off_showing_others(viewer, person_id, files)
