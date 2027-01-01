# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol

from sift.kernel.db import Row
from sift.kernel.sampling import FACE_SAMPLING_VERSION
from sift.slices.faces import recognize
from sift.slices.faces.models import (
    AskedBy,
    Attribution,
    Box,
    NamedBy,
    Origin,
    Reference,
    ScanStatus,
    Vector,
)
from sift.slices.faces.tuning import QUALITY_VERSION

_RETIRE_STARTERS = (
    "UPDATE face_references SET retired_at = ? "
    "WHERE person_id = ? AND origin = 'seed' AND retired_at IS NULL"
)


SOURCE_STASH_BOX = "stash_box"

PRODUCT = "faces"


NAMES_THE_FILE: tuple[Attribution, ...] = (Attribution.CONFIRMED, Attribution.MATCHED)


_NAMES_THE_FILE = tuple(one.value for one in NAMES_THE_FILE)


_GIVERS = frozenset(one.value for one in NamedBy)


def now_ms() -> int:
    return int(time.time() * 1000)


class Stamp(Enum):
    NOW = "now"


@dataclass(frozen=True, slots=True)
class StoredTrack:
    id: str
    asset_id: str
    started_ms: int
    ended_ms: int
    seen_in: int
    quality: float
    person_id: str | None
    confidence: float | None
    attribution: Attribution | None
    pile_id: str | None
    attributed_at: int | None = None
    named_by: NamedBy | None = None


@dataclass(frozen=True, slots=True)
class PersonFace:
    track_id: str
    asset_id: str
    attribution: Attribution | None
    confidence: float | None


@dataclass(frozen=True, slots=True)
class Standing:
    track_id: str
    person_id: str | None
    attribution: Attribution | None
    asked_by: AskedBy | None
    vector: Vector
    named_by: NamedBy | None = None
    confidence: float | None = None
    started_ms: int = 0
    ended_ms: int = 0


@dataclass(frozen=True, slots=True)
class Asked:
    track_id: str
    asset_id: str
    person_id: str
    confidence: float | None
    vector: Vector
    asked_by: AskedBy


@dataclass(frozen=True, slots=True)
class Undescribed:
    removed: int
    staying: int


@dataclass(frozen=True, slots=True)
class SetAside:
    track_id: str
    person_id: str
    asset_id: str
    picture_gone: bool


@dataclass(frozen=True, slots=True)
class SiftNamed:
    track_ids: list[str]
    asset_ids: list[str]
    people: list[str]
    confidence: list[float | None]
    with_group: list[bool]
    middles: list[bytes | None]
    vectors: Any


@dataclass(frozen=True, slots=True)
class Ruling:
    track_id: str
    was_person: str | None
    was: Attribution | None
    person_id: str | None
    attribution: Attribution | None
    confidence: float | None
    asked_by: AskedBy | None = None
    named_by: NamedBy | None = None


def _asker(
    asked_by: AskedBy | None, person_id: str | None, attribution: Attribution | None
) -> str | None:
    if asked_by is None or person_id is None or attribution is not Attribution.SUGGESTED:
        return None
    return asked_by.value


def _giver(
    named_by: NamedBy | None, person_id: str | None, attribution: Attribution | None
) -> str | None:
    if person_id is None or attribution not in NAMES_THE_FILE:
        return None
    if attribution is Attribution.CONFIRMED:
        return NamedBy.PERSON.value
    return (named_by or NamedBy.SIFT).value


def named_by_of(stored: object) -> NamedBy | None:
    return NamedBy(stored) if isinstance(stored, str) and stored in _GIVERS else None


@dataclass(frozen=True, slots=True)
class FiledOff:
    asset_id: str
    source: str
    decided_at: int | None
    box_id: str | None = None


class Ranked(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def quality(self) -> float: ...


def clearest[F: Ranked](faces: Iterable[F]) -> F:
    return min(faces, key=lambda face: (-face.quality, face.id))


@dataclass(frozen=True, slots=True)
class _Moment:
    id: str
    quality: float
    timestamp_ms: int
    frontality: float | None = None


@dataclass(frozen=True, slots=True)
class StoredFace:
    id: str
    track_id: str
    timestamp_ms: int
    crop_path: str
    vector: Vector
    quality: float
    box: Box
    pixels: int | None = None
    frontality: float | None = None

    def turned(self, line: float) -> bool:
        return self.frontality is not None and self.frontality < line


@dataclass(frozen=True, slots=True)
class Remeasured:
    id: str
    previous: bytes
    embedding: bytes
    strength: float


_STAMP_PILE = """
UPDATE face_piles
   SET recognizer = (
       SELECT CASE WHEN COUNT(DISTINCT s.recognizer) = 1 THEN MIN(s.recognizer) END
         FROM face_tracks AS t
         JOIN face_scans AS s ON s.asset_id = t.asset_id
        WHERE t.pile_id = face_piles.id)
 WHERE id = ?
"""


@dataclass(frozen=True, slots=True)
class Scan:
    asset_id: str
    status: ScanStatus
    depth: str
    coverage: float
    frames_sampled: int
    track_count: int
    identified_count: int
    detector: str
    recognizer: str
    settings_digest: str
    scanned_at: int
    reached_ms: int | None = None
    refused_small: int | None = None
    refused_closer: int | None = None
    cut_short: bool | None = None
    refused_largest: int | None = None
    refused_blurred: int | None = None
    refused_turned: int | None = None
    refused_edge: int | None = None


@dataclass(frozen=True, slots=True)
class PassRecord:
    status: ScanStatus
    depth: str
    coverage: float
    frames_sampled: int
    detector: str
    recognizer: str
    settings_digest: str
    settings_shape: str = ""
    settings_density: float = 0.0
    reached_ms: int | None = None
    refused_small: int | None = None
    refused_closer: int | None = None
    cut_short: bool | None = None
    refused_largest: int | None = None
    refused_blurred: int | None = None
    refused_turned: int | None = None
    refused_edge: int | None = None


_PILES_PER_READ = 900


@dataclass(frozen=True, slots=True)
class PileProposal:
    pile_id: str
    person_id: str
    reason: str
    folder_id: str
    files: int
    of_files: int


def _scan_row(asset_id: str, record: PassRecord, tracks: int, stamp: int) -> tuple[object, ...]:
    return (
        asset_id,
        record.status.value,
        record.depth,
        record.coverage,
        record.frames_sampled,
        tracks,
        0,
        record.detector,
        record.recognizer,
        record.settings_digest,
        record.settings_shape,
        record.settings_density,
        QUALITY_VERSION,
        FACE_SAMPLING_VERSION,
        stamp,
        record.reached_ms,
        record.refused_small,
        record.refused_closer,
        None if record.cut_short is None else int(record.cut_short),
        record.refused_largest,
        record.refused_blurred,
        record.refused_turned,
        record.refused_edge,
    )


def _scan(row: Row) -> Scan:
    return Scan(
        asset_id=str(row["asset_id"]),
        status=ScanStatus(str(row["status"])),
        depth=str(row["depth"]),
        coverage=float(row["coverage"]),
        frames_sampled=int(row["frames_sampled"]),
        track_count=int(row["track_count"]),
        identified_count=int(row["identified_count"]),
        detector=str(row["detector"]),
        recognizer=str(row["recognizer"]),
        settings_digest=str(row["settings_digest"]),
        scanned_at=int(row["scanned_at"]),
        reached_ms=None if row["reached_ms"] is None else int(row["reached_ms"]),
        refused_small=None if row["refused_small"] is None else int(row["refused_small"]),
        refused_closer=None if row["refused_closer"] is None else int(row["refused_closer"]),
        cut_short=None if row["cut_short"] is None else bool(row["cut_short"]),
        refused_largest=_count(row["refused_largest"]),
        refused_blurred=_count(row["refused_blurred"]),
        refused_turned=_count(row["refused_turned"]),
        refused_edge=_count(row["refused_edge"]),
    )


def _count(value: object) -> int | None:
    return None if value is None else int(str(value))


def _track(row: Row) -> StoredTrack:
    attribution = row["attribution"]
    return StoredTrack(
        id=str(row["id"]),
        asset_id=str(row["asset_id"]),
        started_ms=int(row["started_ms"]),
        ended_ms=int(row["ended_ms"]),
        seen_in=int(row["seen_in"]),
        quality=float(row["quality"]),
        person_id=str(row["person_id"]) if row["person_id"] else None,
        confidence=float(row["confidence"]) if row["confidence"] is not None else None,
        attribution=Attribution(str(attribution)) if attribution else None,
        pile_id=str(row["pile_id"]) if row["pile_id"] else None,
        attributed_at=_count(row["attributed_at"]),
        named_by=named_by_of(row["named_by"]),
    )


def _face(row: Row) -> StoredFace:
    return StoredFace(
        id=str(row["id"]),
        track_id=str(row["track_id"]),
        timestamp_ms=int(row["timestamp_ms"]),
        crop_path=str(row["crop_path"]),
        vector=recognize.unpack(bytes(row["embedding"])),
        quality=float(row["quality"]),
        box=Box(
            x=int(row["box_x"]),
            y=int(row["box_y"]),
            width=int(row["box_w"]),
            height=int(row["box_h"]),
        ),
        pixels=None if row["pixels"] is None else int(row["pixels"]),
        frontality=None if row["frontality"] is None else float(row["frontality"]),
    )


def _reference(row: Row) -> Reference:
    return Reference(
        id=str(row["id"]),
        person_id=str(row["person_id"]),
        vector=recognize.unpack(bytes(row["embedding"])),
        quality=float(row["quality"]),
        crop_digest=str(row["crop_digest"]),
        origin=Origin(str(row["origin"])),
    )
