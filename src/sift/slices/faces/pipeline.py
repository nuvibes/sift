# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from sift.kernel.log import get_logger
from sift.kernel.sampling import face_frames
from sift.kernel.threads import waits_on_storage
from sift.slices.faces import crop as cropping
from sift.slices.faces import frames as framing
from sift.slices.faces import quality as quality_module
from sift.slices.faces import tracking, tuning
from sift.slices.faces.detect import Detector, moved
from sift.slices.faces.frames import Frame, Reader
from sift.slices.faces.models import (
    Appearance,
    Box,
    Described,
    Description,
    Detection,
    Finding,
    Quality,
)
from sift.slices.faces.recognize import Recognizer

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Bar:
    min_pixels: int
    min_sharpness: float
    min_frontality: float

    @classmethod
    def of(cls, level: tuple[int, float, float]) -> Bar:
        pixels, sharpness, frontality = level
        return cls(min_pixels=pixels, min_sharpness=sharpness, min_frontality=frontality)

    @property
    def values(self) -> tuple[int, float, float]:
        return self.min_pixels, self.min_sharpness, self.min_frontality


@dataclass(slots=True)
class Spent:
    decoding: float = 0.0
    detecting: float = 0.0
    describing: float = 0.0


@dataclass(frozen=True, slots=True)
class Outcome:
    appearances: tuple[Appearance, ...]
    frames_examined: int
    frames_planned: int
    stopped_early: bool
    spent: Spent = field(default_factory=Spent)
    frames_skipped: int = 0
    frames_attempted: int = 0
    reached_ms: int | None = None
    refused_small: int = 0
    refused_closer: int = 0
    refused_largest: int = 0
    refused_blurred: int = 0
    refused_turned: int = 0
    refused_edge: int = 0
    looked_again: int = 0

    @property
    def coverage(self) -> float:
        if self.frames_planned <= 0:
            return 1.0
        if self.frames_attempted > 0 and not self.stopped_early:
            return 1.0
        return min(1.0, (self.frames_skipped + self.frames_examined) / self.frames_planned)


class Pipeline:
    def __init__(
        self,
        reader: Reader,
        detector: Detector,
        recognizer: Recognizer,
        *,
        bar: Bar,
        density: float = 1.0,
        budget_seconds: float | None = None,
        batched: bool = False,
    ) -> None:
        self._reader = reader
        self._detector = detector
        self._recognizer = recognizer
        self._bar = bar
        self._density = density
        self._budget = budget_seconds
        self._batched = batched

    async def run(
        self,
        path: Path,
        *,
        media_type: str,
        width: int,
        height: int,
        duration_ms: int | None,
        after_ms: int | None = None,
    ) -> Outcome:
        planned = face_frames(duration_ms or 0, density=self._density)
        timestamps = planned if after_ms is None else tuple(t for t in planned if t > after_ms)
        started = time.monotonic()
        lift = framing.enlargement(width, height) if width > 0 and height > 0 else (1.0, 1.0)

        spent = Spent()
        scores: dict[Detection, float | None] = {}
        seen, stopped_early = await self._read(
            path,
            media_type=media_type,
            width=width,
            height=height,
            timestamps=timestamps,
            started=started,
            spent=spent,
            lift=lift,
            scores=scores,
        )
        examined = len(seen)
        reached = seen[-1][0].timestamp_ms if seen else None
        found = await self._faces(
            path,
            media_type=media_type,
            width=width,
            height=height,
            seen=seen,
            scores=scores,
            lift=lift,
            spent=spent,
        )

        found, looked_again = await self._look_again(
            path,
            media_type=media_type,
            width=width,
            height=height,
            planned=planned,
            duration_ms=duration_ms,
            seen=seen,
            found=found,
            scores=scores,
            lift=lift,
            started=started,
            spent=spent,
            stopped_early=stopped_early,
        )
        _log_spent(path, examined, looked_again, spent, found.tally)
        return _outcome(
            found,
            spent=spent,
            planned=planned,
            timestamps=timestamps,
            examined=examined,
            stopped_early=stopped_early,
            reached_ms=reached if reached is not None else after_ms,
            looked_again=looked_again,
        )

    async def _look_again(
        self,
        path: Path,
        *,
        media_type: str,
        width: int,
        height: int,
        planned: tuple[int, ...],
        duration_ms: int | None,
        seen: list[tuple[Frame, list[Detection]]],
        found: _Found,
        scores: dict[Detection, float | None],
        lift: tuple[float, float],
        started: float,
        spent: Spent,
        stopped_early: bool,
    ) -> tuple[_Found, int]:
        looked_again = 0
        if not stopped_early and media_type == "video" and not found.merged:
            again = again_moments(
                found.tally.nearest,
                planned,
                duration_ms or 0,
                floor=self._bar.min_pixels,
            )
            have = {frame.timestamp_ms for frame, _ in seen}
            if again:
                more, _ = await self._read(
                    path,
                    media_type=media_type,
                    width=width,
                    height=height,
                    timestamps=again,
                    started=started,
                    spent=spent,
                    lift=lift,
                    scores=scores,
                )
                more = [item for item in more if item[0].timestamp_ms not in have]
                looked_again = len(more)
                if more:
                    seen = sorted([*seen, *more], key=lambda item: item[0].timestamp_ms)
                    found = await self._faces(
                        path,
                        media_type=media_type,
                        width=width,
                        height=height,
                        seen=seen,
                        scores=scores,
                        lift=lift,
                        spent=spent,
                    )
        return found, looked_again

    async def _read(
        self,
        path: Path,
        *,
        media_type: str,
        width: int,
        height: int,
        timestamps: tuple[int, ...],
        started: float,
        spent: Spent,
        lift: tuple[float, float],
        scores: dict[Detection, float | None],
    ) -> tuple[list[tuple[Frame, list[Detection]]], bool]:
        seen: list[tuple[Frame, list[Detection]]] = []
        stopped_early = False
        waiting = time.monotonic()
        async for frame in self._reader.stream(
            path,
            media_type=media_type,
            width=width,
            height=height,
            timestamps=timestamps,
        ):
            spent.decoding += time.monotonic() - waiting
            mark = time.monotonic()
            ranked = await asyncio.to_thread(
                self._detector.find,
                frame.pixels,
                timestamp_ms=frame.timestamp_ms,
                lift=lift,
                bar=self._bar.values,
            )
            spent.detecting += time.monotonic() - mark
            scores.update(ranked)
            seen.append((frame, [face for face, _ in ranked]))

            if self._budget is not None and time.monotonic() - started >= self._budget:
                stopped_early = True
                log.info("faces.pass.budget_reached", path=str(path), frames=len(seen))
                break
            waiting = time.monotonic()
        return seen, stopped_early

    async def _faces(
        self,
        path: Path,
        *,
        media_type: str,
        width: int,
        height: int,
        seen: list[tuple[Frame, list[Detection]]],
        scores: dict[Detection, float | None],
        lift: tuple[float, float],
        spent: Spent,
    ) -> _Found:
        linker = tracking.Linker()
        for _, found in seen:
            linker.add(found)

        mark = time.monotonic()
        by_time = {frame.timestamp_ms: frame for frame, _ in seen}
        tally = _Tally()
        chosen = [self._choose(run, scores, lift, tally) for run in linker.runs]
        spent.describing += time.monotonic() - mark

        mark = time.monotonic()
        looks = await self._looks(
            path,
            media_type=media_type,
            width=width,
            height=height,
            chosen=chosen,
            lift=lift,
            by_time=by_time,
        )
        spent.decoding += time.monotonic() - mark

        mark = time.monotonic()
        picked = [
            await asyncio.to_thread(self._pick, looks_of_run, tally) for looks_of_run in looks
        ]
        described = await self._describe_all(picked)
        segments = [_segment(run, faces) for run, faces in zip(linker.runs, described, strict=True)]
        spent.describing += time.monotonic() - mark
        merged = tracking.merge([item for item in segments if item is not None])
        return _Found(merged=merged, tally=tally)

    def _choose(
        self,
        run: tracking.Run,
        scores: Mapping[Detection, float | None],
        lift: tuple[float, float],
        tally: _Tally,
    ) -> list[Detection]:
        scored: list[tuple[float, Detection]] = []
        for detection in run.detections:
            if detection not in scores:
                continue
            own = quality_module.own_long_side(detection.box, lift)
            if own < self._bar.min_pixels:
                tally.refuse_small(own, at=detection.timestamp_ms)
                continue
            score = scores[detection]
            if score is not None:  # pragma: no branch
                scored.append((score, detection))
        return tracking.best_frames(scored) if scored else []

    async def _looks(
        self,
        path: Path,
        *,
        media_type: str,
        width: int,
        height: int,
        chosen: list[list[Detection]],
        lift: tuple[float, float],
        by_time: dict[int, Frame],
    ) -> list[list[_Look]]:
        plain = [
            [_Look(picture=by_time[item.timestamp_ms].pixels, detection=item) for item in picks]
            for picks in chosen
        ]
        if lift == (1.0, 1.0) or not any(chosen):
            return plain
        flat = [item for picks in chosen for item in picks]
        pieces = await self._reader.windows(
            path,
            media_type=media_type,
            width=width,
            height=height,
            wanted=[(item.timestamp_ms, _scaled(item, lift).box) for item in flat],
        )
        found = iter(pieces)
        looks: list[list[_Look]] = []
        for picks, fallback in zip(chosen, plain, strict=True):
            row: list[_Look] = []
            for item, reduced in zip(picks, fallback, strict=True):
                piece = next(found)
                if piece is None:
                    row.append(reduced)
                    continue
                row.append(
                    _Look(
                        picture=piece.pixels,
                        detection=moved(_scaled(item, lift), -piece.left, -piece.top),
                        left=piece.left,
                        top=piece.top,
                        lift=lift,
                    )
                )
            looks.append(row)
        return looks

    @waits_on_storage
    def _pick(self, looks: list[_Look], tally: _Tally) -> list[_Picked]:
        described: list[_Picked] = []
        turned: list[_Picked] = []
        for look in looks:
            sharpened, aligned, refined = self._detector.look_closer(
                look.picture, look.detection, self._bar.values
            )
            if not refined.accepted:
                if quality_module.asked_only(refined):
                    turned.append((look, sharpened, aligned, refined))
                    continue
                tally.refuse_closer(refined, at=look.detection.timestamp_ms)
                continue
            described.append((look, sharpened, aligned, refined))

        if described:
            for look, _, _, refined in turned:
                tally.refuse_closer(refined, at=look.detection.timestamp_ms)
            return described
        tally.turned_kept += len(turned)
        return turned

    async def _describe_all(self, picked: list[list[_Picked]]) -> list[list[Described]]:
        chips = [aligned.chip for faces in picked for _, _, aligned, _ in faces]
        if self._batched:
            descriptions = iter(await self._recognizer.describe(chips))
        else:
            descriptions = iter(
                await asyncio.to_thread(lambda: [self._recognizer.embed(chip) for chip in chips])
            )
        return [
            [
                self._described(look, sharpened, aligned, refined, next(descriptions))
                for look, sharpened, aligned, refined in faces
            ]
            for faces in picked
        ]

    def _described(
        self,
        look: _Look,
        sharpened: Detection,
        aligned: cropping.Aligned,
        refined: Quality,
        description: Description,
    ) -> Described:
        return Described(
            detection=look.back(sharpened),
            quality=quality_module.answered(
                refined,
                strength=description.strength,
                recognisability=self._recognizer.recognisability(description.strength),
            ),
            vector=description.vector,
            chip=aligned.chip,
        )


_Picked = tuple["_Look", Detection, cropping.Aligned, Quality]


def _segment(run: tracking.Run, faces: list[Described]) -> tracking.Segment | None:
    if not faces:
        return None
    return tracking.Segment(
        started_ms=run.started_ms,
        ended_ms=run.ended_ms,
        seen_in=len(run.detections),
        faces=tuple(faces),
    )


@dataclass(slots=True)
class _Tally:
    small: int = 0
    closer: int = 0
    largest: int = 0
    reasons: dict[Finding, int] = field(
        default_factory=lambda: dict.fromkeys(
            (Finding.TOO_BLURRED, Finding.TURNED_AWAY, Finding.RUNS_OFF_EDGE), 0
        )
    )

    nearest: tuple[int, int] | None = None
    turned_kept: int = 0

    def refuse_small(self, long_side: float, *, at: int = 0) -> None:
        self.small += 1
        self.largest = max(self.largest, round(long_side))
        self._seen(round(long_side), at)

    def refuse_closer(self, measured: Quality, *, at: int = 0) -> None:
        if measured.failed is Finding.TOO_SMALL:
            self.refuse_small(measured.pixels, at=at)
            return
        self.closer += 1
        if measured.failed in self.reasons:  # pragma: no branch
            self.reasons[measured.failed] += 1
        self._seen(measured.pixels, at)

    def _seen(self, long_side: int, at: int) -> None:
        if self.nearest is None or long_side > self.nearest[0]:
            self.nearest = (long_side, at)


def _outcome(
    found: _Found,
    *,
    spent: Spent,
    planned: tuple[int, ...],
    timestamps: tuple[int, ...],
    examined: int,
    stopped_early: bool,
    reached_ms: int | None,
    looked_again: int,
) -> Outcome:
    tally = found.tally
    return Outcome(
        appearances=tuple(_appearance(segment) for segment in found.merged),
        spent=spent,
        frames_examined=examined,
        frames_planned=len(planned),
        stopped_early=stopped_early,
        frames_skipped=len(planned) - len(timestamps),
        frames_attempted=len(timestamps),
        reached_ms=reached_ms,
        refused_small=tally.small,
        refused_closer=tally.closer,
        refused_largest=tally.largest,
        refused_blurred=tally.reasons[Finding.TOO_BLURRED],
        refused_turned=tally.reasons[Finding.TURNED_AWAY],
        refused_edge=tally.reasons[Finding.RUNS_OFF_EDGE],
        looked_again=looked_again,
    )


def _log_spent(path: Path, examined: int, looked_again: int, spent: Spent, tally: _Tally) -> None:
    log.info(
        "faces.pass.spent",
        path=str(path),
        frames=examined,
        looked_again=looked_again,
        decoding_ms=round(spent.decoding * 1000),
        detecting_ms=round(spent.detecting * 1000),
        describing_ms=round(spent.describing * 1000),
        refused_small=tally.small,
        refused_closer=tally.closer,
        asked_only=tally.turned_kept,
    )


@dataclass(frozen=True, slots=True)
class _Found:
    merged: list[tracking.Segment]
    tally: _Tally


def again_moments(
    nearest: tuple[int, int] | None,
    planned: tuple[int, ...],
    duration_ms: int,
    *,
    floor: int,
) -> tuple[int, ...]:
    if nearest is None or not planned or duration_ms <= 0:
        return ()
    size, at = nearest
    if size < tuning.LOOK_AGAIN_REACH * floor:
        return ()
    ordered = sorted(planned)
    index = min(range(len(ordered)), key=lambda position: abs(ordered[position] - at))
    stretches: list[tuple[int, int]] = []
    if index > 0:
        stretches.append((ordered[index - 1], ordered[index]))
    after = ordered[index + 1] if index + 1 < len(ordered) else duration_ms
    stretches.append((ordered[index], after))
    known = set(ordered)
    wanted: set[int] = set()
    parts = tuning.LOOK_AGAIN_EACH_SIDE + 1
    for start, end in stretches:
        for step in range(1, parts):
            moment = round(start + (end - start) * step / parts)
            if 0 < moment < duration_ms and moment not in known:
                wanted.add(moment)
    return tuple(sorted(wanted))


@dataclass(frozen=True, slots=True)
class _Look:
    picture: np.ndarray
    detection: Detection
    left: int = 0
    top: int = 0
    lift: tuple[float, float] = (1.0, 1.0)

    def back(self, detection: Detection) -> Detection:
        if self.lift == (1.0, 1.0) and self.left == 0 and self.top == 0:
            return detection
        scale_x, scale_y = self.lift
        box = detection.box
        return Detection(
            box=Box(
                x=round((box.x + self.left) / scale_x),
                y=round((box.y + self.top) / scale_y),
                width=max(1, round(box.width / scale_x)),
                height=max(1, round(box.height / scale_y)),
            ),
            score=detection.score,
            landmarks=tuple(
                ((x + self.left) / scale_x, (y + self.top) / scale_y)
                for x, y in detection.landmarks
            ),
            timestamp_ms=detection.timestamp_ms,
        )


def _scaled(detection: Detection, lift: tuple[float, float]) -> Detection:
    scale_x, scale_y = lift
    box = detection.box
    return Detection(
        box=Box(
            x=round(box.x * scale_x),
            y=round(box.y * scale_y),
            width=max(1, round(box.width * scale_x)),
            height=max(1, round(box.height * scale_y)),
        ),
        score=detection.score,
        landmarks=tuple((x * scale_x, y * scale_y) for x, y in detection.landmarks),
        timestamp_ms=detection.timestamp_ms,
    )


def _appearance(segment: tracking.Segment) -> Appearance:
    faces = tuple(
        replace(face, quality=quality_module.with_agreement(face.quality, agreed))
        for face, agreed in zip(segment.faces, tracking.agreements(segment.faces), strict=True)
    )
    return Appearance(
        started_ms=segment.started_ms,
        ended_ms=segment.ended_ms,
        seen_in=segment.seen_in,
        quality=max(item.quality.score for item in faces),
        faces=faces,
    )
