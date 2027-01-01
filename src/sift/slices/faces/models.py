# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    import numpy as np

Vector = tuple[float, ...]


type Middle = Vector | np.ndarray


@dataclass(frozen=True, slots=True)
class Unnamed:
    track_ids: list[str]
    asset_ids: list[str]
    vectors: np.ndarray


class Depth(StrEnum):
    FAST = "fast"
    DEEP = "deep"


class ScanStatus(StrEnum):
    NOT_SCANNED = "not_scanned"
    NO_FACES = "no_faces"
    NONE_IDENTIFIED = "none_identified"
    SOME_IDENTIFIED = "some_identified"
    ALL_IDENTIFIED = "all_identified"


class Attribution(StrEnum):
    """How a face came to be attached to a person; only CONFIRMED may become a reference."""

    MATCHED = "matched"
    SUGGESTED = "suggested"
    CONFIRMED = "confirmed"


class AskedBy(StrEnum):
    """Who put a question, read only beside `Attribution.SUGGESTED` (`schema._ADD_ASKED_BY`).

    MATCH is arithmetic; GROUP a named group's offer; UNDONE a name taken back, never named again on
    a number; BOX a stash-box's filing, asked only; UNSURE a name of Sift's own a re-match took
    back, kept for a person however it scores.
    """

    MATCH = "match"
    GROUP = "group"
    UNDONE = "undone"
    BOX = "box"
    UNSURE = "unsure"


KEPT_FOR_A_PERSON = frozenset({AskedBy.UNDONE, AskedBy.UNSURE})


class NamedBy(StrEnum):
    """Who gave a face its name, read only beside a name (`MATCHED`, `CONFIRMED`): a pass, or a
    person, whose word covers the rest of a group they named. GROUP is a pass too: the face was
    named with its whole group (`name_clear_groups`), not on its own likeness."""

    SIFT = "sift"
    PERSON = "person"
    GROUP = "group"


class Origin(StrEnum):
    ADDED = "added"
    PACK = "pack"
    CONFIRMED = "confirmed"
    SEED = "seed"
    RECOGNIZED = "recognized"


GIVEN_BY_A_PERSON = (Origin.ADDED, Origin.PACK, Origin.CONFIRMED)


class PileStatus(StrEnum):
    """A group of unidentified faces, waiting to be named or set aside (still listed)."""

    OPEN = "open"
    IGNORED = "ignored"


class ToCheckKind(StrEnum):
    """What one item of the review list is a question about; named, never inferred from fields."""

    PERSON = "person"
    MAY_BE = "may_be"
    PAIR = "pair"
    GROUP = "group"


class ToCheckShow(StrEnum):
    """Which part of the review list is asked for: the list, the small groups, or set aside."""

    WAITING = "waiting"
    SMALL = "small"
    IGNORED = "ignored"


class StartersShow(StrEnum):
    """Which People the recognize wall shows: those known by starters alone, or everybody else."""

    ONLY = "only"
    WITHOUT = "without"


class Finding(StrEnum):
    NO_FACE = "no_face"
    UNREADABLE = "unreadable"
    SEVERAL_FACES = "several_faces"
    TOO_SMALL = "too_small"
    TOO_BLURRED = "too_blurred"
    TURNED_AWAY = "turned_away"
    RUNS_OFF_EDGE = "runs_off_edge"
    NEAR_DUPLICATE = "near_duplicate"
    BELOW_MINIMUM = "below_minimum"
    ODD_ONE_OUT = "odd_one_out"
    NOT_A_PHOTO = "not_a_photo"
    NO_PHOTOS = "no_photos"
    NONE_USABLE = "none_usable"


@dataclass(frozen=True, slots=True)
class Box:
    x: int
    y: int
    width: int
    height: int

    @property
    def short_side(self) -> int:
        return min(self.width, self.height)

    @property
    def long_side(self) -> int:
        return max(self.width, self.height)

    @property
    def area(self) -> int:
        return self.width * self.height

    def overlap(self, other: Box) -> float:
        left = max(self.x, other.x)
        top = max(self.y, other.y)
        right = min(self.x + self.width, other.x + other.width)
        bottom = min(self.y + self.height, other.y + other.height)
        if right <= left or bottom <= top:
            return 0.0
        intersection = (right - left) * (bottom - top)
        union = self.area + other.area - intersection
        return intersection / union if union > 0 else 0.0

    def centre(self) -> tuple[float, float]:
        return self.x + self.width / 2, self.y + self.height / 2


@dataclass(frozen=True, slots=True)
class Quality:
    pixels: int
    sharpness: float
    frontality: float
    score: float
    accepted: bool
    reason: str | None = None
    containment: float = 1.0
    strength: float = 0.0
    agreement: float = 1.0
    failed: Finding | None = None


@dataclass(frozen=True, slots=True)
class Detection:
    box: Box
    score: float
    landmarks: tuple[tuple[float, float], ...]
    timestamp_ms: int


@dataclass(frozen=True, slots=True)
class Description:
    vector: Vector
    strength: float


@dataclass(frozen=True, slots=True)
class Described:
    detection: Detection
    quality: Quality
    vector: Vector
    chip: np.ndarray


@dataclass(frozen=True, slots=True)
class Appearance:
    started_ms: int
    ended_ms: int
    seen_in: int
    quality: float
    faces: tuple[Described, ...]


@dataclass(frozen=True, slots=True)
class Match:
    person_id: str
    confidence: float


@dataclass(frozen=True, slots=True)
class Reference:
    id: str
    person_id: str
    vector: Vector
    quality: float
    crop_digest: str
    origin: Origin = Origin.ADDED
