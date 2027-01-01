# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import csv
import io
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from sift.kernel.config import Settings
from sift.kernel.ingress import ALLOWED_MEDIA, Kind
from sift.kernel.log import get_logger
from sift.kernel.long_paths import is_file, is_folder, listed, open_whole, read_bytes
from sift.kernel.text import clean_stored_text
from sift.kernel.threads import waits_on_storage
from sift.slices.faces import crop as cropping
from sift.slices.faces import frames, tuning
from sift.slices.faces import quality as quality_module
from sift.slices.faces.detect import Detector
from sift.slices.faces.models import Box, Detection, Finding, Vector
from sift.slices.faces.pipeline import Bar
from sift.slices.faces.recognize import Recognizer

log = get_logger(__name__)

REFERENCE_SUFFIXES = frozenset(
    extension
    for media in ALLOWED_MEDIA
    if media.kind is Kind.IMAGE
    for extension in media.extensions
)

SHEET_NAMES = ("people.csv", "aliases.csv")
SHEET_COLUMNS = ("name", "aliases", "channel url", "social url")


@dataclass(frozen=True, slots=True)
class Candidate:
    path: Path
    findings: tuple[Finding, ...]
    vector: Vector | None = None
    chip: np.ndarray | None = None
    quality: float = 0.0
    pixels: int = 0
    detail: str | None = None
    turned: bool = False

    @property
    def usable(self) -> bool:
        return self.left_out_for is None

    @property
    def left_out_for(self) -> Finding | None:
        refused = (finding for finding in self.findings if finding is not Finding.NEAR_DUPLICATE)
        return next(refused, Finding.NEAR_DUPLICATE if self.findings else None)


@dataclass(slots=True)
class PersonReport:
    name: str
    person_id: str | None = None
    candidates: list[Candidate] = field(default_factory=list)
    not_photos: list[Path] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    added: int = 0
    created: bool = False
    already: bool = False

    @property
    def usable(self) -> list[Candidate]:
        return [item for item in self.candidates if item.usable]

    @property
    def left_out(self) -> Counter[Finding]:
        reasons: Counter[Finding] = Counter()
        for item in self.candidates:
            reason = item.left_out_for
            if reason is not None:
                reasons[reason] += 1
        return reasons

    @property
    def turned(self) -> int:
        return sum(1 for item in self.candidates if item.turned)


@dataclass(frozen=True, slots=True)
class Sheet:
    aliases: dict[str, tuple[str, ...]]
    links: dict[str, tuple[str, ...]]


class Auditor:
    def __init__(
        self,
        settings: Settings,
        detector: Detector,
        recognizer: Recognizer,
        *,
        bar: Bar | None = None,
        keep_turned: bool = False,
    ) -> None:
        self._settings = settings
        self._detector = detector
        self._recognizer = recognizer
        self._bar = bar or Bar(
            min_pixels=quality_module.MIN_PIXELS,
            min_sharpness=quality_module.MIN_SHARPNESS,
            min_frontality=quality_module.MIN_FRONTALITY,
        )
        self._keep_turned = keep_turned

    async def examine(self, image: Path) -> Candidate:
        picture = await frames.decode_image(image, self._settings)
        if picture is None:
            return _unreadable(image)
        found = await asyncio.to_thread(self._find, image, picture)
        if isinstance(found, Candidate):
            return found
        closer, detection = await self._at_own_size(image, picture, found)
        return await asyncio.to_thread(self._judge_face, image, closer, detection)

    async def _at_own_size(
        self, image: Path, picture: np.ndarray, found: Detection
    ) -> tuple[np.ndarray, Detection]:
        height, width = picture.shape[:2]
        reduced = max(height, width) >= frames.REFERENCE_LONG_SIDE
        if not reduced or found.box.long_side >= self._bar.min_pixels:
            return picture, found
        left, top, right, bottom = frames.reach(found.box, width, height)
        share = (left / width, top / height, right / width, bottom / height)
        piece = await frames.decode_image(image, self._settings, piece=share)
        if piece is None:
            return picture, found
        across = piece.shape[1] / (right - left)
        down = piece.shape[0] / (bottom - top)
        box = found.box
        return piece, Detection(
            box=Box(
                x=round((box.x - left) * across),
                y=round((box.y - top) * down),
                width=max(1, round(box.width * across)),
                height=max(1, round(box.height * down)),
            ),
            score=found.score,
            landmarks=tuple(((x - left) * across, (y - top) * down) for x, y in found.landmarks),
            timestamp_ms=found.timestamp_ms,
        )

    async def examine_bytes(self, blob: bytes, label: Path) -> Candidate:
        picture = await frames.decode_picture_bytes(blob, self._settings)
        return await asyncio.to_thread(self._judge, label, picture)

    @waits_on_storage
    def _judge(self, image: Path, picture: np.ndarray | None) -> Candidate:
        if picture is None:
            return _unreadable(image)
        found = self._find(image, picture)
        if isinstance(found, Candidate):
            return found
        return self._judge_face(image, picture, found)

    @waits_on_storage
    def _find(self, image: Path, picture: np.ndarray) -> Candidate | Detection:
        found = self._detector.detect(picture)
        if not found:
            return Candidate(path=image, findings=(Finding.NO_FACE,))
        if len(found) > 1:
            return Candidate(
                path=image,
                findings=(Finding.SEVERAL_FACES,),
                detail=f"{len(found)} faces in one picture",
            )
        return found[0]

    @waits_on_storage
    def _judge_face(self, image: Path, picture: np.ndarray, found: Detection) -> Candidate:
        _, aligned, measured = self._detector.look_closer(picture, found, self._bar.values)
        chip = aligned.chip
        turned = self._keep_turned and quality_module.asked_only(measured)
        if not measured.accepted and not turned:
            problem = measured.failed or Finding.TOO_BLURRED
            return Candidate(path=image, findings=(problem,), detail=measured.reason)

        return Candidate(
            path=image,
            findings=(),
            vector=self._recognizer.embed(chip).vector,
            chip=chip,
            quality=measured.score,
            pixels=measured.pixels,
            turned=turned,
        )

    async def person(self, folder: Path) -> PersonReport:
        report = PersonReport(
            name=folder.name, not_photos=await asyncio.to_thread(not_photos_in, folder)
        )
        for image in await asyncio.to_thread(images_in, folder):
            report.candidates.append(await self.examine(image))

        mark_near_duplicates(report)
        mark_odd_ones_out(report)
        if sum(not item.turned for item in report.usable) < tuning.MIN_REFERENCES:
            report.findings.append(Finding.BELOW_MINIMUM)
        return report

    async def folder(self, root: Path) -> list[PersonReport]:
        folders = await asyncio.to_thread(folders_in, root)
        return [await self.person(child) for child in folders]


def _unreadable(image: Path) -> Candidate:
    return Candidate(path=image, findings=(Finding.UNREADABLE,), detail="not a readable image")


def images_in(folder: Path) -> list[Path]:
    return [
        image
        for image in sorted(path for path, _entry in listed(folder))
        if image.suffix.lower() in REFERENCE_SUFFIXES and is_file(image)
    ]


_SYSTEM_FILES = frozenset({"thumbs.db", "desktop.ini"})


def not_photos_in(folder: Path) -> list[Path]:
    return [
        other
        for other in sorted(path for path, _entry in listed(folder))
        if other.suffix.lower() not in REFERENCE_SUFFIXES
        and not other.name.startswith(".")
        and other.name.lower() not in _SYSTEM_FILES
        and is_file(other)
    ]


def picture_digests(folder: Path) -> list[str]:
    return [cropping.digest(read_bytes(image)) for image in images_in(folder)]


def folders_in(root: Path) -> list[Path]:
    return [child for child in sorted(path for path, _entry in listed(root)) if is_folder(child)]


def mark_near_duplicates(report: PersonReport) -> None:
    kept: list[Vector] = []
    for index, candidate in enumerate(report.candidates):
        if candidate.vector is None or not candidate.usable or candidate.turned:
            continue
        if any(_similarity(candidate.vector, other) >= tuning.NEAR_DUPLICATE for other in kept):
            report.candidates[index] = _with(candidate, Finding.NEAR_DUPLICATE)
            continue
        kept.append(candidate.vector)


def mark_odd_ones_out(report: PersonReport) -> None:
    described = [
        (index, candidate.vector)
        for index, candidate in enumerate(report.candidates)
        if candidate.vector is not None and candidate.usable and not candidate.turned
    ]
    if len(described) < 4:
        return

    matrix = np.asarray([vector for _, vector in described], dtype=np.float32)
    likeness = matrix @ matrix.T
    np.fill_diagonal(likeness, np.nan)
    averages = np.nanmean(likeness, axis=1)
    for position, (index, _) in enumerate(described):
        if float(averages[position]) < tuning.ODD_ONE_OUT:
            report.candidates[index] = _with(report.candidates[index], Finding.ODD_ONE_OUT)


def read_sheet(root: Path) -> Sheet:
    aliases: dict[str, tuple[str, ...]] = {}
    links: dict[str, tuple[str, ...]] = {}
    for name in SHEET_NAMES:
        path = root / name
        if not is_file(path):
            continue
        with io.TextIOWrapper(open_whole(path, "rb"), encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            headings = {
                (field or "").strip().casefold(): field for field in (reader.fieldnames or [])
            }
            if "name" not in headings:
                log.warning("faces.sheet.no_name_column", path=str(path))
                continue
            for row in reader:
                person = clean_stored_text(str(row.get(headings["name"]) or "")).strip()
                if not person:
                    continue
                aliases[person] = _split(row, headings, "aliases")
                links[person] = tuple(
                    value
                    for column in ("channel url", "social url")
                    for value in _split(row, headings, column)
                )
        break
    return Sheet(aliases=aliases, links=links)


def _split(row: dict[str, str | None], headings: dict[str, str], column: str) -> tuple[str, ...]:
    field_name = headings.get(column)
    if field_name is None:
        return ()
    raw = clean_stored_text(str(row.get(field_name) or ""))
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def _with(candidate: Candidate, finding: Finding) -> Candidate:
    return replace(candidate, findings=(*candidate.findings, finding))


def _similarity(first: Vector, second: Sequence[float]) -> float:
    return float(np.dot(np.asarray(first, dtype=np.float32), np.asarray(second, dtype=np.float32)))
