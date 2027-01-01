# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from sift.slices.stash_migration.tally import Tally


def counted(count: int, one: str, many: str) -> str:
    return f"1 {one}" if count == 1 else f"{count:,} {many}"


def listed(parts: Sequence[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def note_of_run(tally: Tally) -> str:
    said = (
        f"Imported {tally.scenes_matched:,} of {tally.scenes:,} files and "
        f"{tally.images_matched:,} of {tally.images:,} pictures, with "
        f"{counted(tally.people, 'Person', 'People')}, {counted(tally.sites, 'Site', 'Sites')} "
        f"and {counted(tally.tags, 'Tag', 'Tags')}."
    )
    also = [
        counted(count, one, many)
        for count, one, many in (
            (tally.marks, "Loop", "Loops"),
            (tally.saved_searches, "saved search", "saved searches"),
            (tally.collections, "Collection", "Collections"),
            (tally.pictures, "cover", "covers"),
            (
                tally.resume_points,
                "file that remembers where you left off",
                "files that remember where you left off",
            ),
        )
        if count
    ]
    if also:
        said += f" Also {listed(also)}."
    alone = [
        counted(count, one, many)
        for count, one, many in (
            (tally.people_without_files, "Person", "People"),
            (tally.sites_without_files, "Site", "Sites"),
            (tally.tags_without_files, "Tag", "Tags"),
        )
        if count
    ]
    if alone:
        one_only = tally.people_without_files + tally.sites_without_files + tally.tags_without_files
        verb = "has" if one_only == 1 else "have"
        said += f" Of those, {listed(alone)} {verb} no files in Stash either."
    moved = folders_moved(tally)
    if moved:
        said += f" {moved}"
    waiting = [
        counted(count, one, many)
        for count, one, many in (
            (tally.waiting_scenes, "file", "files"),
            (tally.waiting_images, "picture", "pictures"),
        )
        if count
    ]
    if waiting:
        carried = [
            counted(count, one, many)
            for count, one, many in (
                (tally.marks_waiting, "marker", "markers"),
                (tally.people_waiting, "Person", "People"),
                (tally.sites_waiting, "Site", "Sites"),
                (tally.tags_waiting, "Tag", "Tags"),
            )
            if count
        ]
        single = tally.waiting_scenes + tally.waiting_images == 1
        said += f" {listed(waiting)} this library doesn't have yet "
        said += "waits" if single else "wait"
        if carried:
            said += f", with {listed(carried)} on {'it' if single else 'them'}"
        said += "."
        said += (
            " Sift imports the details of each file after you import the file. See the list"
            " in Settings > Backup and restore > Migrate from Stash."
        )
    return said


def folders_moved(tally: Tally) -> str:
    parts = []
    for count, what in (
        (tally.folders_matched_since_read, "a folder in this library"),
        (tally.folders_rematched_since_read, "a different folder in this library"),
        (tally.folders_unmatched_since_read, "no folder in this library anymore"),
    ):
        if count:
            verb = "matches" if count == 1 else "match"
            parts.append(f"{count:,} of Stash's folders {verb} {what}")
    if not parts:
        return ""
    return f"Since you read the Stash database, {listed(parts)}."


def note_of_landing(files: int, tally: Tally) -> str:
    said = f"Imported what Stash kept for {counted(files, 'newly imported file', 'newly imported files')}"
    if tally.marks:
        said += f", with {counted(tally.marks, 'Loop', 'Loops')}"
    return said + "."
