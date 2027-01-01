# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from sift.kernel.access import (
    NumberedUsername,
    ObjectType,
    Repository,
    Viewer,
    bump_stamps_for_object,
)
from sift.kernel.audience import EVERY_ADMIN, Audience
from sift.kernel.content import FolderNode
from sift.kernel.cover_frame import CoverFrame
from sift.kernel.db import Connection
from sift.kernel.ledger import Object as LedgerObject
from sift.kernel.refused import Answered
from sift.kernel.seams import FaceEvidenceSeam, SettingsSeam
from sift.kernel.vocabulary import Subject
from sift.kernel.workbench import Recorder
from sift.slices.suggestions.metadata import Fields
from sift.slices.suggestions.naming import Username
from sift.slices.suggestions.store import Store

AUTOMATIC = "folder"


FROM_FILENAME = "filename"


FROM_METADATA = "metadata"


FILED_FROM_A_NAME: tuple[str, str] = (FROM_FILENAME, FROM_METADATA)


QUEUE = "folders"


FILED_QUEUE = "filed"


FILENAMES_QUEUE = "filenames"


PAGE = 50
ODD_FIRST = 24


SHOWN_PER_USERNAME = 24


MAX_OUTSTANDING = 500


class SuggestionError(Answered):
    status = 400


class NotFound(SuggestionError):
    status = 404


@dataclass(frozen=True, slots=True)
class FolderPass:
    folders: tuple[FolderNode, ...]
    stamps: Mapping[str, object]
    moved: tuple[FolderNode, ...]
    by_names: bool


FacesLooked = Literal["read", "not_yet", "off"]


@dataclass(frozen=True, slots=True)
class Proposal:
    id: str
    kind: str
    proposed: str
    evidence: str
    folder: str
    folder_id: str
    path: str
    files: int
    group_id: str | None = None
    face_id: str | None = None
    face_art: str | None = None
    near_miss: str | None = None
    faces: FacesLooked = "read"
    site: str | None = None
    is_username: bool = False
    dissenting: tuple[str, ...] = ()
    dissenting_total: int = 0
    cover: str = ""
    per_file: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Filed:
    person_id: str
    person: str
    folder_id: str
    folder: str
    path: str
    files: int
    person_files: int
    cover_asset_id: str | None = None
    cover_upload_id: str | None = None
    cover_at_ms: int | None = None
    cover_frame: CoverFrame | None = None
    cover_track_id: str | None = None
    art: str | None = None


@dataclass(frozen=True, slots=True)
class FiledFile:
    asset_id: str
    filename: str
    decision_id: str | None = None
    art: str | None = None


@dataclass(frozen=True, slots=True)
class FilingGroup:
    """One username, and the files a pass filed under it from their own names."""

    username_id: str
    name: str
    site: str | None
    person_id: str | None
    files: int
    shown: list[FiledFile] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class UsernameTakenOff:
    files: int
    decision_id: str | None


@dataclass(frozen=True, slots=True)
class Page:
    items: list[Proposal] = field(default_factory=list)
    total: int = 0


@dataclass(frozen=True, slots=True)
class Outline:
    total: int = 0
    covers: list[tuple[str, str]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Ignored:
    settled: bool = False
    claim_id: str = ""
    name_key: str = ""
    proposed: str = ""
    decision_id: str = ""


@dataclass(frozen=True, slots=True)
class Written:
    attributed: tuple[tuple[str, str], ...] = ()
    faces: tuple[str, ...] = ()
    created_people: tuple[str, ...] = ()
    alias: tuple[str, str] | None = None
    username_linked: tuple[str, str] | None = None
    remembered: tuple[tuple[str, str], ...] = ()
    filed: tuple[tuple[str, str], ...] = ()
    namesakes: tuple[tuple[str, str], ...] = ()
    names_left_out: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class Applied:
    person_id: str = ""
    created: bool = False
    files: int = 0
    faces: int = 0
    alias: bool = False
    username_linked: bool = False
    people: int = 0
    site: bool = False
    claim_id: str = ""
    proposed: str = ""
    written: Written = field(default_factory=Written)
    decision_id: str = ""


@dataclass(frozen=True, slots=True)
class MadeSet:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class PostSets:
    derive: Callable[[Sequence[str], str], Awaitable[MadeSet | None]]
    forget: Callable[[str, Viewer], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class PictureFields:
    read: Callable[[str], Awaitable[Fields]]


@dataclass(frozen=True, slots=True)
class FolderTakenOff:
    files: int
    forgot: bool
    decision_id: str | None


@dataclass(frozen=True, slots=True)
class SwapFolders:
    made: Callable[[], Awaitable[Arrivals]]


@dataclass(frozen=True, slots=True)
class Arrivals:
    containers: frozenset[str] = frozenset()
    by_name: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Filing:
    where: Username
    source: str
    number: NumberedUsername | None = None


SILENT = "silent"


TAKEN_BACK = "taken_back"


class SuggestionBase:
    def __init__(
        self,
        *,
        store: Store,
        access: Repository,
        faces: FaceEvidenceSeam,
        preferences: SettingsSeam,
        recorder: Recorder | None = None,
        sets: PostSets | None = None,
        pictures: PictureFields | None = None,
        swap_folders: SwapFolders | None = None,
    ) -> None:
        self._store = store
        self._access = access
        self._faces = faces
        self._preferences = preferences
        self._recorder = recorder
        self._sets = sets
        self._pictures = pictures
        self._swap_folders = swap_folders

    async def _record(
        self,
        connection: Connection,
        viewer: Viewer,
        receipt: tuple[str, str, str],
        subjects: Sequence[Subject] = (),
        object: LedgerObject | None = None,
    ) -> str:
        if self._recorder is None:
            return ""
        title, detail, payload = receipt
        return await self._recorder.record_on(
            connection,
            queue=QUEUE,
            user_id=viewer.id,
            title=title,
            detail=detail,
            payload=payload,
            subjects=subjects,
            object=object,
        )

    async def _told(
        self,
        connection: Connection,
        *,
        people: Iterable[str] = (),
        usernames: Iterable[str] = (),
        sites: Iterable[str] = (),
    ) -> Audience:
        told = EVERY_ADMIN
        for person_id in sorted(set(people)):
            told |= await bump_stamps_for_object(connection, ObjectType.PERSON, person_id)
        for site_id in sorted(
            await self._store.sites_of_on(
                connection, usernames=sorted(set(usernames)), named=sorted(set(sites))
            )
        ):
            told |= await bump_stamps_for_object(connection, ObjectType.SITE, site_id)
        return told

    @staticmethod
    def _subjects_of(applied: Applied, folder_id: str) -> list[Subject]:
        subjects: list[Subject] = [Subject(kind="folder", id=folder_id)]
        subjects += [Subject(kind="folder", id=one) for _, one in applied.written.namesakes]
        subjects += [Subject(kind="asset", id=one) for one, _ in applied.written.attributed]
        subjects += [Subject(kind="person", id=one) for _, one in applied.written.attributed]
        if applied.person_id:
            subjects.append(Subject(kind="person", id=applied.person_id))
        return subjects
