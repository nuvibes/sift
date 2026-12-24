# SPDX-License-Identifier: AGPL-3.0-or-later
"""The facet columns of the files lacking a dimension, read as the stored column less the files
carrying it, off the counts kept of those; and Photo Sets by name off theirs."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, cast

from sift.kernel.access.constraints import (
    MEDIA_TYPES,
    NO_FILTER,
    PRESENCE_LINKS,
    AssetFilter,
    Where,
    shown_link,
)
from sift.kernel.access.kept_counts import CountsOf, kept_counts
from sift.kernel.access.photo_sets_deleting import ANY_BEING_DELETED
from sift.kernel.access.repository.asset_facets import (
    FACET_HAS,
    FACET_PRESENCE,
    LINKED_ROWS,
    PHOTO_SETS_BY_NAME,
    STORED_COLUMNS,
    STORED_PRESENCE,
)
from sift.kernel.access.repository.assets import concealed_value, facet_columns_query
from sift.kernel.access.repository.facet_column import (
    _EVERY_VALUE,
    LESS_KEPT,
    LESS_NOTHING,
    _absent_term,
    _carrying,
    _Column,
    _files_of,
    _Kept,
    _names_borne,
    _tie_order,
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
from sift.kernel.access.repository.read_file_counts import (
    _ENTITY_COUNT,
    _VIEWER_STATS,
    _Asked,
    _Count,
    _cut_to,
    _shown,
    _summed,
)
from sift.kernel.access.repository.read_folder_names import PLACES_ARM, PLACES_KEY, FolderNameCounts
from sift.kernel.access.repository.their_facets import (
    THEIR_FACETS,
    WALKED_FACETS,
    stored_for,
    walked_facet,
)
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


#: Behind a shut vault's placeholders, by (column, absent dimension): the concealed files the
#: stored Has row of the column counts that the placeholders show without it, every one of its
#: names hidden, among the files lacking the dimension as shown. Read from the viewer's concealed
#: files alone, so it costs those, not the library.
_CONCEALED_LACKING: dict[tuple[str, str], str] = {
    (facet, dimension): (
        "SELECT COUNT(*) AS files FROM viewer_assets pc"  # noqa: S608 (module constants only)
        " WHERE pc.user_id = :viewer AND pc.concealed = 1"
        f" AND EXISTS (SELECT 1 FROM {PRESENCE_LINKS[facet][0]} WHERE pl.asset_id = pc.asset_id)"
        f" AND NOT {shown_link(facet, 'pc.asset_id')}"
        f" AND NOT {shown_link(dimension, 'pc.asset_id')}"
    )
    for facet in PRESENCE_LINKS
    for dimension in PRESENCE_LINKS
}

#: `_walked_together`'s keys besides a column's own: its Has row, and the wall's counted total.
_HAS = "has:"

_TOTAL = "total:"

#: `_subtracted`'s keys, before a `_walked_together` key.
_LESS = "less:"


class LackingColumns(FacetSearch, FolderNameCounts):
    """The columns of the files lacking a dimension, off what is kept of the files carrying it."""

    async def _whole(self, marker: str) -> bool:
        """As every other marker's, but for the sets a rename makes stale, asked each time."""
        if marker not in (LINK_PLACE_WHOLE_NOW, SET_NAME_WHOLE_NOW, ENRICHED_WHOLE_NOW):
            return await super()._whole(marker)
        held = await self._db.fetch_one(marker)
        return held is not None and bool(held["done"])

    async def _stored_text(self, viewer: Viewer, facet: str, locked: bool, theirs: bool) -> str:
        """A stored column's statement; for Photo Sets its counts by name, once they hold every file
        and no set is being deleted; behind placeholders only while the viewer hides no Photo Set,
        whose name is left out."""
        kept = stored_for(STORED_COLUMNS[facet], theirs=theirs)
        if facet != "photo_sets":
            return kept
        hides = _HIDES_ONE["photo_sets"]
        if locked and await self._db.fetch_one(hides, (viewer.id,)) is not None:
            return kept
        # A count by name cannot say which of a name's files a set being deleted holds.
        if await self._db.fetch_one(ANY_BEING_DELETED) is not None:
            return kept
        if not await self._whole(SET_NAME_WHOLE_NOW):
            return kept
        return stored_for(PHOTO_SETS_BY_NAME, theirs=theirs)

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

    async def _absent(
        self, viewer: Viewer, facet: str, asset_filter: AssetFilter, asked: _Asked, locked: bool
    ) -> Where | None:
        """The presence condition a question of its absence alone leaves out, where the column is
        stored and fewer files carry the dimension than lack it, so the stored column less theirs
        is cheaper than its own; else None. Behind a shut vault's placeholders a file whose every
        name is hidden lacks it, and a Has row leaves it out, which no stored count can tell: those
        files are concealed ones, counted apart (`_CONCEALED_LACKING`)."""
        less = _absent_term(asset_filter)
        if facet in THEIR_FACETS and facet not in WALKED_FACETS and not viewer.is_admin:
            # Its walk of the files carrying the dimension would read lists of the library's.
            return None
        if less is None or not await self._stored_column(viewer, facet, NO_FILTER, None, locked):
            return None
        reveal = self._reveal_existence(viewer)
        params = self._asked_params(
            viewer, asked, reveal=reveal, limit=1, offset=0, pinned_first=False, bound={}
        )
        some = _files_of(await self._db.fetch_all(STORED_PRESENCE, params | {"presence": less.key}))
        stats = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        every, _ = _shown(stats, reveal=reveal, named=1, hidden_only=asked.hidden_only)
        return less if some < every - some else None

    async def _less_total(
        self, viewer: Viewer, column: _Column, less: Where, walked: Mapping[str, Sequence[Any]]
    ) -> int:
        """The wall's total for a column read as the stored one less some files: every file less
        those, off their kept count or counted in the walk of them (`_subtracted`)."""
        stats = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        reveal = self._reveal_existence(viewer)
        every, _ = _shown(stats, reveal=reveal, named=1, hidden_only=column.asked.hidden_only)
        if column.less_from == LESS_NOTHING:
            return every
        if column.less_from == LESS_KEPT:
            asked = column.params | {"presence": less.key}
            return every - _files_of(await self._db.fetch_all(STORED_PRESENCE, asked))
        return every - _files_of(walked[_LESS + _TOTAL])

    async def _subtracted(self, viewer: Viewer, columns: Sequence[_Column]) -> dict[str, list[Any]]:
        """What the files a question leaves out hold, for columns read as the stored ones less them
        (`_absent`, `_others`), all of one filter: each column, its Has row and their total, in one
        walk of those files, under `_LESS` keys."""
        less = cast(Where, columns[0].less)
        # Those of the other kinds are looked for among anybody else's own files.
        theirs = columns[0].theirs and less.key == "media_type"
        where, bound = _carrying(less, theirs=theirs)
        arms: list[tuple[str, str, str, str]] = []
        keys: list[str] = []
        placed = [column for column in columns if column.facet == "in"]
        for column in columns:
            if column in placed:
                continue
            joins, value = walked_facet(column.facet, theirs=theirs)
            keys.append(_LESS + column.facet)
            arms.append((joins, value, column.label, concealed_value(column.facet)))
            if column.facet in FACET_PRESENCE:
                keys.append(_LESS + _HAS + column.facet)
                arms.append(("", "'any'", "", FACET_HAS[column.facet]))
        keys.append(_LESS + _TOTAL)
        params: dict[str, object] = {}
        for column in columns:
            params |= column.params
        params |= bound | {"limit": _EVERY_VALUE}
        params |= {f"column_{n}": key for n, key in enumerate(keys)}
        also = PLACES_ARM if placed else ""
        held = facet_columns_query(where, arms, total=True, theirs=theirs, also=also)
        if placed:
            params[PLACES_KEY] = _LESS + "in"
        rows = await self._db.fetch_held(held, params)
        walked: dict[str, list[Any]] = {key: [] for key in (*keys, *(_LESS + "in" for _ in placed))}
        for row in rows:
            walked[str(row["facet_key"])].append(row)
        for column in placed:
            borne = _names_borne(viewer, column.folders, spelled=True)
            walked[_LESS + "in"] = await self._named_by_place(walked[_LESS + "in"], borne)
        return walked

    async def _others(
        self,
        viewer: Viewer,
        facet: str,
        asset_filter: AssetFilter,
        stored: Sequence[_Count | None],
        asked: _Asked,
        locked: bool,
    ) -> Where | None:
        """The kinds a question of kinds alone leaves out, where the column is stored and they hold
        fewer files than it keeps, and than an admin's links could give it a value, so the stored
        column less theirs is cheaper than its own; else None."""
        kinds = _cut_to(asset_filter, "media")
        if kinds is None or len(stored) != 1:
            return None
        if not await self._stored_column(viewer, facet, NO_FILTER, None, locked):
            return None
        reveal = self._reveal_existence(viewer)
        hidden_only = asked.hidden_only
        kept, _ = _shown(stored[0], reveal=reveal, named=1, hidden_only=hidden_only)
        stats = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        # While their counts refill they read low, and what the other kinds hold would not.
        if stats is None or stats["refilling"]:
            return None
        every, _ = _shown(stats, reveal=reveal, named=1, hidden_only=hidden_only)
        if every >= 2 * kept:
            return None
        if viewer.is_admin and facet in LINKED_ROWS:
            most = {"most": every - kept}
            if int((await self._db.fetch_all(LINKED_ROWS[facet], most))[0]["n"]) < every - kept:
                return None
        return Where("media_type", tuple(sorted(MEDIA_TYPES - kinds)))

    async def _lacking_count(
        self, viewer: Viewer, asset_filter: AssetFilter, locked: bool
    ) -> _Count | None:
        """How many files lack a dimension, asked alone: every file less those carrying it, off
        the kept counts; None for any other question. Behind placeholders a file whose every name
        is hidden lacks it, so the counts say it only while the viewer hides none."""
        less = _absent_term(asset_filter)
        if less is None:
            return None
        hides = _HIDES_ONE[less.key.removeprefix("has_")]
        if locked and await self._db.fetch_one(hides, (viewer.id,)) is not None:
            return None
        stats = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        # Each set of counts comes back on its own while they refill.
        if stats is None or stats["refilling"]:
            return None
        some = await self._db.fetch_one(_ENTITY_COUNT, (viewer.id, less.key, "any"))
        held = _summed([some])
        return {name: int(stats[name]) - held[name] for name in held}

    async def _by_complement(
        self,
        viewer: Viewer,
        column: _Column,
        size: int,
        given: tuple[Sequence[Any], Sequence[Any]],
    ) -> tuple[list[dict[str, Any]], int | None]:
        """A column read as the stored column less the same column of the files it leaves out, with
        the files carrying the dimension at all for a presence facet, the same way; `given` holds
        those two of the files left out (`_subtracted`)."""
        facet, params = column.facet, column.params
        kept = await self._stored_text(viewer, facet, column.locked, column.theirs)
        every = await self._db.fetch_all(kept, params | {"limit": _EVERY_VALUE})
        left = {_tie_order(facet, str(row["facet_value"])): int(row["files"]) for row in given[0]}
        has: int | None = None
        if facet in FACET_PRESENCE:
            asked = params | {"presence": "has_" + facet}
            some = await self._db.fetch_all(STORED_PRESENCE, asked)
            has = _files_of(some) - _files_of(given[1])
        less = [
            (int(row["files"]) - left.get(_tie_order(facet, value), 0), value, row)
            for row in every
            for value in (str(row["facet_value"]),)
        ]
        less = sorted(
            (one for one in less if one[0] > 0),
            key=lambda one: (-one[0], _tie_order(facet, one[1])),
        )
        rows: list[dict[str, Any]] = [
            {
                "facet_value": value,
                "files": files,
                **({"facet_label": row["facet_label"]} if column.label else {}),
            }
            for files, value, row in less[:size]
        ]
        return rows, has
