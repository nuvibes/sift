# SPDX-License-Identifier: AGPL-3.0-or-later
"""The facet columns of the files lacking a dimension, read as the stored column less the files
carrying it, off the counts kept of those; and Photo Sets by name off theirs."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sift.kernel.access.constraints import NO_FILTER, PRESENCE_LINKS, AssetFilter, Where
from sift.kernel.access.kept_counts import CountsOf, kept_counts
from sift.kernel.access.photo_sets_deleting import ANY_BEING_DELETED
from sift.kernel.access.repository.asset_facets import PHOTO_SETS_BY_NAME
from sift.kernel.access.repository.facet_column import (
    _EVERY_VALUE,
    LESS_KEPT,
    LESS_NOTHING,
    _absent_term,
    _Column,
    _Kept,
)
from sift.kernel.access.repository.facets_carrying import (
    CARRYING_COLUMNS,
    CARRYING_FILLED,
    CARRYING_FOLDERS,
    CARRYING_PRESENCE,
    CARRYING_WHOLE,
    FOLDERS_COUNTED,
)
from sift.kernel.access.repository.read_facet_search import FacetSearch
from sift.kernel.access.repository.read_folder_names import FolderNameCounts
from sift.kernel.access.repository.their_facets import stored_for
from sift.kernel.access.viewer import Viewer
from sift.kernel.access.visibility_by_media import (
    ENRICHED_WHOLE_NOW,
    LINK_PLACE_WHOLE_NOW,
    SET_NAME_WHOLE_NOW,
)
from sift.kernel.access.visibility_by_thing import ANY_THING
from sift.kernel.sql_splice import splice

#: Whether a viewer hides any one thing of a dimension: behind placeholders a Has row leaves out a
#: file whose every name of it is hidden, so with none hidden it is the stored count.
_HIDES_ONE: dict[str, str] = {
    dimension: f"SELECT 1 FROM {kind}_user_state WHERE user_id = ? AND hidden = 1 LIMIT 1"  # noqa: S608
    for dimension, (_link, kind) in PRESENCE_LINKS.items()
}

#: Whether any file shown to a viewer carries a dimension at all (`has_<dimension>`).
_ANY_CARRIES = splice(
    "SELECT 1 FROM {{KEPT}} WHERE user_id = ?1 AND kind = ?2 AND object_id = 'any' AND permitted > 0",
    KEPT=kept_counts(CountsOf.THING, "permitted", reader="?1", kind="?2", object_id="'any'"),
)


class LackingColumns(FacetSearch, FolderNameCounts):
    """The columns of the files lacking a dimension, off what is kept of the files carrying it."""

    async def _whole(self, marker: str) -> bool:
        """As every other marker's, but for the sets a rename makes stale, asked each time."""
        if marker not in (LINK_PLACE_WHOLE_NOW, SET_NAME_WHOLE_NOW, ENRICHED_WHOLE_NOW):
            return await super()._whole(marker)
        held = await self._db.fetch_one(marker)
        return held is not None and bool(held["done"])

    async def _sets_by_name(self, viewer: Viewer, column: _Column) -> str:
        """A column's own statement, or for the stored Photo Sets column its counts by name, once
        they hold every file and no set is being deleted; behind placeholders only while the viewer
        hides no Photo Set, whose name is left out."""
        if column.facet != "photo_sets" or column.walks:
            return column.query
        hides = _HIDES_ONE["photo_sets"]
        if column.locked and await self._db.fetch_one(hides, (viewer.id,)) is not None:
            return column.query
        # A count by name cannot say which of a name's files a set being deleted holds.
        if await self._db.fetch_one(ANY_BEING_DELETED) is not None:
            return column.query
        if not await self._whole(SET_NAME_WHOLE_NOW):
            return column.query
        return stored_for(PHOTO_SETS_BY_NAME, theirs=column.theirs)

    async def _lacked(
        self, viewer: Viewer, facet: str, asset_filter: AssetFilter, locked: bool
    ) -> _Kept | None:
        """How a stored column is read for the files lacking a dimension, asked alone, with no walk:
        less what the files carrying it hold, where that is kept (`CARRYING_COLUMNS`), or less
        nothing where none does; else None. Behind placeholders a file whose every name is hidden
        lacks it, so the kept counts say it only while the viewer hides none."""
        less = _absent_term(asset_filter)
        if less is None or not await self._stored_column(viewer, facet, NO_FILTER, None, locked):
            return None
        if await self._db.fetch_one(_ANY_CARRIES, (viewer.id, less.key)) is None:
            return _Kept(less=less, less_from=LESS_NOTHING)
        if less.key not in CARRYING_COLUMNS:
            return None
        if facet not in CARRYING_COLUMNS[less.key] and "has_" + facet != less.key:
            return None
        if not await self._whole(CARRYING_WHOLE):
            return None
        if facet in CARRYING_FILLED and not await self._whole(CARRYING_FILLED[facet]):
            return None
        hides = _HIDES_ONE[less.key.removeprefix("has_")]
        if locked and await self._db.fetch_one(hides, (viewer.id,)) is not None:
            return None
        return _Kept(less=less, less_from=LESS_KEPT)

    async def _carried_rows(
        self, column: _Column, less: Where
    ) -> tuple[Sequence[Any], Sequence[Any]]:
        """The column and its Has row over the files carrying a dimension, off the counts kept of
        them (`CARRYING_COLUMNS`), every value."""
        if column.less_from == LESS_NOTHING:
            return [], []
        under = column.params | {"thing": ANY_THING, "limit": _EVERY_VALUE}
        kept = stored_for(CARRYING_COLUMNS[less.key][column.facet], theirs=column.theirs)
        rows = await self._db.fetch_all(kept, under)
        presence = CARRYING_PRESENCE[less.key].get(column.facet)
        return rows, [] if presence is None else await self._db.fetch_all(presence, under)

    async def _folders_lacking(
        self, viewer: Viewer, column: _Column, less: Where, rows: Sequence[Any]
    ) -> list[Any]:
        """The folder column from its `rows` by name, a name of one folder at the top counted by
        that folder's own files less those carrying the dimension (`_folder_rows`)."""
        none = column.less_from == LESS_NOTHING
        binds = {"hidden_only": column.params["hidden_only"], "thing": ANY_THING}
        return await self._folder_rows(
            viewer,
            column.asset_filter,
            column.asked.hidden_only,
            column.size,
            read=rows,
            folders=column.folders,
            apart=(FOLDERS_COUNTED if none else CARRYING_FOLDERS[less.key], binds),
        )
