# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass, field

from sift.slices.faces import tuning
from sift.slices.faces.models import Described, Detection, Vector
from sift.slices.faces.recognize import similarity


@dataclass(slots=True)
class Run:
    detections: list[Detection] = field(default_factory=list)

    @property
    def started_ms(self) -> int:
        return min(item.timestamp_ms for item in self.detections)

    @property
    def ended_ms(self) -> int:
        return max(item.timestamp_ms for item in self.detections)


def continues(earlier: Detection, later: Detection) -> bool:
    return earlier.box.overlap(later.box) >= tuning.TRACK_OVERLAP


class Linker:
    def __init__(self) -> None:
        self.runs: list[Run] = []
        self._open: list[int] = []

    def add(self, detections: list[Detection]) -> int:
        claimed: set[int] = set()
        still_open: list[int] = []
        started = 0
        for detection in detections:
            joined = None
            for index in self._open:
                if index in claimed:
                    continue
                if continues(self.runs[index].detections[-1], detection):
                    joined = index
                    break
            if joined is None:
                self.runs.append(Run(detections=[detection]))
                joined = len(self.runs) - 1
                started += 1
            else:
                self.runs[joined].detections.append(detection)
            claimed.add(joined)
            still_open.append(joined)
        self._open = still_open
        return started


@dataclass(frozen=True, slots=True)
class Segment:
    started_ms: int
    ended_ms: int
    seen_in: int
    faces: tuple[Described, ...]


def merge(segments: list[Segment]) -> list[Segment]:
    groups = [item for item in segments if item.faces]
    while True:
        joined = _join_once(groups)
        if joined is None:
            return groups
        groups = joined


def _join_once(groups: list[Segment]) -> list[Segment] | None:
    for first in range(len(groups)):
        for second in range(first + 1, len(groups)):
            if _alike(groups[first].faces, groups[second].faces):
                merged = list(groups)
                merged[first] = _joined(merged[first], merged[second])
                merged.pop(second)
                return merged
    return None


def _joined(first: Segment, second: Segment) -> Segment:
    faces = tuple(sorted(first.faces + second.faces, key=lambda item: item.detection.timestamp_ms))
    return Segment(
        started_ms=min(first.started_ms, second.started_ms),
        ended_ms=max(first.ended_ms, second.ended_ms),
        seen_in=first.seen_in + second.seen_in,
        faces=faces,
    )


def _alike(first: tuple[Described, ...], second: tuple[Described, ...]) -> bool:
    best_first = max(first, key=lambda item: item.quality.score)
    best_second = max(second, key=lambda item: item.quality.score)
    return similarity(best_first.vector, best_second.vector) >= tuning.TRACKLET_MERGE


def best_frames(
    scored: list[tuple[float, Detection]], count: int = tuning.FRAMES_PER_TRACK
) -> list[Detection]:
    chosen = sorted(scored, key=lambda item: -item[0])[:count]
    return [detection for _, detection in sorted(chosen, key=lambda item: item[1].timestamp_ms)]


def agreements(faces: tuple[Described, ...]) -> tuple[float, ...]:
    if len(faces) < 2:
        return (1.0,) * len(faces)
    return tuple(
        similarity(
            face.vector,
            centroid([other.vector for index, other in enumerate(faces) if index != position]),
        )
        for position, face in enumerate(faces)
    )


def centroid(vectors: list[Vector]) -> Vector:
    if not vectors:
        raise ValueError("there is no middle of nothing")
    width = len(vectors[0])
    total = [0.0] * width
    for vector in vectors:
        for index, value in enumerate(vector):
            total[index] += value
    length = sum(value * value for value in total) ** 0.5
    if length == 0:
        return tuple(total)
    return tuple(value / length for value in total)
