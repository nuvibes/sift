# SPDX-License-Identifier: AGPL-3.0-or-later
"""Importing a folder of people as a task: one folder per person, read by Sift from its path.

The folder is read here, off any request, a person at a time: a gallery of hundreds of people is
an hour of face reading, and a request holding it open would freeze the window that sent it. What each
person's folder gave is held as it is read, so a stopped import keeps what landed.
"""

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

#: Importing a folder of people (`import_folder`), queued by both of the import's doors.
FACE_FOLDER_IMPORT = "face_folder_import"

#: The most pictures one import may hold, and the most bytes: either alone is bypassable (one
#: enormous file, or a hundred thousand tiny ones that each cost a round of face detection).
MAX_FOLDER_FILES = 20_000
MAX_FOLDER_BYTES = 8_000_000_000

#: The note while the folder is counted, before the first person is read.
READING = "Reading the folder\u2026"

#: How many folders the closing sentence names before it counts the rest.
NAMED_FOLDERS = 5

#: Each reason a photo was left out, worded to follow its count ("347 facing away"), or a count of
#: photos ("347 photos facing away").
#: `BESIDE_WORDS` has the reasons that aren't a photo's.
LEFT_OUT_WORDS: dict[Finding, str] = {
    Finding.NO_FACE: "with no face",
    Finding.UNREADABLE: "that can't be read",
    Finding.SEVERAL_FACES: "with more than one face",
    Finding.TOO_SMALL: "too small",
    Finding.TOO_BLURRED: "too blurred",
    Finding.TURNED_AWAY: "facing away",
    Finding.RUNS_OFF_EDGE: "cut off at the edge",
    Finding.ODD_ONE_OUT: "looking like someone else",
    Finding.NEAR_DUPLICATE: "almost the same as another",
}

#: What else a report lists, for one and for several, in the order it says them.
BESIDE_WORDS: dict[Finding, tuple[str, str]] = {
    Finding.NOT_A_PHOTO: (
        "file that isn't a photo Sift can read",
        "files that aren't photos Sift can read",
    ),
    Finding.NO_PHOTOS: ("folder with no photos", "folders with no photos"),
    Finding.NONE_USABLE: ("folder with no usable photos", "folders with no usable photos"),
    Finding.BELOW_MINIMUM: (
        f"folder with fewer than {tuning.MIN_REFERENCES} usable photos",
        f"folders with fewer than {tuning.MIN_REFERENCES} usable photos",
    ),
}


def worded(reason: Finding, count: int = 1) -> str:
    """A reason's words in the report after its count, its own name where it has none."""
    if reason in BESIDE_WORDS:
        one, several = BESIDE_WORDS[reason]
        return one if count == 1 else several
    return LEFT_OUT_WORDS.get(reason, reason.value.replace("_", " "))


def headed(reason: Finding, count: int) -> str:
    """A reason's words after its count where it stands alone, over its files: of what as well."""
    if reason in BESIDE_WORDS:
        return worded(reason, count)
    return f"{'photo' if count == 1 else 'photos'} {worded(reason)}"


def _named(names: list[str]) -> str:
    """The first few of these folders by name, and how many more."""
    named = names[:NAMED_FOLDERS]
    more = len(names) - len(named)
    return and_then([*named, f"{more:,} more"] if more else named)


def folder_to_check(report: PersonReport) -> Finding | None:
    """Why a person's folder is worth going back to, or None where it gave enough photos."""
    if report.already:
        return None
    if not report.candidates:
        return Finding.NO_PHOTOS
    if not report.usable:
        return Finding.NONE_USABLE
    return Finding.BELOW_MINIMUM if Finding.BELOW_MINIMUM in report.findings else None


@dataclass(frozen=True, slots=True)
class FolderListing:
    """The people's folders under the chosen one, and what they hold."""

    people: list[Path]
    pictures: int
    size: int


def read_folder(root: Path) -> FolderListing:
    """List the people's folders and count their pictures. Reads the disk: call it off the loop.

    Counted up to the caps and no further, so a folder far past them is refused without every
    picture in it being looked at.
    """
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
    """The sentence a folder past either cap is refused with, or None when it is within both."""
    if listing.pictures > MAX_FOLDER_FILES:
        return (
            f"That folder holds more than {MAX_FOLDER_FILES:,} pictures, more than Sift imports in "
            "one go. Import the folder in parts."
        )
    if listing.size > MAX_FOLDER_BYTES:
        return (
            f"That folder holds more than {size_said(MAX_FOLDER_BYTES)} of pictures, more than "
            "Sift imports in one go. Import the folder in parts."
        )
    return None


def _sentence(error: WeightError) -> str:
    """A model's refusal, written to stand inside another sentence, as one of its own."""
    said = str(error).rstrip(".")
    return f"{said[:1].upper()}{said[1:]}."


async def _listing_of(root: Path) -> FolderListing:
    """The folder's listing, or the import refused where it cannot be read or is past a cap."""
    try:
        listing = await asyncio.to_thread(read_folder, root)
    except OSError as error:
        raise JobFailedPermanently(
            f"Sift couldn't read the folder {root}. Check that it's still there."
        ) from error
    refused = over_the_caps(listing)
    if refused:
        raise JobFailedPermanently(refused)
    return listing


@dataclass(slots=True)
class Tally:
    """What the import has done so far, added to a person at a time."""

    #: Folders read, and the people among them whose folder gave a face.
    read: int = 0
    people: int = 0
    added: int = 0
    left_out: Counter[Finding] = field(default_factory=Counter)
    #: Files in the people's folders that are no photo.
    not_photos: int = 0
    #: Kept for their person though turned past the bar's angle, never compared with anybody.
    turned: int = 0
    #: The folders to go back to, by why.
    to_check: dict[Finding, list[str]] = field(default_factory=dict)
    #: Folders an earlier import read whole, passed over without a picture read.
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
        """The import's report: the faces kept, from how many people, the photos left out and
        why, and the folders worth going back to with what to add to them."""
        faces = "1 face" if self.added == 1 else f"{self.added:,} faces"
        parts = [
            f"Kept {faces} from {people_counted(self.people)}."
            if self.added
            else "No new faces were kept."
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
        """The folders to go back to, each named under its reason, and what to add and why."""
        said: list[str] = []
        for reason in BESIDE_WORDS:
            names = self.to_check.get(reason, [])
            if names:
                said.append(f"{len(names):,} {worded(reason, len(names))}: {_named(names)}.")
        if said:
            one = sum(map(len, self.to_check.values())) == 1
            whom = "that person, alone" if one else "those people, each alone"
            said.append(
                f"Sift recognizes a person more reliably from {tuning.MIN_REFERENCES} or more "
                f"usable photos, so add clear photos of {whom} and facing the camera."
            )
        return said


def left_out_files(report: PersonReport, root: Path) -> list[tuple[str, str]]:
    """Each picture of a person's folder that was left out, as `(path inside the chosen folder,
    reason)`."""
    rows: list[tuple[str, str]] = []
    for item in report.candidates:
        reason = item.left_out_for
        if reason is not None:
            rows.append((_inside(item.path, root), reason.value))
    return rows


def beside_photos(report: PersonReport, root: Path) -> list[tuple[str, str]]:
    """The rest of what a report counts, as `left_out_files` has the photos: the files that are
    no photo, and the person's own folder where it is one to check."""
    rows = [(_inside(path, root), Finding.NOT_A_PHOTO.value) for path in report.not_photos]
    why = folder_to_check(report)
    return [*rows, (report.name, why.value)] if why else rows


def _inside(path: Path, root: Path) -> str:
    """A picture's path inside the chosen folder, or its name where a link led outside it."""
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
    """Read a folder of people and hold each person's faces as facial fingerprints.

    The payload names the folder by ids, never by a path: `grant` and `within` for a folder inside
    one Sift has been given, checked again here, or `staged` for the copy of a browser's upload,
    removed when the task ends for good (kept through a pause, which runs it again from the start:
    a person already held adds nothing the second time). `ask` queues the pass over facial
    fingerprints, asked for whenever anything landed, a stopped import included. `left_out` keeps
    which pictures the report counts.
    """
    staged = context.payload.get("staged")
    tally = Tally()
    root: Path | None = None
    try:
        if not await service.enabled():
            raise JobFailedPermanently(
                "Face recognition is turned off, so the folder wasn't imported."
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
            # Last and past the photos' own cap, so no photo's row is crowded out.
            await left_out.keep(context.job.id, beside, most=2 * MAX_FOLDER_FILES)
        await context.set_progress(1.0)
        await context.set_note(tally.said())
        log.info("faces.folder.imported", folders=tally.read, added=tally.added)
    finally:
        if tally.added:
            await ask(context.queue)
        if staged and root is not None and context.stopping() != "pause":
            # A copy of a browser's upload under Sift's own cache, made for this task alone.
            # nosemgrep: sift-no-file-removal-outside-delete-trash
            await asyncio.to_thread(shutil.rmtree, system_tree(root), True)


#: The name a staged upload's folder is given under the scratch folder (`FaceService.scratch_root`).
STAGED_PREFIX = "folder-of-people-"


async def _folder_of(context: JobContext, service: FaceService) -> Path:
    """The folder this task reads, from the ids its payload carries.

    A granted folder is resolved and confined again, as the route did: the grant may have been
    given back, or the folder replaced by a link elsewhere, since the press.
    """
    staged = context.payload.get("staged")
    if isinstance(staged, str):
        if not staged.startswith(STAGED_PREFIX) or Path(staged).name != staged:
            raise JobFailedPermanently(
                "Sift doesn't have the folder for this import. Choose the folder again."
            )
        return service.scratch_root() / staged
    grant_id = context.require_str("grant", "This task needs to know which folder to import.")
    within = str(context.payload.get("within") or "")
    grants = {grant.id: Path(grant.abs_path) for grant in await context.library.grants()}
    granted = grants.get(grant_id)
    if granted is None:
        raise JobFailedPermanently(
            "Sift no longer has the folder this import was reading. Choose the folder again."
        )
    folder = await asyncio.to_thread(real_path, granted / within)
    if not inside(folder, granted):
        raise JobFailedPermanently("That folder isn't inside one you gave Sift.")
    return folder


#: The longest folder name an entry keeps as where it came from.
_SOURCE_LENGTH = 255


def _source_of(context: JobContext, root: Path) -> str | None:
    """The folder of people's own name, which every entry it brings says it came from: the
    granted folder's last part, or the name a browser's upload was chosen by (its copy under the
    cache is named for the task). None where an upload of several folders named none."""
    if isinstance(context.payload.get("staged"), str):
        named = context.payload.get("named")
        if not isinstance(named, str) or not named.strip():
            return None
        return named.strip()[:_SOURCE_LENGTH]
    return root.name[:_SOURCE_LENGTH] or None


def inside(folder: Path, granted: Path) -> bool:
    """Whether a resolved folder is the granted one or sits under it."""
    return folder == granted or granted in folder.parents
