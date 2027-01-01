# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access import AssetFilter, Repository, Viewer
from sift.kernel.access.repository.read_file_counts import WordMatches


async def every_file(
    access: Repository,
    viewer: Viewer,
    asset_filter: AssetFilter,
    *,
    hidden_only: bool = False,
    words: WordMatches | None = None,
) -> list[str]:
    return await access.visible_ids(viewer, asset_filter, hidden_only=hidden_only, words=words)
