# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Skipped card says, where Try again is chosen, that a removed file comes back as a new one."""

from __future__ import annotations

from typing import cast

from sift.kernel.access import Role, Viewer
from sift.slices.library_roots.queue import SkippedQueue
from sift.slices.library_roots.service import LibraryService


class _Counted:
    async def rejection_count(self, viewer: Viewer) -> int:
        return 2


async def test_the_skipped_card_says_a_removed_file_returns_new_without_its_tags() -> None:
    queue = SkippedQueue(cast(LibraryService, _Counted()))
    admin = Viewer(id="admin", role=Role.ADMIN)

    summary = await queue.survey(admin)

    assert summary.decision.endswith(
        "A file you removed from Sift comes back as a new file, without its tags."
    )
