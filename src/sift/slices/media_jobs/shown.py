# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which of the files the queue's rows are about a user may be shown by name."""

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.job_lines import RowLines, lines_for
from sift.kernel.db import Database
from sift.kernel.jobs import Job


class Shown:
    """Which files the viewer may be shown by name: seen by them, and not held in their vault."""

    def __init__(self, access: Repository | None, viewer: Viewer) -> None:
        self._access = access
        self._viewer = viewer

    async def of(self, asset_ids: Sequence[str]) -> set[str]:
        if self._access is None or not asset_ids:
            return set()
        standing = await self._access.standing_of(self._viewer, asset_ids)
        return {asset_id for asset_id, concealed in standing.items() if not concealed}

    async def lines(self, database: Database | None, jobs: Sequence[Job]) -> dict[str, RowLines]:
        """What each of these rows names, for this viewer."""
        return await lines_for(
            database, self._access, self._viewer, {job.id: job.payload for job in jobs}
        )
