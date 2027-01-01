# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from sift.kernel.db import Row
from sift.kernel.ingress import Kind


class LocationStatus(StrEnum):
    PRESENT = "present"
    MISSING = "missing"


class DerivativeKind(StrEnum):
    THUMB = "thumb"
    PREVIEW = "preview"
    SPRITE = "sprite"
    RENDITION = "rendition"

    REMUX = "remux"


PICTURE_KINDS = frozenset({DerivativeKind.THUMB, DerivativeKind.PREVIEW, DerivativeKind.SPRITE})

RECIPE_VERSIONS: Mapping[DerivativeKind, int] = {
    DerivativeKind.THUMB: 1,
    DerivativeKind.PREVIEW: 1,
    DerivativeKind.SPRITE: 1,
    DerivativeKind.RENDITION: 1,
    DerivativeKind.REMUX: 1,
}

_MADE_FOR: Mapping[DerivativeKind, str] = {
    DerivativeKind.PREVIEW: "(a.media_type <> 'image')",
    DerivativeKind.SPRITE: "(a.media_type <> 'image' AND COALESCE(a.duration_ms, 0) > 0)",
}

_EVERY_READ_FILE = "(1 = 1)"


def made_for(kind: DerivativeKind, *, media_type: str, duration_ms: int | None) -> bool:
    if kind is DerivativeKind.PREVIEW:
        return media_type != Kind.IMAGE
    if kind is DerivativeKind.SPRITE:
        return media_type != Kind.IMAGE and (duration_ms or 0) > 0
    return True


def _made_for_sql(kind: DerivativeKind) -> str:
    return _MADE_FOR.get(kind, _EVERY_READ_FILE)


HDR_TRANSFERS = frozenset({"smpte2084", "arib-std-b67"})


@dataclass(frozen=True, slots=True)
class Asset:
    id: str
    identity: str
    media_type: str
    mime: str | None
    width: int | None
    height: int | None
    duration_ms: int | None
    fps: float | None
    size_bytes: int | None
    container: str | None
    vcodec: str | None
    acodec: str | None
    bit_depth: int | None
    phash: str | None
    videohash: str | None
    original_filename: str | None
    added_at: int
    probed_at: int | None
    interleave_gap: int | None = None

    oshash: str | None = None

    color_transfer: str | None = None

    video_phash: str | None = None

    title: str | None = None

    download_url: str | None = None

    release_date: str | None = None

    details: str | None = None

    production_date: str | None = None

    site_code: str | None = None

    music: str | None = None
    identity_version: int = 0
    whole_digest: str | None = None
    video_duration_ms: int | None = None
    fingerprint_version: int | None = None
    classified_version: int = 0
    still_at_ms: int | None = None
    turn_apart: bool | None = None

    @property
    def is_hdr(self) -> bool:
        return (self.color_transfer or "").lower() in HDR_TRANSFERS


@dataclass(frozen=True, slots=True)
class Location:
    id: str
    asset_id: str
    root_id: str
    folder_id: str | None
    rel_path: str
    filename: str
    size_bytes: int | None
    mtime: int | None
    status: LocationStatus
    first_seen_at: int
    last_seen_at: int
    archive_rel_path: str | None = None
    member_path: str | None = None

    @property
    def inside_an_archive(self) -> bool:
        return self.archive_rel_path is not None and self.member_path is not None


@dataclass(frozen=True, slots=True)
class Carrier:
    kind: str
    key: str | None
    root_id: str | None
    rel_path: str | None
    asset_id: str


@dataclass(frozen=True, slots=True)
class Derivative:
    id: str
    asset_id: str
    kind: DerivativeKind
    rel_cache_path: str
    params: str
    size_bytes: int | None
    created_at: int

    content_hash: str | None = None


class VerdictProduct(StrEnum):
    PROBE = "probe"
    THUMBNAILS = "thumbnails"
    PREVIEWS = "previews"
    SPRITES = "sprites"
    FINGERPRINTS = "fingerprints"
    FACES = "faces"
    MEANING = "meaning"
    WATERMARKS = "watermarks"
    IDENTITY = "identity"


_PICTURE_VERDICTS: dict[DerivativeKind, VerdictProduct] = {
    DerivativeKind.THUMB: VerdictProduct.THUMBNAILS,
    DerivativeKind.PREVIEW: VerdictProduct.PREVIEWS,
    DerivativeKind.SPRITE: VerdictProduct.SPRITES,
}


def picture_verdict(kind: DerivativeKind) -> VerdictProduct:
    return _PICTURE_VERDICTS[kind]


@dataclass(frozen=True, slots=True)
class Verdict:
    asset_id: str
    product: str
    code: str
    reason: str
    transient: bool
    at: int


def _verdict_from_row(row: Row) -> Verdict:
    return Verdict(
        asset_id=str(row["asset_id"]),
        product=str(row["product"]),
        code=str(row["code"]),
        reason=str(row["reason"]),
        transient=bool(row["transient"]),
        at=int(row["at"]),
    )


@dataclass(frozen=True, slots=True)
class Within:
    condition: str
    params: tuple[Any, ...] = ()


class Reach(StrEnum):
    GONE = "gone"
    REFUSED = "refused"
    UNREAD = "unread"
    TRIED = "tried"
    OPEN = "open"


PageKey = tuple[int, str]


@dataclass(frozen=True, slots=True)
class LibraryPage:
    ids: list[str]
    last: PageKey | None


@dataclass(frozen=True, slots=True)
class Lack:
    condition: str
    params: tuple[Any, ...] = ()
    product: str | None = None
    within: Within | None = None


PROBE_VERSION = 3

PROBE_VERSION_NOT_A_JPEG = 2


@dataclass(frozen=True, slots=True)
class ProbeKeep:
    body: bytes

    tool: str

    version: int = PROBE_VERSION


@dataclass(frozen=True, slots=True)
class Ingested:
    asset: Asset
    location: Location
    asset_is_new: bool


def _flag_or_none(row: Row, key: str) -> bool | None:
    value = row[key] if key in row.keys() else None  # noqa: SIM118
    return None if value is None else bool(value)


def asset_from_row(row: Row) -> Asset:
    return Asset(
        id=row["id"],
        identity=row["identity"],
        media_type=row["media_type"],
        mime=row["mime"],
        width=row["width"],
        height=row["height"],
        duration_ms=row["duration_ms"],
        fps=row["fps"],
        size_bytes=row["size_bytes"],
        container=row["container"],
        vcodec=row["vcodec"],
        acodec=row["acodec"],
        bit_depth=row["bit_depth"],
        phash=row["phash"],
        videohash=row["videohash"],
        original_filename=row["original_filename"],
        added_at=row["added_at"],
        probed_at=row["probed_at"],
        interleave_gap=row["interleave_gap"],
        oshash=row["oshash"],
        video_phash=row["video_phash"],
        color_transfer=row["color_transfer"],
        title=row["title"],
        download_url=row["download_url"],
        release_date=row["release_date"],
        details=row["details"],
        production_date=row["production_date"],
        site_code=row["site_code"],
        music=row["music"],
        identity_version=row["identity_version"],
        whole_digest=row["whole_digest"],
        video_duration_ms=row["video_duration_ms"],
        fingerprint_version=row["fingerprint_version"],
        classified_version=row["classified_version"],
        still_at_ms=row["still_at_ms"],
        turn_apart=_flag_or_none(row, "turn_apart"),
    )


def location_from_row(row: Row) -> Location:
    return Location(
        id=row["id"],
        asset_id=row["asset_id"],
        root_id=row["root_id"],
        folder_id=row["folder_id"],
        rel_path=row["rel_path"],
        filename=row["filename"],
        size_bytes=row["size_bytes"],
        mtime=row["mtime"],
        status=LocationStatus(row["status"]),
        first_seen_at=row["first_seen_at"],
        last_seen_at=row["last_seen_at"],
        archive_rel_path=row["archive_rel_path"],
        member_path=row["member_path"],
    )


def derivative_from_row(row: Row) -> Derivative:
    return Derivative(
        id=row["id"],
        asset_id=row["asset_id"],
        kind=DerivativeKind(row["kind"]),
        rel_cache_path=row["rel_cache_path"],
        params=row["params"],
        size_bytes=row["size_bytes"],
        created_at=row["created_at"],
        content_hash=row["content_hash"],
    )


_DELETE_ASSET = "DELETE FROM assets WHERE id = ? RETURNING id"


@dataclass(frozen=True, slots=True)
class Lacking:
    each: tuple[int, ...]
    files: int
    lengths: Mapping[int, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class FolderMedia:
    still_ids: list[str]
    moving: int
