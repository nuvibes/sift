# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Tally:
    tags: int = 0
    tags_filed_under_a_parent: int = 0
    tags_with_several_parents: list[str] = field(default_factory=list)
    sites: int = 0
    people: int = 0
    people_without_files: int = 0
    sites_without_files: int = 0
    tags_without_files: int = 0
    scenes: int = 0
    scenes_matched: int = 0
    images: int = 0
    images_matched: int = 0
    images_in_zips: int = 0
    matched_by_place: int = 0
    matched_by_oshash: int = 0
    matched_by_fingerprint: int = 0
    ratings: int = 0
    o_counts: int = 0
    viewed: int = 0
    resume_points: int = 0
    time_watched: int = 0
    photo_sets: int = 0
    collections: int = 0
    pictures: int = 0
    pictures_not_found: int = 0
    zip_pictures_matched: int = 0
    favorites: int = 0
    entity_ratings: int = 0
    links: dict[str, int] = field(default_factory=dict)
    file_links: dict[str, int] = field(default_factory=dict)
    scene_box_ids: int = 0
    marks: int = 0
    marks_from_moments: int = 0
    marks_not_here: int = 0
    marks_refused: int = 0
    marks_waiting: int = 0
    saved_searches: int = 0
    filters_not_brought: list[str] = field(default_factory=list)
    waiting_scenes: int = 0
    waiting_images: int = 0
    people_waiting: int = 0
    sites_waiting: int = 0
    tags_waiting: int = 0
    waiting: list[dict[str, Any]] = field(default_factory=list)
    not_done: list[str] = field(default_factory=list)
    folders_matched_since_read: int = 0
    folders_rematched_since_read: int = 0
    folders_unmatched_since_read: int = 0


def moved_since_read(tally: Tally, read: Mapping[str, str], now: Mapping[str, str]) -> None:
    tally.folders_matched_since_read = sum(1 for stash in now if stash not in read)
    tally.folders_rematched_since_read = sum(
        1 for stash, here in now.items() if stash in read and read[stash] != here
    )
    tally.folders_unmatched_since_read = sum(1 for stash in read if stash not in now)
