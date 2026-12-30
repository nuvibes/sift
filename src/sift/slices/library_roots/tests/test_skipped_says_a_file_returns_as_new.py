# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Skipped card says, where Try again is chosen, what a removed file comes back without, and
the sheet it is removed in says the same."""

from __future__ import annotations

from pathlib import Path
from typing import cast

from sift.kernel.access import Role, Viewer
from sift.slices.library_roots.queue import SkippedQueue
from sift.slices.library_roots.service import LibraryService

SHEET = Path(__file__).parents[5] / "frontend/src/lib/components/DeleteDialog.svelte"


class _Counted:
    async def rejection_count(self, viewer: Viewer) -> int:
        return 2


async def test_the_card_and_the_sheet_say_all_a_removed_file_comes_back_without() -> None:
    queue = SkippedQueue(cast(LibraryService, _Counted()))
    admin = Viewer(id="admin", role=Role.ADMIN)

    summary = await queue.survey(admin)

    _, lost = summary.decision.split("A file you removed from Sift comes back as a new file, ")
    assert lost == (
        "without its tags, people, Collections, Loops, ratings, Favorites, views, sharing or "
        "anything else added to it, hiding it included."
    )
    assert lost in SHEET.read_text(encoding="utf-8")
