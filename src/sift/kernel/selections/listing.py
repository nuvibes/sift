# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every file a wall shows one viewer, in one read: the ids of the files its total counts.

One statement is one moment of the library, so the list is the wall as it stood. Pages read one
after another would each be a later one.
"""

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
    """The ids of every file the wall asked for shows this viewer, newest first. Read from the
    same decision and the same rows as the wall's total (`Repository.visible_assets`)."""
    return await access.visible_ids(viewer, asset_filter, hidden_only=hidden_only, words=words)
