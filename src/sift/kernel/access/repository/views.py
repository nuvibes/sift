# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from sift.kernel.access.viewer import ConcealerType, Effect, ObjectType, Viewer
from sift.kernel.content import (
    Asset,
    DerivativeKind,
    asset_from_row,
)
from sift.kernel.cover_frame import CoverFrame, frame_of
from sift.kernel.db import Row
from sift.kernel.serving import art_carries, art_version


def _is_object_id(value: object) -> bool:
    return isinstance(value, str) and value != ""


class AccessError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Grant:
    id: str
    object_type: ObjectType
    object_id: str | None
    subject_user_id: str
    effect: Effect
    created_at: int


@dataclass(frozen=True, slots=True)
class GrantMark:
    shared: bool
    restricted: bool
    shared_here: bool = False
    restricted_here: bool = False
    guests_off: bool = False


@dataclass(frozen=True, slots=True)
class GrantSource:
    subject_user_id: str
    username: str
    effect: Effect
    source_type: ObjectType
    source_id: str | None
    source_name: str | None


@dataclass(frozen=True, slots=True)
class VaultSource:
    source_type: ConcealerType
    source_id: str | None
    source_name: str | None
    here: bool


@dataclass(frozen=True, slots=True)
class Memberships:
    people: Mapping[str, int]
    sites: Mapping[str, int]
    collections: Mapping[str, int]
    photo_sets: Mapping[str, int]
    tags: Mapping[str, int]
    songs: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class Actionable:
    allowed: tuple[str, ...]
    concealed: tuple[str, ...]
    refused: tuple[str, ...]
    hidden: tuple[str, ...] = ()

    @property
    def skipped(self) -> int:
        return len(self.concealed) + len(self.refused)


@dataclass(frozen=True, slots=True)
class PhotoSetView:
    id: str
    name: str
    cover_asset_id: str | None
    cover_upload_id: str | None
    cover_at_ms: int | None
    vault: bool
    created_at: int
    item_count: int
    size_bytes: int = 0
    origin: str = "manual"
    origin_url: str | None = None
    folder_id: str | None = None
    notes: str | None = None
    favorite: bool = False
    rating: int | None = None
    pinned: bool = False
    cover_frame: CoverFrame | None = None
    locked: bool = False


@dataclass(frozen=True, slots=True)
class SongView:
    id: str
    name: str
    cover_asset_id: str | None
    cover_upload_id: str | None
    cover_at_ms: int | None
    created_at: int
    item_count: int
    size_bytes: int = 0
    recording_id: str | None = None
    notes: str | None = None
    favorite: bool = False
    rating: int | None = None
    pinned: bool = False
    cover_frame: CoverFrame | None = None
    locked: bool = False
    vault: bool = False
    artists: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class LoopTag:
    id: str
    name: str


_SAME_LENGTH_MS = 250


@dataclass(frozen=True, slots=True)
class LoopView:
    id: str
    asset_id: str
    name: str | None
    start_ms: int
    end_ms: int
    created_at: int
    created_by: str | None
    media_type: str
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    favorite: bool = False
    rating: int | None = None
    pinned: bool = False
    views: int = 0
    o_count: int = 0
    hidden: bool = False
    hidden_here: bool = False
    unreachable: bool = False
    own_tags: tuple[LoopTag, ...] = ()
    concealed: bool = False
    has_thumb: bool = False
    has_preview: bool = False
    has_still: bool = False
    original_filename: str | None = None
    art_version: str | None = None

    @property
    def length_ms(self) -> int:
        return self.end_ms - self.start_ms

    @property
    def whole(self) -> bool:
        if not self.duration_ms or self.duration_ms <= 0:
            return False
        return (
            self.start_ms <= _SAME_LENGTH_MS and self.end_ms >= self.duration_ms - _SAME_LENGTH_MS
        )


@dataclass(frozen=True, slots=True)
class PhotoSetPage:
    items: list[PhotoSetView]
    total: int


@dataclass(frozen=True, slots=True)
class SongPage:
    items: list[SongView]
    total: int


@dataclass(frozen=True, slots=True)
class LoopPage:
    items: list[LoopView]
    total: int


@dataclass(frozen=True, slots=True)
class FacetCount:
    value: str
    count: int
    label: str | None = None


@dataclass(frozen=True, slots=True)
class Enrichment:
    via: str
    name: str | None = None
    box: str | None = None


@dataclass(frozen=True, slots=True)
class Folder:
    id: str
    root_id: str
    parent_id: str | None
    rel_path: str
    name: str
    vault: bool
    concealed: bool


@dataclass(frozen=True, slots=True)
class FolderContents:
    files: int
    bytes: int
    folders: int
    copies_on_disk: int | None = None


@dataclass(frozen=True, slots=True)
class FolderFacts:
    folder_id: str
    files: int
    bytes: int
    newest_at: int | None = None


@dataclass(frozen=True, slots=True)
class AssetView:
    asset: Asset
    concealed: bool
    has_thumb: bool = False
    has_preview: bool = False
    picture_verdict: str | None = None
    picture_verdict_code: str | None = None
    concealed_here: bool = False
    unreachable: bool = False
    pinned: bool = False

    art_version: str | None = None


@dataclass(frozen=True, slots=True)
class ServedDerivative:
    path: Path
    version: str | None
    concealed: bool


@dataclass(frozen=True, slots=True)
class AssetPage:
    items: list[AssetView]
    total: int
    total_bytes: int = 0
    shuffle_width: int | None = None


@dataclass(frozen=True, slots=True)
class PeoplePage:
    items: list[PersonSuggestion]
    total: int


@dataclass(frozen=True, slots=True)
class TagPage:
    items: list[TagSuggestion]
    total: int


@dataclass(frozen=True, slots=True)
class CollectionPage:
    items: list[CollectionView]
    total: int


@dataclass(frozen=True, slots=True)
class SitePage:
    items: list[SiteSuggestion]
    total: int


@dataclass(frozen=True, slots=True)
class PersonSuggestion:
    id: str
    name: str
    vault: bool
    asset_count: int
    size_bytes: int = 0
    cover_asset_id: str | None = None
    cover_upload_id: str | None = None
    cover_at_ms: int | None = None
    cover_frame: CoverFrame | None = None
    cover_track_id: str | None = None
    favorite: bool = False
    rating: int | None = None
    pinned: bool = False
    pmv_creator: bool = False
    keep_local: bool = False
    keep_from_swaps: bool = False
    matched_as: str | None = None
    locked: bool = False


@dataclass(frozen=True, slots=True)
class ShownCover:
    id: str
    cover_asset_id: str | None = None
    cover_upload_id: str | None = None
    cover_at_ms: int | None = None
    cover_frame: CoverFrame | None = None


def _shown_cover(row: Row) -> ShownCover:
    return ShownCover(
        id=row["id"],
        cover_asset_id=row["cover_asset_id"],
        cover_upload_id=row["cover_upload_id"],
        cover_at_ms=row["cover_at_ms"],
        cover_frame=_frame(row),
    )


@dataclass(frozen=True, slots=True)
class UsernameSuggestion:
    id: str
    name: str
    asset_count: int
    size_bytes: int = 0
    display_name: str | None = None
    url: str | None = None
    site_id: str | None = None
    site_name: str | None = None
    person_id: str | None = None
    person_name: str | None = None
    name_candidates: int = 0


@dataclass(frozen=True, slots=True)
class UsernamePage:
    items: list[UsernameSuggestion]
    total: int


@dataclass(frozen=True, slots=True)
class SiteSuggestion:
    id: str
    name: str
    asset_count: int
    size_bytes: int = 0
    site_url: str | None = None
    notes: str | None = None
    cover_asset_id: str | None = None
    cover_upload_id: str | None = None
    cover_at_ms: int | None = None
    cover_frame: CoverFrame | None = None
    favorite: bool = False
    rating: int | None = None
    pinned: bool = False
    vault: bool = False
    matched_as: str | None = None
    keep_local: bool = False
    keep_from_swaps: bool = False
    locked: bool = False


@dataclass(frozen=True, slots=True)
class AliasMatch:
    term: str
    person_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TagSuggestion:
    id: str
    name: str
    asset_count: int
    size_bytes: int = 0
    cover_asset_id: str | None = None
    cover_upload_id: str | None = None
    cover_at_ms: int | None = None
    cover_frame: CoverFrame | None = None
    vault: bool = False
    matched_as: str | None = None
    favorite: bool = False
    rating: int | None = None
    pinned: bool = False
    keep_local: bool = False
    keep_from_swaps: bool = False
    locked: bool = False
    parent_id: str | None = None
    parent_name: str | None = None


@dataclass(frozen=True, slots=True)
class CollectionView:
    id: str
    name: str
    cover_asset_id: str | None
    cover_upload_id: str | None
    cover_at_ms: int | None
    vault: bool
    owner_id: str | None
    created_at: int
    item_count: int
    size_bytes: int = 0
    favorite: bool = False
    rating: int | None = None
    pinned: bool = False
    cover_frame: CoverFrame | None = None
    locked: bool = False
    guest_owner: str | None = None


def _frame(row: Row) -> CoverFrame | None:
    return frame_of(
        row["cover_frame"],
        asset_id=row["cover_asset_id"],
        at_ms=row["cover_at_ms"],
        upload_id=row["cover_upload_id"],
    )


def _suggested(row: Row) -> PersonSuggestion:
    return PersonSuggestion(
        id=row["id"],
        name=row["name"],
        vault=bool(row["vault"]),
        asset_count=int(row["asset_count"]),
        size_bytes=int(row["size_bytes"]),
        cover_asset_id=row["cover_asset_id"],
        cover_upload_id=row["cover_upload_id"],
        cover_at_ms=row["cover_at_ms"],
        cover_frame=_frame(row),
        cover_track_id=row["cover_track_id"],
        favorite=bool(row["favorite"]),
        pinned=bool(row["pinned"]),
        pmv_creator=bool(row["pmv_creator"]),
        rating=None if row["rating"] is None else int(row["rating"]),
        keep_local=bool(row["keep_local"]),
        keep_from_swaps=bool(row["keep_from_swaps"]),
        matched_as=row["matched_alias"] or row["matched_username"] or None,
        locked=bool(row["locked"]),
    )


def _username_from_row(row: Row) -> UsernameSuggestion:
    return UsernameSuggestion(
        id=str(row["id"]),
        name=str(row["name"]),
        asset_count=int(row["asset_count"]),
        size_bytes=int(row["size_bytes"]),
        display_name=row["display_name"],
        url=row["url"],
        site_id=row["site_id"],
        site_name=row["site_name"],
        person_id=row["person_id"],
        person_name=row["person_name"],
        name_candidates=int(row["name_candidates"]),
    )


def _like_prefix(prefix: str) -> str:
    escaped = _like_literal(prefix)
    return f"{escaped}%"


def _like_literal(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _like_anywhere(term: str) -> str:
    return f"%{_like_literal(term)}%"


def _optional_text(row: Row, name: str) -> str | None:
    try:
        value = row[name]
    except (IndexError, KeyError):
        return None
    return None if value is None else str(value)


def _asset_view(row: Row, viewer: Viewer) -> AssetView:
    return AssetView(
        asset_from_row(row),
        bool(row["concealed"]),
        has_thumb=bool(row["has_thumb"]),
        has_preview=art_carries(row["art_marks"], DerivativeKind.PREVIEW.value),
        picture_verdict=_optional_text(row, "picture_verdict"),
        picture_verdict_code=_optional_text(row, "picture_verdict_code"),
        unreachable=bool(row["unreachable"]),
        art_version=art_version(row["art_marks"], viewer.cache_stamp),
        concealed_here=bool(row["concealed_here"]),
        pinned=bool(row["pinned"]),
    )


def _grant_from_row(row: Row) -> Grant:
    return Grant(
        id=row["id"],
        object_type=ObjectType(str(row["object_type"])),
        object_id=row["object_id"],
        subject_user_id=row["subject_user_id"],
        effect=Effect(row["effect"]),
        created_at=row["created_at"],
    )


def _photo_set_from_row(row: Row) -> PhotoSetView:
    return PhotoSetView(
        id=str(row["id"]),
        name=str(row["name"]),
        cover_asset_id=row["cover_asset_id"],
        cover_upload_id=row["cover_upload_id"],
        cover_at_ms=row["cover_at_ms"],
        cover_frame=_frame(row),
        vault=bool(row["vault"]),
        created_at=int(row["created_at"]),
        item_count=int(row["item_count"]),
        size_bytes=int(row["size_bytes"]),
        origin=str(row["origin"]),
        origin_url=row["origin_url"],
        folder_id=row["folder_id"],
        notes=row["notes"],
        favorite=bool(row["favorite"]),
        pinned=bool(row["pinned"]),
        rating=None if row["rating"] is None else int(row["rating"]),
        locked=bool(row["locked"]),
    )


def _song_from_row(row: Row) -> SongView:
    return SongView(
        id=str(row["id"]),
        name=str(row["name"]),
        cover_asset_id=row["cover_asset_id"],
        cover_upload_id=row["cover_upload_id"],
        cover_at_ms=row["cover_at_ms"],
        cover_frame=_frame(row),
        created_at=int(row["created_at"]),
        item_count=int(row["item_count"]),
        size_bytes=int(row["size_bytes"]),
        recording_id=row["recording_id"],
        notes=row["notes"],
        favorite=bool(row["favorite"]),
        pinned=bool(row["pinned"]),
        rating=None if row["rating"] is None else int(row["rating"]),
        locked=bool(row["locked"]),
        vault=bool(row["vault"]),
        artists=_credits(row["artists"]),
    )


def _credits(packed: str | None) -> tuple[tuple[str, str], ...]:
    if not packed:
        return ()
    return tuple((str(one[0]), str(one[1])) for one in json.loads(packed))


_BETWEEN_TAGS = "\x1f"
_BETWEEN_FIELDS = "\x1e"


def _loop_tags(packed: str | None) -> tuple[LoopTag, ...]:
    if not packed:
        return ()
    found = []
    for entry in packed.split(_BETWEEN_TAGS):
        tag_id, _, name = entry.partition(_BETWEEN_FIELDS)
        found.append(LoopTag(id=tag_id, name=name))
    return tuple(found)


def _loop_from_row(row: Row, viewer: Viewer) -> LoopView:
    return LoopView(
        id=str(row["id"]),
        asset_id=str(row["asset_id"]),
        name=row["name"],
        start_ms=int(row["start_ms"]),
        end_ms=int(row["end_ms"]),
        created_at=int(row["created_at"]),
        created_by=row["created_by"],
        media_type=str(row["media_type"]),
        width=row["width"],
        height=row["height"],
        duration_ms=row["duration_ms"],
        favorite=bool(row["favorite"]),
        rating=None if row["rating"] is None else int(row["rating"]),
        pinned=bool(row["pinned"]),
        views=int(row["view_count"]),
        o_count=int(row["o_count"]),
        hidden=bool(row["vault_hidden"]),
        hidden_here=bool(row["concealed_here"]),
        unreachable=bool(row["unreachable"]),
        concealed=not bool(row["showable"]),
        has_thumb=bool(row["has_thumb"]),
        has_preview=art_carries(row["art_marks"], DerivativeKind.PREVIEW.value),
        has_still=bool(row["has_still"]),
        original_filename=row["original_filename"],
        own_tags=_loop_tags(row["own_tags"]),
        art_version=art_version(row["art_marks"], viewer.cache_stamp),
    )


def _collection_from_row(row: Row) -> CollectionView:
    return CollectionView(
        id=row["id"],
        name=row["name"],
        cover_asset_id=row["cover_asset_id"],
        cover_upload_id=row["cover_upload_id"],
        cover_at_ms=row["cover_at_ms"],
        cover_frame=_frame(row),
        vault=bool(row["vault"]),
        owner_id=row["owner_id"],
        created_at=int(row["created_at"]),
        item_count=int(row["item_count"]),
        size_bytes=int(row["size_bytes"]),
        favorite=bool(row["favorite"]),
        pinned=bool(row["pinned"]),
        rating=None if row["rating"] is None else int(row["rating"]),
        locked=bool(row["locked"]),
        guest_owner=row["guest_owner"],
    )


def _tag_from_row(row: Row) -> TagSuggestion:
    return TagSuggestion(
        id=row["id"],
        name=row["name"],
        vault=bool(row["vault"]),
        asset_count=int(row["asset_count"]),
        size_bytes=int(row["size_bytes"]),
        cover_asset_id=row["cover_asset_id"],
        cover_upload_id=row["cover_upload_id"],
        cover_at_ms=row["cover_at_ms"],
        cover_frame=_frame(row),
        favorite=bool(row["favorite"]),
        pinned=bool(row["pinned"]),
        rating=None if row["rating"] is None else int(row["rating"]),
        keep_local=bool(row["keep_local"]),
        keep_from_swaps=bool(row["keep_from_swaps"]),
        matched_as=row["matched_alias"] or None,
        locked=bool(row["locked"]),
        parent_id=row["parent_id"] if row["parent_name"] is not None else None,
        parent_name=row["parent_name"],
    )


def _site_from_row(row: Row) -> SiteSuggestion:
    return SiteSuggestion(
        id=row["id"],
        name=row["name"],
        asset_count=int(row["asset_count"]),
        size_bytes=int(row["size_bytes"]),
        site_url=row["site_url"],
        notes=row["notes"],
        cover_asset_id=row["cover_asset_id"],
        cover_upload_id=row["cover_upload_id"],
        cover_at_ms=row["cover_at_ms"],
        cover_frame=_frame(row),
        favorite=bool(row["favorite"]),
        pinned=bool(row["pinned"]),
        rating=None if row["rating"] is None else int(row["rating"]),
        vault=bool(row["vault"]),
        keep_local=bool(row["keep_local"]),
        keep_from_swaps=bool(row["keep_from_swaps"]),
        matched_as=row["matched_alias"] or None,
        locked=bool(row["locked"]),
    )


def _folder_from_row(row: Row) -> Folder:
    return Folder(
        id=row["id"],
        root_id=row["root_id"],
        parent_id=row["parent_id"],
        rel_path=row["rel_path"],
        name=row["name"],
        vault=bool(row["vault"]),
        concealed=bool(row["concealed"]),
    )
