# SPDX-License-Identifier: AGPL-3.0-or-later
"""The facet columns under a wall of files: each column decided from the stored counts, then read
from the counts kept for it, from the stored column less another, or from the files the filter
keeps, the columns of one filter walked together."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any, cast

from sift.kernel.access.constraints import (
    MEDIA_TYPES,
    NO_FILTER,
    PERSON_COLUMNS,
    PRESENCE_LINKS,
    AssetFilter,
    FolderDepth,
    Where,
)
from sift.kernel.access.kept_counts import CountsOf, kept_counts
from sift.kernel.access.repository.asset_facets import (
    BY_THING_COLUMNS,
    BY_THING_PRESENCE,
    BY_VIEWED_COLUMNS,
    BY_VIEWED_PRESENCE,
    BY_VIEWED_TOTAL,
    FACET_HAS,
    FACET_PRESENCE,
    FOLDERS_SHOWN,
    KEPT_FILLED_LATER,
    LINKED_ROWS,
    PRESENCE_WORDS,
    STORED_PRESENCE,
)
from sift.kernel.access.repository.assets import (
    DEFAULT_SORT,
    FACET_LABELS,
    concealed_value,
    facet_columns_query,
    facet_query,
)
from sift.kernel.access.repository.facet_column import (
    _EVERY_VALUE,
    LESS_NOTHING,
    LESS_WALKED,
    _asks_presence,
    _Column,
    _counts_below,
    _counts_total,
    _files_of,
    _from_its_links,
    _has_is_kept,
    _Kept,
    _lists_its_files,
    _marked_files,
    _marked_rest,
    _names_borne,
    _only_opened,
    _part_way,
    _read_as,
    _read_size,
    _shown_folders,
    _told_apart,
    _unlimited,
    sharing_apart,
)
from sift.kernel.access.repository.facets_by_kind import BY_KIND_COLUMNS, BY_KIND_PRESENCE
from sift.kernel.access.repository.read_facet_search import HIDES_A_FOLDER
from sift.kernel.access.repository.read_facets_lacking import (
    _CONCEALED_LACKING,
    _HAS,
    _HIDES_ONE,
    _LESS,
    _TOTAL,
    LackingColumns,
)
from sift.kernel.access.repository.read_file_counts import (
    _VIEWER_STATS,
    WordMatches,
    _Asked,
    _constrains,
    _Count,
    _cut_to,
    _narrowed,
    _shown,
)
from sift.kernel.access.repository.read_folder_names import (
    PLACES_ARM,
    PLACES_KEY,
)
from sift.kernel.access.repository.their_facets import (
    WALKED_FACETS,
    stored_for,
    walked_facet,
)
from sift.kernel.access.repository.views import FacetCount, Folder
from sift.kernel.access.shared_files import sharing_counts
from sift.kernel.access.viewer import Viewer
from sift.kernel.paging import MAX_PAGE_SIZE

#: Which partition each facet column counts, by the kind its counts are kept under.
_PARTITION_COLUMNS = {"media": "media"}


def _carries_any(kind: str) -> str:
    kept = kept_counts(CountsOf.THING, "permitted", reader="?1", kind=f"'{kind}'")
    # Module constants only.
    return f"SELECT 1 FROM {kept} WHERE user_id = ?1 AND kind = '{kind}' AND permitted > 0 LIMIT 1"  # noqa: S608


#: Whether any file shown to a viewer carries a dimension, off the counts kept of each thing.
_CARRIES_ANY: dict[str, str] = {
    dimension: _carries_any("username" if kind == "site" else kind)
    for dimension, (_link, kind) in PRESENCE_LINKS.items()
}

#: Behind those placeholders, the concealed files of some kinds (NULL: any) whose every name of a
#: dimension is hidden: what a kept count of the files carrying it holds and its Has row does not.
_CONCEALED_UNNAMED: dict[str, str] = {
    dimension: _CONCEALED_LACKING[dimension, dimension]  # noqa: S608 (module constants only)
    + " AND (:kinds IS NULL OR EXISTS (SELECT 1 FROM assets pa WHERE pa.id = pc.asset_id"
    " AND pa.media_type IN (SELECT value FROM json_each(:kinds))))"
    for dimension in PRESENCE_LINKS
}

#: The columns only some files have a value in, by a link or a measure of their own, and the
#: condition that is every file that could have one, a list read off an index. Where those are few
#: against the files kept, they are listed first (`_linked_first`); any other file has no value.
_ONLY_LINKED = {
    **{word: "carries_" + word for word in PERSON_COLUMNS},
    "usernames": "carries_usernames",
    "artists": "carries_artists",
    **{word: "carries_" + word for word in ("duration", "left_out", "network")},
}


def _none_shown(stored: Sequence[_Count | None], reveal: int, hidden_only: bool) -> bool:
    """Whether a stored count says the question reaches no file the viewer is shown."""
    return 0 in (_shown(row, reveal=reveal, named=1, hidden_only=hidden_only)[0] for row in stored)


class FileFacets(LackingColumns):
    """The facet columns of a wall of files."""

    async def facet_counts(
        self,
        viewer: Viewer,
        facet: str,
        *,
        asset_filter: AssetFilter = NO_FILTER,
        hidden_only: bool = False,
        limit: int = 24,
        words: WordMatches | None = None,
    ) -> list[FacetCount]:
        """How many of the files this query reaches carry each value of one dimension, from the
        statement that decides what those files are, or for a question that narrows nothing from
        the stored counts kept by the same rules; a concealed value is absent, never a zero."""
        column = await self._column(viewer, facet, asset_filter, hidden_only, limit, words)
        if column.links_first:
            column = _from_its_links(column)
        together = column.placed or (column.walks and facet in WALKED_FACETS)
        walked = await self._walked_together(column.where, [column]) if together else {}
        return await self._answered(viewer, column, walked)

    async def facet_columns(
        self,
        viewer: Viewer,
        facets: Sequence[str],
        *,
        asset_filter: AssetFilter = NO_FILTER,
        hidden_only: bool = False,
        limit: int = 24,
        words: WordMatches | None = None,
    ) -> dict[str, list[FacetCount]]:
        """`facet_counts` of several dimensions together, each the same answer: the columns that
        group the files the filter keeps read them in one walk, not one walk each."""
        columns = [
            await self._column(viewer, facet, asset_filter, hidden_only, limit, words)
            for facet in dict.fromkeys(facets)
        ]
        walked: dict[str, Sequence[Any]] = {}
        groups: dict[tuple[str, str], list[_Column]] = {}
        riders: list[tuple[tuple[str, str], _Column]] = []
        for column in columns:
            if column.walks or _asks_presence(column) or _counts_total(column):
                key = (column.where, _unlimited(column.params))
                if column.links_first:
                    riders.append((key, column))
                else:
                    groups.setdefault(key, []).append(column)
        # A column read from its own links joins a walk of the same files the panel makes anyway:
        # an arm over the files already kept, not a statement that keeps them again.
        alone: set[str] = set()
        for key, column in riders:
            if key in groups:
                groups[key].append(column)
            else:
                alone.add(column.facet)
        columns = [_from_its_links(one) if one.facet in alone else one for one in columns]
        for (where, _), together in groups.items():
            walked |= await self._walked_together(where, together)
        # The columns read as the stored ones less the files carrying a dimension share one walk.
        less = [
            column
            for column in columns
            if column.less is not None and column.less_from == LESS_WALKED and not column.empty
        ]
        if less:
            walked |= await self._subtracted(viewer, less)
        return {column.facet: await self._answered(viewer, column, walked) for column in columns}

    async def _walked_together(
        self, where: str, columns: Sequence[_Column]
    ) -> dict[str, list[Any]]:
        """The rows of every walking column, Has row and counted total of `columns`, which share
        one filter, from one statement over the files it keeps, by the key each arm names."""
        arms: list[tuple[str, str, str, str]] = []
        keys: list[str] = []
        for column in columns:
            joins, value = walked_facet(column.facet, theirs=column.theirs)
            if column.walks and not column.placed:
                keys.append(column.facet)
                arms.append((joins, value, column.label, concealed_value(column.facet)))
            if _asks_presence(column):
                _, kept = FACET_PRESENCE[column.facet]
                keys.append(_HAS + column.facet)
                has = FACET_HAS[column.facet] + (kept if column.locked else "")
                arms.append(("", "'any'", "", has))
        if any(_counts_total(column) for column in columns):
            keys.append(_TOTAL)
        params: dict[str, object] = {}
        for column in columns:
            params |= column.params
        params |= {f"column_{n}": key for n, key in enumerate(keys)}
        params["limit"] = max(int(cast(int, column.params["limit"])) for column in columns)
        theirs = columns[0].theirs
        placed = [column.facet for column in columns if column.placed]
        also = PLACES_ARM if placed else ""
        held = facet_columns_query(where, arms, total=_TOTAL in keys, theirs=theirs, also=also)
        if placed:
            params[PLACES_KEY] = placed[0]
        rows = await self._db.fetch_held(held, params)
        walked: dict[str, list[Any]] = {key: [] for key in (*keys, *placed)}
        for row in rows:
            walked[str(row["facet_key"])].append(row)
        return walked

    async def _column(
        self,
        viewer: Viewer,
        facet: str,
        asset_filter: AssetFilter,
        hidden_only: bool,
        limit: int,
        words: WordMatches | None,
    ) -> _Column:
        """How one column is read: decided from the stored counts, not yet read."""
        reveal = self._reveal_existence(viewer)
        asked = _Asked(DEFAULT_SORT, None, None, None, hidden_only, False, None)
        opened = words is None and _only_opened(asset_filter)
        # Placeholders behind a shut vault: a hidden name is left out, its files still counted.
        locked = reveal == 1 and not self._reveal_named(viewer)
        stored, whole, asset_filter = await self._counted(viewer, asset_filter, asked, locked)
        empty = _none_shown(stored, reveal, hidden_only)
        links_first = await self._links_first(viewer, facet, stored if whole else [], asked)
        # A column the filter itself splits by, under nothing else: the stored column, cut.
        cut = _cut_to(asset_filter, _PARTITION_COLUMNS.get(facet))
        stored_column = await self._stored_column(viewer, facet, asset_filter, cut, locked)
        kept = (
            _Kept()
            if stored_column
            else await self._kept_source(
                viewer, facet, asset_filter, asked, stored, whole, locked, opened, words
            )
        )
        if kept == _Kept():
            asset_filter = await self._linked_first(
                viewer, facet, asset_filter, stored, whole, asked
            )
        theirs = not viewer.is_admin
        bare = kept == _Kept() and not stored_column and await self._bare(viewer, facet)
        label = FACET_LABELS.get(facet, "")
        size = max(1, min(limit, MAX_PAGE_SIZE))
        rest = _marked_rest(facet, label, kept, asset_filter, stored, whole, words, theirs)
        grouped = _marked_files(facet, rest, asset_filter)
        listed = _lists_its_files(facet, rest)
        grouping = not (empty or bare or listed or stored_column)
        # Every file of a kind is listed for an admin's read alone, and never beside marked files.
        whole_kind = not (links_first or theirs or rest is not None)
        where, _, bound = _narrowed(viewer, grouped, words, whole=whole_kind)
        # The folder column reads every name, each then counted as choosing it filters.
        size_read = _EVERY_VALUE if rest is not None or facet in ("in", "sharing") else size
        folders, shown = await self._folder_binds(viewer, facet)
        params = shown | self._asked_params(
            viewer, asked, reveal=reveal, limit=size_read, offset=0, pinned_first=False, bound=bound
        )
        return _Column(
            facet=facet,
            label=label,
            theirs=theirs,
            words=words,
            folders=folders,
            query=_read_as(facet, where, label, stored_column, theirs, listed=listed),
            params=params,
            size=size,
            cut=cut,
            walks=grouping and kept == _Kept() and cut is None,
            bare=bare,
            subtree=_counts_below(facet, stored_column, words, asset_filter),
            empty=empty,
            asset_filter=asset_filter,
            asked=asked,
            where=where,
            bound=bound,
            stored=stored,
            whole=whole,
            locked=locked,
            links_first=links_first,
            less=kept.less,
            less_from=kept.less_from,
            rest=rest,
            has_kept=_has_is_kept(facet, locked, stored_column, kept),
            by_kind=kept.by_kind,
            by_viewed=kept.by_viewed,
            by_thing=kept.by_thing,
            has_by_thing=kept.has_by_thing,
        )

    async def _counted(
        self, viewer: Viewer, asset_filter: AssetFilter, asked: _Asked, locked: bool
    ) -> tuple[list[_Count | None], bool, AssetFilter]:
        """The question's stored terms, or the one stored count of the files lacking a dimension."""
        stored, whole, rest = await self._stored_terms(viewer, asset_filter, asked)
        lacking = await self._lacking_count(viewer, rest, locked)
        return (stored, whole, rest) if lacking is None else ([lacking], True, rest)

    async def _bare(self, viewer: Viewer, facet: str) -> bool:
        """Whether a guest is shown no file carrying the column's dimension. While their counts
        refill, no count of one says nothing."""
        if viewer.is_admin or facet not in FACET_PRESENCE:
            return False
        if await self._db.fetch_one(_CARRIES_ANY[facet], (viewer.id,)) is not None:
            return False
        stats = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        return stats is None or not stats["refilling"]

    async def _folder_binds(
        self, viewer: Viewer, facet: str
    ) -> tuple[tuple[Folder, ...], dict[str, object]]:
        """The folder column's folders the viewer may see and the bind of those a name resolves
        to; nothing for any other column."""
        if facet != "in":
            return (), {}
        folders = tuple(await self._folders(viewer))
        return folders, {FOLDERS_SHOWN: _shown_folders(viewer, folders)}

    async def _folders_kept(
        self, viewer: Viewer, column: _Column, kept: str, params: Mapping[str, object]
    ) -> list[Any]:
        """The folder column off the counts kept by name for its question, read by `kept` with
        `params`: every value, each name then counted as choosing it filters (`_folder_rows`)."""
        asked = column.asset_filter, column.asked.hidden_only, _read_size(viewer, column)
        return await self._folder_rows(
            viewer, *asked, (kept, {**params, "limit": _EVERY_VALUE}), folders=column.folders
        )

    async def _folders_read(
        self, viewer: Viewer, column: _Column, rows: Sequence[Any]
    ) -> list[Any]:
        """The folder column from rows by exact name already read, every value: the stored counts,
        whole or less another walk's; each name then counted as choosing it filters
        (`_folder_rows`)."""
        asked = column.asset_filter, column.asked.hidden_only, _read_size(viewer, column)
        return await self._folder_rows(
            viewer,
            *asked,
            read=rows,
            words=column.words,
            folders=column.folders,
        )

    async def _kept_source(
        self,
        viewer: Viewer,
        facet: str,
        asset_filter: AssetFilter,
        asked: _Asked,
        stored: list[_Count | None],
        whole: bool,
        locked: bool,
        opened: bool,
        words: WordMatches | None,
    ) -> _Kept:
        """Which counts kept for it a column not stored is read from, asked in turn: per kind, of
        what the viewer opened, under one thing, or the stored column less the files left out."""
        by_kind = (
            await self._by_kind(viewer, facet, asset_filter, stored, locked) if whole else None
        )
        if by_kind is not None:
            return _Kept(by_kind=by_kind)
        if opened and await self._by_viewed(viewer, facet, locked):
            return _Kept(by_viewed=True)
        by_thing = (
            await self._by_thing(viewer, facet, asset_filter, stored, locked, words)
            if whole
            else None
        )
        if by_thing is not None:
            return _Kept(
                by_thing=by_thing,
                has_by_thing=await self._has_by_thing(viewer, facet, by_thing, locked),
            )
        if words is None and (lacked := await self._lacked(viewer, facet, asset_filter, locked)):
            return lacked
        # A count kept by folder name takes in folders a guest is not shown, which the walk of
        # the rest leaves out: their column is never the stored one less another.
        if _told_apart(viewer, facet) or not await self._kept_whole(facet):
            return _Kept()
        if whole and (
            others := await self._others(viewer, facet, asset_filter, stored, asked, locked)
        ):
            return _Kept(less=others, less_from=LESS_WALKED if others.values else LESS_NOTHING)
        if words is None:
            return _Kept(less=await self._absent(viewer, facet, asset_filter, asked, locked))
        return _Kept()

    async def _kept_whole(self, facet: str) -> bool:
        """Whether a column's counts kept other than whole hold every file (`KEPT_FILLED_LATER`)."""
        return facet not in KEPT_FILLED_LATER or await self._whole(KEPT_FILLED_LATER[facet])

    async def _by_viewed(self, viewer: Viewer, facet: str, locked: bool) -> bool:
        """Whether a column of what the viewer opened, under nothing else, is read off their own
        counts of what they viewed. Behind placeholders a hidden folder's name is left out, which
        no count can tell."""
        if facet not in BY_VIEWED_COLUMNS or not await self._kept_whole(facet):
            return False
        return not (
            facet == "in"
            and locked
            and await self._db.fetch_one(HIDES_A_FOLDER, (viewer.id,)) is not None
        )

    async def _has_by_thing(
        self, viewer: Viewer, facet: str, by_thing: tuple[str, str], locked: bool
    ) -> bool:
        """Whether a column kept under one thing reads its Has row off those counts too: behind
        placeholders, only while the viewer hides nothing of the dimension."""
        return facet in BY_THING_PRESENCE[by_thing[0]] and not (
            locked and await self._db.fetch_one(_HIDES_ONE[facet], (viewer.id,)) is not None
        )

    async def _answered(
        self, viewer: Viewer, column: _Column, walked: Mapping[str, Sequence[Any]]
    ) -> list[FacetCount]:
        """One column's counts, its rows read here or taken from `walked` (`_walked_together`)."""
        if column.empty:
            return []
        walks = column.less is not None and column.less_from == LESS_WALKED
        if walks and _LESS + column.facet not in walked:
            walked = {**walked, **await self._subtracted(viewer, [column])}
        facet, params = column.facet, column.params
        rows, has = await self._column_rows(viewer, column, walked)
        if _told_apart(viewer, facet):
            seen = {folder.name for folder in column.folders}
            rows = [row for row in rows if str(row["facet_value"]) in seen][: column.size]
        if column.rest is not None:
            rows = await self._with_rest(viewer, column, rows)
        if facet == "sharing":
            rows = sharing_apart(rows)[: column.size]
        counted = [
            FacetCount(
                value=str(row["facet_value"]),
                count=int(row["files"]),
                # Asked of the table: a dimension with no label has no such column at all.
                label=str(row["facet_label"]) if column.label else None,
            )
            for row in rows
        ]
        carried = walked.get(_HAS + facet)
        if has is None and carried is not None:
            has = _files_of(carried)
        if column.has_kept:
            has = await self._has_kept(viewer, column)
        totalled = walked.get(_TOTAL) if _counts_total(column) else None
        if column.by_viewed and facet in FACET_PRESENCE:
            totalled = await self._db.fetch_all(BY_VIEWED_TOTAL, params)
        if column.less is not None and facet in FACET_PRESENCE:
            totalled = [{"files": await self._less_total(viewer, column, column.less, walked)}]
        return await self._facet_presence(
            viewer,
            facet,
            counted,
            params,
            column.asset_filter,
            column.asked,
            column.where,
            column.bound,
            column.stored,
            column.whole,
            column.locked,
            has=has,
            total=None if totalled is None else int(totalled[0]["files"]),
        )

    async def _has_kept(self, viewer: Viewer, column: _Column) -> int:
        """A Has row behind a shut vault's placeholders, off the count kept for the question less
        the files whose every name is hidden (`_CONCEALED_UNNAMED`), looked for only where the
        viewer hides one: it costs the concealed files at most, never the library."""
        facet, kinds = column.facet, column.by_kind
        params = column.params | {
            "presence": "has_" + facet,
            "kinds": None if kinds is None else json.dumps(sorted(kinds)),
        }
        kept = STORED_PRESENCE if kinds is None else BY_KIND_PRESENCE[facet]
        some = _files_of(await self._db.fetch_all(kept, params))
        if await self._db.fetch_one(_HIDES_ONE[facet], (viewer.id,)) is None:
            return some
        return some - _files_of(await self._db.fetch_all(_CONCEALED_UNNAMED[facet], params))

    async def _with_rest(
        self, viewer: Viewer, column: _Column, rows: Sequence[Any]
    ) -> list[dict[str, Any]]:
        """A `_MARKED_REST` column: the marked files' rows and the rest of the wall's stored total
        under the value they hold, ordered and cut as the column's own statement would."""
        marked = [
            (int(row["files"]), str(row["facet_value"]))
            for row in rows
            if str(row["facet_value"]) != column.rest
        ]
        if _part_way(column.facet, column.asset_filter):
            opened = _files_of(await self._db.fetch_all(BY_VIEWED_TOTAL, column.params))
            marked.append((opened - sum(files for files, _ in marked), "done"))
        stats = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        total, _ = await self._page_total(
            viewer,
            stats,
            column.asset_filter,
            column.asked,
            column.where,
            column.bound,
            reveal=self._reveal_existence(viewer),
            limit=1,
            offset=0,
            stored=column.stored if column.whole else None,
        )
        marked.append((total - sum(files for files, _ in marked), cast(str, column.rest)))
        ordered = sorted((one for one in marked if one[0] > 0), key=lambda one: (-one[0], one[1]))
        size = _read_size(viewer, column)
        return [{"facet_value": value, "files": files} for files, value in ordered[:size]]

    async def _column_rows(
        self, viewer: Viewer, column: _Column, walked: Mapping[str, Sequence[Any]]
    ) -> tuple[Sequence[Any], int | None]:
        """A column's rows, from the source it was decided for, and its Has row where that source
        counts it."""
        facet, params, cut = column.facet, column.params, column.cut
        size = _read_size(viewer, column)
        if column.bare:
            return [], 0
        if column.by_kind is not None:
            return await self._kind_rows(viewer, column, column.by_kind)
        if column.by_thing is not None:
            return await self._thing_rows(viewer, column, column.by_thing)
        if column.by_viewed:
            return await self._viewed_rows(viewer, column)
        if column.less is not None:
            return await self._less_rows(viewer, column, column.less, walked)
        if column.subtree:
            return await self._folders_kept(viewer, column, column.query, column.params), None
        if facet in walked or cut is None:
            if facet in walked:
                read: Sequence[Any] = walked[facet][: int(cast(int, params["limit"]))]
            else:
                read = await self._own_rows(viewer, column)
            return await self._walked_rows(viewer, column, read), None
        every = await self._db.fetch_all(column.query, params | {"limit": MAX_PAGE_SIZE})
        return [row for row in every if str(row["facet_value"]) in cut][:size], None

    async def _own_rows(self, viewer: Viewer, column: _Column) -> Sequence[Any]:
        """A column read by its statement; Sharing status, on a wall that narrows nothing, from
        the guests' lists where they are long (`sharing_counts`)."""
        facet, query, asked = column.facet, column.query, column.asset_filter
        narrowed = asked.leaving or _constrains(asked.where) or column.asked.hidden_only
        if facet == "sharing" and column.rest is not None and not narrowed:
            reveal = self._reveal_existence(viewer)
            counted = await sharing_counts(self._db, viewer.id, reveal)
            if counted is not None:
                return counted
        if facet == "photo_sets" and not column.walks:
            query = await self._stored_text(viewer, facet, column.locked, column.theirs)
        return await self._db.fetch_all(query, column.params)

    async def _walked_rows(
        self, viewer: Viewer, column: _Column, read: Sequence[Any]
    ) -> Sequence[Any]:
        """A column from the rows its walk read; the folder column's are named here."""
        if column.placed:
            direct = column.asset_filter.folder_depth is FolderDepth.DIRECT
            borne = _names_borne(viewer, column.folders)
            named = await self._named_by_place(read, borne, direct=direct)
            return named[: _read_size(viewer, column)]
        if column.facet == "in":
            return await self._folders_read(viewer, column, read)
        return read

    async def _less_rows(
        self, viewer: Viewer, column: _Column, less: Where, walked: Mapping[str, Sequence[Any]]
    ) -> tuple[Sequence[Any], int | None]:
        """A column read as the stored one less the files the question leaves out (`_absent`,
        `_others`), and its Has row the same way."""
        facet, params = column.facet, column.params
        if "has_" + facet == less.key and column.less_from != LESS_WALKED:
            return [], 0
        given = (
            await self._carried_rows(column, less)
            if column.less_from != LESS_WALKED
            else (walked[_LESS + facet], walked.get(_LESS + _HAS + facet, ()))
        )
        size = _EVERY_VALUE if facet == "in" else _read_size(viewer, column)
        rows, has = await self._by_complement(viewer, column, size, given)
        if facet == "in" and column.less_from != LESS_WALKED:
            return await self._folders_lacking(viewer, column, less, rows), None
        if facet == "in":
            return await self._folders_read(viewer, column, rows), None
        if has is not None and column.locked and less.key == "media_type":
            kinds = {"kinds": json.dumps(sorted(MEDIA_TYPES - {*less.values}))}
            has -= _files_of(await self._db.fetch_all(_CONCEALED_UNNAMED[facet], params | kinds))
        elif has is not None and column.locked:
            dimension = less.key.removeprefix("has_")
            lacking = await self._db.fetch_all(_CONCEALED_LACKING[facet, dimension], params)
            has -= _files_of(lacking)
        return rows, has

    async def _kind_rows(
        self, viewer: Viewer, column: _Column, by_kind: frozenset[str]
    ) -> tuple[Sequence[Any], int | None]:
        """A column kept per kind, read for the kinds asked (`BY_KIND_COLUMNS`); the folder column
        by name (`_folder_rows`)."""
        params = column.params | {"kinds": json.dumps(sorted(by_kind))}
        kept = stored_for(BY_KIND_COLUMNS[column.facet], theirs=column.theirs)
        if column.facet == "in":
            return await self._folders_kept(viewer, column, kept, params), None
        rows = await self._db.fetch_all(kept, params)
        if column.facet not in BY_KIND_PRESENCE or column.locked:
            return rows, None
        return rows, _files_of(await self._db.fetch_all(BY_KIND_PRESENCE[column.facet], params))

    async def _thing_rows(
        self, viewer: Viewer, column: _Column, by_thing: tuple[str, str]
    ) -> tuple[Sequence[Any], int | None]:
        """A column kept under one Site or person (`BY_THING_COLUMNS`), its Has row off the same
        counts or that thing's own stored count where none is kept for it."""
        thing, thing_id = by_thing
        under = column.params | {"thing": thing_id}
        kept = stored_for(BY_THING_COLUMNS[thing][column.facet], theirs=column.theirs)
        if column.facet == "in":
            return await self._folders_kept(viewer, column, kept, under), None
        rows = await self._db.fetch_all(kept, under)
        if not column.has_by_thing:
            return rows, None
        presence = BY_THING_PRESENCE[thing][column.facet]
        if presence is None:
            has, _ = _shown(
                column.stored[0],
                reveal=self._reveal_existence(viewer),
                named=1,
                hidden_only=column.asked.hidden_only,
            )
            return rows, has
        return rows, _files_of(await self._db.fetch_all(presence, under))

    async def _viewed_rows(
        self, viewer: Viewer, column: _Column
    ) -> tuple[Sequence[Any], int | None]:
        """A column of what the viewer opened, off their counts of it (`BY_VIEWED_COLUMNS`)."""
        kept = stored_for(BY_VIEWED_COLUMNS[column.facet], theirs=column.theirs)
        if column.facet == "in":
            return await self._folders_kept(viewer, column, kept, column.params), None
        rows = await self._db.fetch_all(kept, column.params)
        if column.facet not in BY_VIEWED_PRESENCE or column.locked:
            return rows, None
        presence = BY_VIEWED_PRESENCE[column.facet]
        return rows, _files_of(await self._db.fetch_all(presence, column.params))

    async def _linked_first(
        self,
        viewer: Viewer,
        facet: str,
        asset_filter: AssetFilter,
        stored: Sequence[_Count | None],
        whole: bool,
        asked: _Asked,
    ) -> AssetFilter:
        """The filter of an `_ONLY_LINKED` column, its linked files listed first where they number
        under half the files of the wall, or of the one stored term the question is. Past that,
        listing them first costs more than walking the files kept and testing each. An admin's
        alone: the links counted are the library's, and anybody else's column reads its links
        from their own files."""
        if facet not in _ONLY_LINKED or not whole or len(stored) > 1 or not viewer.is_admin:
            return asset_filter
        if await self._stored_column(viewer, facet, asset_filter, None, False):
            return asset_filter
        count = stored[0] if stored else await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        reveal = self._reveal_existence(viewer)
        kept, _ = _shown(count, reveal=reveal, named=1, hidden_only=asked.hidden_only)
        most = kept // 2
        rows = await self._db.fetch_all(LINKED_ROWS[facet], {"most": most})
        if int(rows[0]["n"]) >= most:
            return asset_filter
        return asset_filter.also(Where(_ONLY_LINKED[facet]))

    async def _links_first(
        self, viewer: Viewer, facet: str, stored: Sequence[_Count | None], asked: _Asked
    ) -> bool:
        """Whether a column is read from its own links rather than from the files the filter keeps
        (`AssetFilter.predicate`): when fewer files carry the dimension at all than the one stored
        term the question is, as a handful of tags against every video. An admin's alone: anybody
        else's columns read their own files either way, so one walk reads them all."""
        if facet not in FACET_PRESENCE or len(stored) != 1 or not viewer.is_admin:
            return False
        reveal = self._reveal_existence(viewer)
        kept, _ = _shown(stored[0], reveal=reveal, named=1, hidden_only=asked.hidden_only)
        params = self._asked_params(
            viewer, asked, reveal=reveal, limit=1, offset=0, pinned_first=False, bound={}
        )
        has = await self._db.fetch_all(STORED_PRESENCE, params | {"presence": "has_" + facet})
        return _files_of(has) < kept

    async def _facet_presence(
        self,
        viewer: Viewer,
        facet: str,
        counted: list[FacetCount],
        params: dict[str, object],
        asset_filter: AssetFilter,
        asked: _Asked,
        where: str,
        bound: Mapping[str, object],
        stored: list[_Count | None],
        whole: bool,
        locked: bool,
        *,
        has: int | None = None,
        total: int | None = None,
    ) -> list[FacetCount]:
        """A presence facet's counts with its Has and No rows first; any other's as counted. `has`
        is the files carrying it, and `total` the wall's counted total, where the caller already
        knows (`_by_complement`, `_walked_together`)."""
        if facet not in FACET_PRESENCE:
            return counted
        reveal = self._reveal_existence(viewer)
        # "Has" from the link, "No" as the rest of the wall's total. Only a locked tile behind a shut
        # vault can carry nothing but hidden things, which the stored count cannot tell.
        link, kept = FACET_PRESENCE[facet]
        carried = (
            [{"files": has}]
            if has is not None
            else await self._db.fetch_all(STORED_PRESENCE, params | {"presence": "has_" + facet})
            if not locked and not _constrains(asset_filter.where)
            else await self._db.fetch_all(
                facet_query(
                    where,
                    joins=link,
                    value="'any'",
                    extra=kept if locked else "",
                    theirs=not viewer.is_admin,
                ),
                params,
            )
        )
        if total is None:
            stats = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
            total, _ = await self._page_total(
                viewer,
                stats,
                asset_filter,
                asked,
                where,
                bound,
                reveal=reveal,
                limit=1,
                offset=0,
                stored=stored if whole else None,
            )
        some = _files_of(carried)
        heads = [FacetCount(value="any", count=some), FacetCount(value="none", count=total - some)]
        return [one for one in heads if one.count > 0] + [
            one for one in counted if one.value.lower() not in PRESENCE_WORDS
        ]
