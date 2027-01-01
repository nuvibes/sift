# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import shutil
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from sift.kernel.access.sentences import and_then
from sift.kernel.access.sentences import people as people_counted
from sift.kernel.jobs import JobContext, JobFailedPermanently, JobPaused, JobQueue
from sift.kernel.log import get_logger
from sift.kernel.long_paths import real_path, stat_whole, system_tree
from sift.kernel.sizes import size_said
from sift.slices.faces import tuning
from sift.slices.faces.models import Finding
from sift.slices.faces.references import PersonReport, folders_in, images_in
from sift.slices.faces.service import FaceService
from sift.slices.faces.store_left_out import LeftOutStore
from sift.slices.faces.weights import WeightError

log = get_logger(__name__)

FACE_FOLDER_IMPORT = "face_folder_import"

MAX_FOLDER_FILES = 20_000
MAX_FOLDER_BYTES = 8_000_000_000

READING = "Reading the folder\u2026"

NAMED_FOLDERS = 5

LEFT_OUT_WORDS: dict[Finding, str] = {
    Finding.NO_FACE: "with no face",
    Finding.UNREADABLE: "that can't be read",
    Finding.SEVERAL_FACES: "with more than one face",
    Finding.TOO_SMALL: "too small",
    Finding.TOO_BLURRED: "too blurred",
    Finding.TURNED_AWAY: "facing away",
    Finding.RUNS_OFF_EDGE: "cut off at the edge",
    Finding.ODD_ONE_OUT: "that look like someone else",
    Finding.NEAR_DUPLICATE: "almost the same as another",
}

BESIDE_WORDS: dict[Finding, tuple[str, str]] = {
    Finding.NOT_A_PHOTO: (
        "file that isn't a supported photo",
        "files that aren't supported photos",
    ),
    Finding.NO_PHOTOS: ("folder with no photos", "folders with no photos"),
    Finding.NONE_USABLE: ("folder with no usable photos", "folders with no usable photos"),
    Finding.BELOW_MINIMUM: (
        f"folder with fewer than {tuning.MIN_REFERENCES} usable photos",
        f"folders with fewer than {tuning.MIN_REFERENCES} usable photos",
    ),
}


def worded(reason: Finding, count: int = 1) -> str:
    if reason in BESIDE_WORDS:
        one, several = BESIDE_WORDS[reason]
        return one if count == 1 else several
    return LEFT_OUT_WORDS.get(reason, reason.value.replace("_", " "))


def headed(reason: Finding, count: int) -> str:
    if reason in BESIDE_WORDS:
        return worded(reason, count)
    return f"{'photo' if count == 1 else 'photos'} {worded(reason)}"


def _named(names: list[str]) -> str:
    named = names[:NAMED_FOLDERS]
    more = len(names) - len(named)
    return and_then([*named, f"{more:,} more"] if more else named)


def folder_to_check(report: PersonReport) -> Finding | None:
    if report.already:
        return None
    if not report.candidates:
        return Finding.NO_PHOTOS
    if not report.usable:
        return Finding.NONE_USABLE
    return Finding.BELOW_MINIMUM if Finding.BELOW_MINIMUM in report.findings else None


@dataclass(frozen=True, slots=True)
class FolderListing:
    people: list[Path]
    pictures: int
    size: int


def read_folder(root: Path) -> FolderListing:
    people = folders_in(root)
    pictures = 0
    size = 0
    for folder in people:
        for image in images_in(folder):
            pictures += 1
            size += stat_whole(image).st_size
            if pictures > MAX_FOLDER_FILES or size > MAX_FOLDER_BYTES:
                return FolderListing(people=people, pictures=pictures, size=size)
    return FolderListing(people=people, pictures=pictures, size=size)


def over_the_caps(listing: FolderListing) -> str | None:
    if listing.pictures > MAX_FOLDER_FILES:
        return (
            f"That folder contains more than {MAX_FOLDER_FILES:,} pictures. Import it in"
            " smaller parts."
        )
    if listing.size > MAX_FOLDER_BYTES:
        return (
            f"That folder contains more than {size_said(MAX_FOLDER_BYTES)} of pictures. Import"
            " it in smaller parts."
        )
    return None


def _sentence(error: WeightError) -> str:
    said = str(error).rstrip(".")
    return f"{said[:1].upper()}{said[1:]}."


async def _listing_of(root: Path) -> FolderListing:
    try:
        listing = await asyncio.to_thread(read_folder, root)
    except OSError as error:
        raise JobFailedPermanently(
            f"Sift couldn't open the folder {root}. Check that it still exists."
        ) from error
    refused = over_the_caps(listing)
    if refused:
        raise JobFailedPermanently(refused)
    return listing


@dataclass(slots=True)
class Tally:
    read: int = 0
    people: int = 0
    added: int = 0
    left_out: Counter[Finding] = field(default_factory=Counter)
    not_photos: int = 0
    turned: int = 0
    to_check: dict[Finding, list[str]] = field(default_factory=dict)
    already: list[str] = field(default_factory=list)

    def add(self, report: PersonReport) -> None:
        if report.already:
            self.already.append(report.name)
            return
        self.read += 1
        self.people += report.added > 0
        self.added += report.added
        self.not_photos += len(report.not_photos)
        self.left_out.update(report.left_out)
        self.turned += report.turned
        why = folder_to_check(report)
        if why is not None:
            self.to_check.setdefault(why, []).append(report.name)

    def said(self) -> str:
        faces = "1 face" if self.added == 1 else f"{self.added:,} faces"
        parts = [
            f"Kept {faces} from {people_counted(self.people)}."
            if self.added
            else "Sift didn't add any new faces."
        ]
        left = sum(self.left_out.values())
        if left:
            reasons = [
                f"{count:,} {worded(reason)}" for reason, count in self.left_out.most_common()
            ]
            photos = "1 photo" if left == 1 else f"{left:,} photos"
            parts.append(f"{photos} left out: {', '.join(reasons)}.")
        if self.not_photos:
            others = worded(Finding.NOT_A_PHOTO, self.not_photos)
            parts.append(f"Skipped {self.not_photos:,} {others}.")
        if self.turned:
            photos = "1 photo" if self.turned == 1 else f"{self.turned:,} photos"
            parts.append(
                f"{photos} turned away from the camera, kept but not used to recognize anyone."
            )
        if self.already:
            count = len(self.already)
            folders = "1 folder" if count == 1 else f"{count:,} folders"
            parts.append(f"{folders} skipped, already imported before: {_named(self.already)}.")
        parts.extend(self._folders_said())
        return " ".join(parts)

    def _folders_said(self) -> list[str]:
        said: list[str] = []
        for reason in BESIDE_WORDS:
            names = self.to_check.get(reason, [])
            if names:
                said.append(f"{len(names):,} {worded(reason, len(names))}: {_named(names)}.")
        if said:
            one = sum(map(len, self.to_check.values())) == 1
            whom = "that Person, alone" if one else "those People, each alone"
            said.append(
                f"Sift recognizes someone more reliably with {tuning.MIN_REFERENCES} or more"
                f" photos. Add clear photos of {whom} facing the camera."
            )
        return said


def left_out_files(report: PersonReport, root: Path) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for item in report.candidates:
        reason = item.left_out_for
        if reason is not None:
            rows.append((_inside(item.path, root), reason.value))
    return rows


def beside_photos(report: PersonReport, root: Path) -> list[tuple[str, str]]:
    rows = [(_inside(path, root), Finding.NOT_A_PHOTO.value) for path in report.not_photos]
    why = folder_to_check(report)
    return [*rows, (report.name, why.value)] if why else rows


def _inside(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.name


async def import_folder(
    context: JobContext,
    *,
    service: FaceService,
    ask: Callable[[JobQueue], Awaitable[None]],
    left_out: LeftOutStore | None = None,
) -> None:
    staged = context.payload.get("staged")
    tally = Tally()
    root: Path | None = None
    try:
        if not await service.enabled():
            raise JobFailedPermanently(
                "Facial recognition is off, so Sift didn't import the folder."
            )
        root = await _folder_of(context, service)
        await context.set_note(READING)
        listing = await _listing_of(root)
        if left_out is not None:
            await left_out.begin(context.job.id)
        total = len(listing.people)
        source = _source_of(context, root)
        beside: list[tuple[str, str]] = []
        for done, folder in enumerate(listing.people, start=1):
            await context.raise_if_canceled()
            if context.stopping() == "pause":
                raise JobPaused
            try:
                report = await service.import_person_folder(folder, source=source)
            except WeightError as error:
                raise JobFailedPermanently(_sentence(error)) from error
            tally.add(report)
            if left_out is not None:
                rows = left_out_files(report, root)
                await left_out.keep(context.job.id, rows, most=MAX_FOLDER_FILES)
                beside.extend(beside_photos(report, root))
            await context.set_note(f"Importing {done:,} of {people_counted(total)}\u2026")
            await context.report_progress(done / total)
        if left_out is not None:
            await left_out.keep(context.job.id, beside, most=2 * MAX_FOLDER_FILES)
        await context.set_progress(1.0)
        await context.set_note(tally.said())
        log.info("faces.folder.imported", folders=tally.read, added=tally.added)
    finally:
        if tally.added:
            await ask(context.queue)
        if staged and root is not None and context.stopping() != "pause":
            # nosemgrep: sift-no-file-removal-outside-delete-trash
            await asyncio.to_thread(shutil.rmtree, system_tree(root), True)


STAGED_PREFIX = "folder-of-people-"


async def _folder_of(context: JobContext, service: FaceService) -> Path:
    staged = context.payload.get("staged")
    if isinstance(staged, str):
        if not staged.startswith(STAGED_PREFIX) or Path(staged).name != staged:
            raise JobFailedPermanently("Sift doesn't have access to this folder. Choose it again.")
        return service.scratch_root() / staged
    grant_id = context.require_str("grant", "This task needs to know which folder to import.")
    within = str(context.payload.get("within") or "")
    grants = {grant.id: Path(grant.abs_path) for grant in await context.library.grants()}
    granted = grants.get(grant_id)
    if granted is None:
        raise JobFailedPermanently(
            "Sift doesn't have access to this folder anymore. Choose it again."
        )
    folder = await asyncio.to_thread(real_path, granted / within)
    if not inside(folder, granted):
        raise JobFailedPermanently("That folder isn't inside one you gave Sift.")
    return folder


_SOURCE_LENGTH = 255


def _source_of(context: JobContext, root: Path) -> str | None:
    if isinstance(context.payload.get("staged"), str):
        named = context.payload.get("named")
        if not isinstance(named, str) or not named.strip():
            return None
        return named.strip()[:_SOURCE_LENGTH]
    return root.name[:_SOURCE_LENGTH] or None


def inside(folder: Path, granted: Path) -> bool:
    return folder == granted or granted in folder.parents
