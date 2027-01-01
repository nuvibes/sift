# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pydantic import Field

from sift.kernel.wire import Wire


class RelatedCounts(Wire):
    """How many things of each kind one entity's files reach.

    Absent means "this page has no such tab" and zero is a real answer, so an empty wall and an
    absent one never look the same.
    """

    files: int | None = None
    files_bytes: int | None = None
    photo_sets: int | None = None
    loops: int | None = None
    sites_within: int | None = None
    tags_within: int | None = None
    tags: int | None = None
    people: int | None = None
    sites: int | None = None
    collections: int | None = None
    songs: int | None = None
    disagreements: int | None = None
    disagreement_boxes: list[str] = Field(default=[])
