# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sift.kernel.access import Viewer
from sift.kernel.access.sentences import many
from sift.kernel.workbench import (
    ASSET,
    Aside,
    Band,
    Preview,
    Recorded,
    Summary,
    Worded,
)
from sift.slices.suggestions.service import (
    FILED_QUEUE,
    FILENAMES_QUEUE,
    QUEUE,
    SILENT,
    TAKEN_BACK,
    SuggestionService,
    Written,
)
from sift.slices.suggestions.store import NameFiling
from sift.slices.suggestions.worded import filed_said, filenames_said, folders_said

NAME = QUEUE

FILED = FILED_QUEUE

FOLDERS_GROUP = "folders"

SHOWING_OTHERS = "showing-others"

PREVIEW = 24


def _claim_anchor(claim_id: str) -> str:
    return f"/organize/{NAME}#claim-{claim_id}"


class FolderQueue:
    name = NAME
    title = "Folders to review"
    band = Band.DECISION
    group = FOLDERS_GROUP
    group_title = "Folders"
    purpose = "Folders whose names Sift thinks could be a Person or a Site."
    reversible = True

    def __init__(self, service: SuggestionService) -> None:
        self._service = service

    async def available(self) -> bool:
        return True

    async def survey(self, viewer: Viewer) -> Summary:
        outline = await self._service.outline(viewer, limit=PREVIEW)
        return Summary(
            name=NAME,
            title=self.title,
            verb="folders to name",
            verb_one="folder to name",
            decision=(
                "Is this folder the person it's named after? Yes adds every file in it to that "
                "person, and No discards the suggestion."
            ),
            icon="folder",
            count=outline.total,
            preview=tuple(
                Preview(kind=ASSET, id=cover, href=_claim_anchor(claim_id))
                for claim_id, cover in outline.covers[:PREVIEW]
                if cover
            ),
        )

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        try:
            recorded: Any = json.loads(payload)
        except ValueError:
            return ()
        if not isinstance(recorded, dict):
            return ()
        wrote = recorded.get("written")
        pairs = _pairs(wrote, "attributed") if isinstance(wrote, dict) else ()
        wanted = [asset_id for asset_id, _person in pairs][:PREVIEW]
        if not wanted:
            return ()
        allowed = await self._service.visible_of(viewer, wanted)
        return tuple(
            Preview(kind=ASSET, id=one, href=f"/asset/{one}") for one in wanted if one in allowed
        )

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        recorded = json.loads(payload)
        if not isinstance(recorded, dict):
            return False
        claim_id = str(recorded.get("claim_id", ""))
        if not claim_id:
            return False
        if recorded.get("kind") == "ignored":
            name_key = str(recorded.get("name_key", ""))
            if not name_key:
                return False
            return await self._service.unignore(claim_id=claim_id, name_key=name_key)
        written = recorded.get("written")
        if not isinstance(written, dict):
            return False
        return await self._service.take_back(_written(written), claim_id=claim_id)

    def worded(self, recorded: Recorded) -> Worded | None:
        return folders_said(recorded)


class FiledQueue:
    name = FILED
    title = "Added without asking"
    band = Band.RECORD
    group = FOLDERS_GROUP
    group_title = None
    purpose = None
    reversible = True

    def __init__(self, service: SuggestionService) -> None:
        self._service = service

    async def available(self) -> bool:
        return True

    async def survey(self, viewer: Viewer) -> Summary:
        return Summary(
            name=FILED,
            title=self.title,
            verb="folders added",
            verb_one="folder added",
            decision=(
                "Sift added these folders automatically because it already recognized the Person."
                " Click Undo to remove the Person from a folder's files. Sift won't add that"
                " folder again."
            ),
            icon="folder_supervised",
            count=await self._service.filed_total(viewer),
        )

    def worded(self, recorded: Recorded) -> Worded | None:
        return filed_said(recorded)

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        found = _folder_record(payload)
        wanted = found.assets[:PREVIEW] if found else []
        if not wanted:
            return ()
        allowed = await self._service.visible_of(viewer, wanted)
        return tuple(
            Preview(kind=ASSET, id=one, href=f"/asset/{one}") for one in wanted if one in allowed
        )

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        found = _folder_record(payload)
        if found is None:
            return False
        if found.kind == SILENT:
            return await self._service.take_back_silent(
                viewer,
                folder_id=found.folder_id,
                person_id=found.person_id,
                names=found.names,
                created=found.created,
            )
        return await self._service.put_folder_back(
            viewer,
            folder_id=found.folder_id,
            person_id=found.person_id,
            asset_ids=found.assets,
            linked=found.linked,
            refused=found.refused,
        )


class ShowingOthersQueue:
    name = SHOWING_OTHERS
    title = "May be the wrong Person"
    band = Band.DECISION
    group = FOLDERS_GROUP
    group_title = None
    purpose = "Files that may be assigned to the wrong Person."
    reversible = False

    def __init__(self, service: SuggestionService) -> None:
        self._service = service

    async def available(self) -> bool:
        return True

    async def survey(self, viewer: Viewer) -> Summary:
        return Summary(
            name=SHOWING_OTHERS,
            title=self.title,
            verb="folders to check",
            verb_one="folder to check",
            decision=(
                "Sift added these files to a Person, but every face in them has someone else's"
                " name. Yes removes the Person from the files, and No keeps them."
            ),
            icon="person_alert",
            count=await self._service.showing_others_total(viewer),
        )

    def worded(self, recorded: Recorded) -> Worded | None:
        return None

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        return False


class FiledFromFilenamesQueue:
    name = FILENAMES_QUEUE
    title = "Enriched from filenames"
    band = Band.LOG
    group = None
    group_title = None
    purpose = "Files Sift assigned to a username based on the filename."
    reversible = True

    def __init__(self, service: SuggestionService) -> None:
        self._service = service

    async def available(self) -> bool:
        return True

    async def survey(self, viewer: Viewer) -> Summary:
        filed = await self._service.filed_from_filenames(viewer)
        waiting = await self._service.numbers_waiting()
        return Summary(
            name=FILENAMES_QUEUE,
            title=self.title,
            verb="files assigned by filename",
            verb_one="file assigned by filename",
            decision=(
                "Sift assigned these files to a username because the filename contains the"
                " username, a post or an ID. A username shows where a file came from, not who is"
                " in it."
            ),
            icon=GLYPH,
            count=filed,
            advice=FILED_ADVICE,
            aside=_filed_aside(waiting),
        )

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        declined = _declined_record(payload)
        filed = [one.asset_id for one in declined[1]] if declined else _filed_record(payload)[1]
        wanted = filed[:PREVIEW]
        if not wanted:
            return ()
        allowed = await self._service.visible_of(viewer, wanted)
        return tuple(
            Preview(kind=ASSET, id=one, href=f"/asset/{one}") for one in wanted if one in allowed
        )

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        photo_set_id = _set_record(payload)
        if photo_set_id:
            return await self._service.take_back_set(photo_set_id, by=viewer)
        declined = _declined_record(payload)
        if declined is not None:
            username_id, filings, refused = declined
            return await self._service.put_username_back(
                viewer, username_id=username_id, filings=filings, refused=refused
            )
        username_id, assets = _filed_record(payload)
        if not username_id or not assets:
            return False
        return await self._service.take_back_filings(username_id=username_id, asset_ids=assets)

    def worded(self, recorded: Recorded) -> Worded | None:
        return filenames_said(recorded)


FILED_ADVICE = (
    "Sorted by the number of files. Check the largest groups first, and undo any"
    " files that don't belong."
)


def _filed_aside(waiting: int) -> Aside | None:
    if not waiting:
        return None
    numbers = "ID is" if waiting == 1 else "IDs are"
    return Aside(
        said=(
            f"{many(waiting)} {numbers} waiting for a username. Add each ID to its username on "
            "the Site's People tab."
        ),
        link="Open Sites",
        href="/sites",
    )


GLYPH = "document_scanner"


@dataclass(frozen=True, slots=True)
class _FolderRecord:
    kind: str
    folder_id: str
    person_id: str
    assets: list[str]
    linked: bool
    refused: bool
    names: dict[str, str]
    created: bool


def _folder_record(payload: str) -> _FolderRecord | None:
    try:
        recorded: Any = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(recorded, dict) or recorded.get("kind") not in (SILENT, TAKEN_BACK):
        return None
    folder_id = str(recorded.get("folder_id") or "")
    person_id = str(recorded.get("person_id") or "")
    if not folder_id or not person_id:
        return None
    found = recorded.get("assets")
    names = recorded.get("names")
    return _FolderRecord(
        kind=str(recorded["kind"]),
        folder_id=folder_id,
        person_id=person_id,
        assets=[str(one) for one in found] if isinstance(found, list) else [],
        linked=recorded.get("linked") is True,
        refused=recorded.get("refused") is True,
        names={str(k): str(v) for k, v in names.items()} if isinstance(names, dict) else {},
        created=recorded.get("created") is True,
    )


def _set_record(payload: str) -> str:
    try:
        recorded: Any = json.loads(payload)
    except ValueError:
        return ""
    if not isinstance(recorded, dict) or recorded.get("kind") != "post_set":
        return ""
    return str(recorded.get("photo_set_id", ""))


def _declined_record(payload: str) -> tuple[str, list[NameFiling], list[str]] | None:
    try:
        recorded: Any = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(recorded, dict) or recorded.get("kind") != "declined":
        return None
    rows = recorded.get("files")
    filings = [
        NameFiling(
            asset_id=str(row[0]),
            source=str(row[1]),
            decided_at=row[2] if isinstance(row[2], int) else None,
            post_id=None if row[3] is None else str(row[3]),
        )
        for row in (rows if isinstance(rows, list) else [])
        if isinstance(row, list) and len(row) == 4 and row[0] and row[1]
    ]
    refused = recorded.get("refused")
    return (
        str(recorded.get("username_id", "")),
        filings,
        [str(one) for one in refused] if isinstance(refused, list) else [],
    )


def _filed_record(payload: str) -> tuple[str, list[str]]:
    try:
        recorded: Any = json.loads(payload)
    except ValueError:
        return "", []
    if not isinstance(recorded, dict):
        return "", []
    found = recorded.get("assets")
    assets = [str(one) for one in found] if isinstance(found, list) else []
    return str(recorded.get("username_id", "")), assets


def _pairs(recorded: Any, key: str) -> tuple[tuple[str, str], ...]:
    return tuple((str(one), str(two)) for one, two in recorded.get(key, ()))


def _pair(recorded: Any, key: str) -> tuple[str, str] | None:
    found = recorded.get(key)
    return None if found is None else (str(found[0]), str(found[1]))


def _written(recorded: Any) -> Written:
    return Written(
        attributed=_pairs(recorded, "attributed"),
        filed=_pairs(recorded, "filed"),
        faces=tuple(str(one) for one in recorded.get("faces", ())),
        created_people=tuple(str(one) for one in recorded.get("created_people", ())),
        alias=_pair(recorded, "alias"),
        username_linked=_pair(recorded, "username_linked"),
        remembered=_pairs(recorded, "remembered"),
        namesakes=_pairs(recorded, "namesakes"),
        names_left_out=_pairs(recorded, "names_left_out"),
    )
