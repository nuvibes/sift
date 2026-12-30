# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every file a wall shows one viewer, in one read: the ids of the files its total counts.

One statement is one moment of the library, so the list is the wall as it stood. Pages read one
after another would each be a later one.
"""

from __future__ import annotations

from sift.kernel.access import DEFAULT_SORT, AssetFilter, Repository, Viewer
from sift.kernel.access.repository.asset_positions import their_ids_query
from sift.kernel.access.repository.read_file_counts import WordMatches, _Asked, _asks_rows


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
    asked = _Asked(DEFAULT_SORT, None, None, None, hidden_only, False, None)
    page = await access._page_of(viewer, asked, asset_filter, words, limit=1, offset=0, after=None)
    if page is None:
        return []
    theirs = not viewer.is_admin and _asks_rows(page.asset_filter.where)
    # nosemgrep: sift-no-string-built-sql (the filter's own text and module constants)
    row = await access._db.fetch_one(
        their_ids_query(page.count_where, theirs=theirs),
        access._asked_params(
            viewer,
            asked,
            reveal=page.reveal,
            limit=1,
            offset=0,
            pinned_first=False,
            bound=page.count_bound,
        ),
    )
    listed = "" if row is None else str(row["ids"] or "")
    return sorted(listed.split(","), reverse=True) if listed else []
