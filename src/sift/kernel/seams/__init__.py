# SPDX-License-Identifier: AGPL-3.0-or-later
"""The swap points: typed interfaces for the parts most likely to be replaced."""

from __future__ import annotations

from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Collection,
    Mapping,
    Sequence,
)
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from sift.kernel.access import AssetFilter, Viewer
from sift.kernel.attribution import FacesUnnamed, FolderFaces, FolderStamp, OddFilesOut
from sift.kernel.db import Connection, Params, Row
from sift.kernel.filed_showing_others import FiledShowingOthers, FilesAnswered
from sift.kernel.forgetting import RemovedFile
from sift.kernel.library_write import Placed, Room, Staged
from sift.kernel.records import SourceAnswer, SourceLink, Subject
from sift.kernel.vocabulary import SubjectKind
from sift.kernel.wire import PastThe, ProblemKind


@runtime_checkable
class DatabaseSeam(Protocol):
    """Where everything is stored; the single-writer transaction is SQLite's own, so not here."""

    async def connect(self) -> None: ...
    async def close(self) -> None: ...
    async def initialize_schema(self) -> None: ...
    async def schema_version(self, component: str) -> int: ...
    async def execute(self, sql: str, params: Params = ()) -> None: ...
    async def fetch_all(self, sql: str, params: Params = ()) -> list[Row]: ...
    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None: ...


@runtime_checkable
class SemanticSeam(Protocol):
    """Asking a model what words mean and which files look like that; None means cannot now."""

    async def neighbours(
        self, text: str, *, limit: int, asker: Viewer | None
    ) -> tuple[tuple[str, float], ...] | None: ...

    async def like_asset(
        self, asset_id: str, *, limit: int
    ) -> tuple[tuple[str, float], ...] | None: ...

    async def lookalikes(
        self, asset_id: str, *, limit: int, asker: Viewer | None
    ) -> tuple[tuple[str, float], ...]: ...

    async def describe_many(
        self, asset_ids: Sequence[str]
    ) -> Mapping[str, Sequence[float]] | None: ...

    async def can_answer(self) -> bool: ...


@runtime_checkable
class SettingsSeam(Protocol):
    """Reading a preference without importing its feature; reads only, fresh every call."""

    async def get_app(self, key: str) -> Any: ...
    async def get_user(self, user_id: str, key: str) -> Any: ...


@runtime_checkable
class SavedFilterSeam(Protocol):
    """A saved search as the viewer-scoped file constraints it compiles to, or None."""

    async def saved_filter(self, viewer: Viewer, saved_id: str) -> AssetFilter | None: ...
    async def past_the_most(self, viewer: Viewer, saved_id: str) -> tuple[str, PastThe, int] | None:
        """The name of a saved search past what a search may hold, which most it is past and that
        most: such a search finds nothing. None for any other."""
        ...


@runtime_checkable
class ForgetGoneSeam(Protocol):
    """A thing deleted, so a saved filter naming only gone things goes too; answers how many."""

    async def forget_gone(
        self,
        kind: SubjectKind,
        thing_id: str,
        *,
        name: str | None,
        by: Viewer,
        also: Sequence[str] = (),
    ) -> int: ...


class ReindexSeam(Protocol):
    """Telling the search index its text changed; `renamed` rebuilds everything, a last resort."""

    async def touched(self, asset_id: str) -> None: ...
    async def touched_many(self, asset_ids: Sequence[str]) -> None: ...
    async def index_now(self, asset_ids: Sequence[str]) -> None: ...
    async def queue_many(self, asset_ids: Sequence[str]) -> None: ...
    async def renamed(self) -> None: ...


@runtime_checkable
class StillSeam(Protocol):
    """Asking for a still of one moment of a video, without knowing what builds it."""

    async def wants_still(self, asset_id: str, at_ms: int) -> None: ...


@runtime_checkable
class RecognitionSeam(Protocol):
    """Handing a newly created person the faces held for their name; zero with recognition off."""

    async def claim_for(self, person_id: str, name: str) -> int: ...
    async def waiting_for(self, name: str) -> list[str]: ...
    async def held_for(self, person_id: str, name: str) -> int: ...
    async def held_packs(self, person_id: str, name: str) -> list[str]: ...
    async def released(self) -> None: ...
    async def linked(self, person_id: str) -> None: ...
    async def merged(self, person_id: str) -> None: ...


@runtime_checkable
class BoxPicturesSeam(Protocol):
    """A stash-box's pictures of a linked person, as bytes, so the face feature never sees a URL."""

    async def linked_people(self, *, with_picture_lists: bool = False) -> list[str]: ...
    async def pictures_of(
        self, person_id: str, master_key: bytes | None, *, most: int
    ) -> list[tuple[str, bytes]] | None: ...


@runtime_checkable
class CreatorPicturesSeam(Protocol):
    """Giving a creator's username a picture, fetched only when it has none; never raises."""

    async def keep(
        self,
        *,
        site: str,
        username: str,
        address: str | None,
        picture: Callable[[], Awaitable[bytes | None]],
    ) -> bool: ...


@runtime_checkable
class FaceEvidenceSeam(Protocol):
    """What the faces in a folder's files say, for a feature that reads folder names.

    `teach` and `unteach` run after the caller's transaction: they decode and must not hold it."""

    async def looking(self) -> bool: ...
    async def stamps(self) -> dict[str, FolderStamp]: ...
    async def faces_in(self, folder_id: str) -> FolderFaces: ...
    async def odd_files_out(
        self, viewer: Viewer, folder_ids: Sequence[str], *, limit: int, offset: int = 0
    ) -> dict[str, OddFilesOut]: ...
    async def name_group(self, connection: Connection, group_id: str, person_id: str) -> int: ...
    async def name_group_recording(
        self, connection: Connection, group_id: str, person_id: str
    ) -> list[str]: ...
    async def unname_faces(self, connection: Connection, track_ids: Sequence[str]) -> int: ...
    async def contradicting(self, person_id: str, asset_ids: Sequence[str]) -> set[str]: ...
    async def named_as(self, person_id: str, asset_ids: Sequence[str]) -> set[str]: ...
    async def teach(self, track_ids: Sequence[str], person_id: str) -> int: ...
    async def unteach(self, track_ids: Sequence[str], person_id: str) -> int: ...
    async def propose_group(
        self, group_id: str, person_id: str, *, folder_id: str, files: int, of: int
    ) -> bool: ...
    async def withdraw_proposals(self, folder_id: str, person_id: str) -> int: ...
    async def showing_others(self, viewer: Viewer) -> list[FiledShowingOthers]: ...
    async def take_off_showing_others(
        self, viewer: Viewer, person_id: str, asset_ids: Sequence[str]
    ) -> FilesAnswered: ...
    async def keep_showing_others(
        self, viewer: Viewer, person_id: str, asset_ids: Sequence[str]
    ) -> FilesAnswered: ...
    async def start_showing_others(
        self, viewer: Viewer, person_id: str, asset_ids: Sequence[str], *, keep: bool
    ) -> None: ...


@runtime_checkable
class FileFacesSeam(Protocol):
    """The faces naming somebody in a file, for the feature that puts people on files.

    `unname_on` and `name_again_on` run in the caller's write; the rest open their own after it."""

    async def named_in(self, asset_id: str) -> dict[str, int]: ...
    async def unname_on(
        self, connection: Connection, person_id: str, asset_ids: Sequence[str]
    ) -> FacesUnnamed: ...
    async def name_again_on(
        self,
        connection: Connection,
        person_id: str,
        kept: Sequence[Mapping[str, object]],
        *,
        claiming: Collection[str],
    ) -> tuple[int, int]: ...
    async def settled(self, asset_ids: Sequence[str]) -> None: ...
    async def pictures_back(self, person_id: str, starters: Sequence[str]) -> None: ...


@runtime_checkable
class DownloaderSeam(Protocol):
    """Fetches media from an address with an external tool, always a separate process."""

    def handles(self, url: str) -> bool: ...
    async def fetch(self, url: str, *, into: Path) -> list[Path]: ...


@runtime_checkable
class UrlImporter(Protocol):
    """The downloader as a feature that only hands it a link sees it."""

    async def submit_url(
        self, *, url: str, dest_folder_id: str | None, requested_by: str | None = None
    ) -> str: ...


@runtime_checkable
class FilingSeam(Protocol):
    """Filing a just-arrived file where its link was dropped; never raises for a gone target."""

    async def file_under(
        self, *, kind: str, target_id: str, asset_ids: Sequence[str], for_user: str
    ) -> int: ...


#: Room made on the disk holding a path for this many bytes, or None where nothing can help.
MakeRoom = Callable[[Path, int], Awaitable[Room | None]]


@runtime_checkable
class InferenceSeam(Protocol):
    """Turns an image or a phrase into an embedding vector; not built yet."""

    async def embed_image(self, path: Path) -> Sequence[float]: ...
    async def embed_text(self, text: str) -> Sequence[float]: ...


@runtime_checkable
class StorageSeam(Protocol):
    """Where an asset's bytes physically live; reads are streamed, since the files are videos."""

    async def exists(self, key: str) -> bool: ...
    async def size(self, key: str) -> int: ...
    async def delete(self, key: str) -> None: ...
    def open(self, key: str) -> AsyncIterator[bytes]: ...


@runtime_checkable
class LibraryWriteSeam(Protocol):
    """Putting a file Sift produced beside its source; nothing can overwrite."""

    async def writable_beside(
        self, asset_id: str, *, actor: Viewer, location_id: str | None = None
    ) -> str | None: ...
    async def name_taken_beside(
        self, asset_id: str, *, filename: str, actor: Viewer, location_id: str | None = None
    ) -> bool: ...
    async def stage_beside(
        self, asset_id: str, *, filename: str, actor: Viewer, location_id: str | None = None
    ) -> Staged: ...
    async def keep(self, staged: Staged) -> Placed: ...
    async def discard(self, staged: Staged) -> None: ...


@runtime_checkable
class DuplicatePairSeam(Protocol):
    """Saying in advance that two files are not a mistake, so nobody is asked about them."""

    async def mark_unrelated(self, first_asset_id: str, second_asset_id: str) -> None: ...


@runtime_checkable
class MetadataSourceSeam(Protocol):
    """The only door to an external stash-box, with its pacing; the box key is passed per call."""

    async def search(
        self, term: str, master_key: bytes | None, *, subject: Subject = Subject.PERSON
    ) -> list[SourceAnswer]: ...
    async def link(
        self,
        subject: Subject,
        local_id: str,
        box_id: str,
        remote_id: str,
        master_key: bytes | None,
    ) -> SourceLink | None: ...
    async def links_of(self, subject: Subject, local_id: str) -> list[SourceLink]: ...
    async def unlink(self, subject: Subject, local_id: str, box_id: str) -> bool: ...
    async def refresh(
        self, subject: Subject, local_id: str, box_id: str, master_key: bytes | None
    ) -> SourceLink | None: ...


@runtime_checkable
class PlaybackCacheSeam(Protocol):
    """Throwing away the transcoded pieces of a video that has ended."""

    def discard_asset(self, asset_id: str) -> int: ...


@runtime_checkable
class RemovedMembersSeam(Protocol):
    """Remembering files removed from Sift, so a scan leaves them out until brought back."""

    async def remember_removed(self, removed: Sequence[RemovedFile]) -> None: ...


@runtime_checkable
class DisagreementSeam(Protocol):
    """How many fields a linked stash-box disagrees with about one record; None is not nought."""

    async def disagreement_count(
        self, viewer: Viewer, subject: str, local_id: str
    ) -> int | None: ...

    async def disagreement_mark(
        self, viewer: Viewer, subject: str, local_id: str
    ) -> tuple[int | None, list[str]]: ...

    async def subjects_with_disagreements(
        self, viewer: Viewer, subject: str
    ) -> tuple[str, ...] | None: ...


@runtime_checkable
class PackSourceSeam(Protocol):
    """Lists and retrieves optional downloadable data packs; not built yet."""

    async def available(self) -> list[str]: ...
    async def fetch(self, pack_id: str, *, into: Path) -> Path: ...


@runtime_checkable
class PhotoSetSeam(Protocol):
    """Making a Photo Set of a gallery a Stash library kept."""

    async def make(self, asset_ids: Sequence[str], *, name: str) -> str | None: ...

    async def holding(self, asset_ids: Sequence[str]) -> str | None:
        """The set already holding every one of these pictures, where they are most of it."""
        ...


class Narrowed(Protocol):
    """The filter engine's answer: constraints, and whether they reach the end of the page."""

    @property
    def asset_filter(self) -> AssetFilter: ...

    @property
    def complete(self) -> bool: ...

    #: Filters whose value could not be read, so the screen can say why it is empty.
    @property
    def problems(self) -> Sequence[tuple[str, str, str, ProblemKind]]: ...

    #: The products the query's `left_out:` terms ask about.
    @property
    def left_out(self) -> Sequence[str]: ...


class FilterEngine(Protocol):
    """The one query language: raw query parameters in, viewer-scoped constraints out."""

    #: The most filters one search may carry.
    @property
    def most_filters(self) -> int: ...

    async def constrain(self, viewer: Viewer, raw: Mapping[str, str]) -> AssetFilter: ...

    def problems(self, raw: Mapping[str, str]) -> Sequence[tuple[str, str, str, ProblemKind]]:
        """What could not be read of these parameters, for an answer built on `constrain`."""
        ...

    async def narrow(
        self, viewer: Viewer, raw: Mapping[str, str], *, by_meaning: bool, need: int
    ) -> Narrowed:
        """The same, where a model may answer the words; `need` is the page's last row."""
        ...

    async def kept(self, viewer: Viewer, typed: Sequence[str]) -> list[str]:
        """Typed filter texts with each named thing as its id, so a rename does not break them."""
        ...

    async def shown(self, viewer: Viewer, typed: Sequence[str]) -> list[str]:
        """Kept filter texts as they read today, each id as its thing's current name."""
        ...


# `Staged`, `Placed` and `RemovedFile` are imported for signatures; this publishes interfaces.
__all__ = [
    "BoxPicturesSeam",
    "CreatorPicturesSeam",
    "DatabaseSeam",
    "DisagreementSeam",
    "DownloaderSeam",
    "DuplicatePairSeam",
    "FaceEvidenceSeam",
    "FileFacesSeam",
    "FilingSeam",
    "FilterEngine",
    "ForgetGoneSeam",
    "InferenceSeam",
    "LibraryWriteSeam",
    "MetadataSourceSeam",
    "Narrowed",
    "PackSourceSeam",
    "PhotoSetSeam",
    "PlaybackCacheSeam",
    "RecognitionSeam",
    "ReindexSeam",
    "RemovedMembersSeam",
    "SavedFilterSeam",
    "SemanticSeam",
    "SettingsSeam",
    "StillSeam",
    "StorageSeam",
    "UrlImporter",
]
