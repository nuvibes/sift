# SPDX-License-Identifier: AGPL-3.0-or-later
"""The facet columns under a wall of files: each column decided from the stored counts, then read
from the counts kept for it, from the stored column less another, or from the files the filter
keeps, the columns of one filter walked together."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, cast

from sift.kernel.access.constraints import (
    MEDIA_TYPES,
    NO_FILTER,
    PRESENCE_LINKS,
    AssetFilter,
    FolderDepth,
    Not,
    Where,
    shown_link,
)
from sift.kernel.access.repository.asset_facets import (
    BY_KIND_COLUMNS,
    BY_KIND_PRESENCE,
    BY_THING_COLUMNS,
    BY_THING_PRESENCE,
    BY_VIEWED_COLUMNS,
    BY_VIEWED_PRESENCE,
    BY_VIEWED_TOTAL,
    FACET_HAS,
    FACET_PRESENCE,
    FOLDER_TREE_FILES,
    FOLDER_TREE_JOINS,
    FOLDER_TREE_VALUE,
    PRESENCE_WORDS,
    STORED_COLUMNS,
    STORED_PRESENCE,
    folders_named,
)
from sift.kernel.access.repository.assets import (
    DEFAULT_SORT,
    FACET_LABELS,
    FACETS,
    concealed_value,
    facet_columns_query,
    facet_query,
)
from sift.kernel.access.repository.folders import FOLDER_FILES_KEPT, FOLDERS_ABOVE
from sift.kernel.access.repository.read_facet_search import HIDES_A_FOLDER, FacetSearch
from sift.kernel.access.repository.read_file_counts import (
    _VIEWER_STATS,
    WordMatches,
    _Asked,
    _constrains,
    _Count,
    _cut_to,
    _narrowed,
    _shown,
    _terms,
)
from sift.kernel.access.repository.views import FacetCount
from sift.kernel.access.viewer import Viewer
from sift.kernel.paging import MAX_PAGE_SIZE

#: Which partition each facet column counts, by the kind its counts are kept under.
_PARTITION_COLUMNS = {"media": "media"}

#: Whether a viewer hides any one thing of a dimension: behind placeholders a Has row leaves out a
#: file whose every name of it is hidden, so with none hidden it is the stored count.
_HIDES_ONE: dict[str, str] = {
    dimension: f"SELECT 1 FROM {kind}_user_state WHERE user_id = ? AND hidden = 1 LIMIT 1"  # noqa: S608
    for dimension, (_link, kind) in PRESENCE_LINKS.items()
}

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

#: The stored columns a column of kinds may be read from as the whole less the other kinds: valued
#: by text in binary order, so a tie sorts here as the column's own statement sorts it.
_COMPLEMENTED = frozenset({"people", "in"})

#: The columns only a file this viewer marked has a value in, and the condition that is exactly
#: those files: the rating column joins the viewer's own row where a rating is set (`FACETS`).
_ONLY_MARKED = {"rating": "rated"}

#: The columns where a file holds any value but one only with a mark of the viewer's or a Loop:
#: the condition that is exactly those files, and the value every other file holds. Where the
#: wall's total is stored, the marked files are grouped and the rest is the total less them.
_MARKED_REST = {
    "fav": ("favorite", "no"),
    "o_count": ("o_counted", "0"),
    "viewed": ("opened", "none"),
    "loops": ("looped", "none"),
}

#: Every value of a column, read whole where one column is taken from another.
_EVERY_VALUE = 1_000_000

#: The columns valued by a name that sorts without regard to ASCII case (`COLLATE NOCASE`), so a
#: column taken from another breaks a tie as the column's own statement does.
_NOCASE = frozenset({"tags", "sites"})

_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _tie_order(facet: str, value: str) -> str:
    """How a column's statement orders two values with as many files."""
    return value.translate(_ASCII_LOWER) if facet in _NOCASE else value


def _absent_term(asset_filter: AssetFilter) -> Where | None:
    """The presence condition a question asks the absence of and nothing else (`tags:none`)."""
    terms = _terms(asset_filter.where)
    if len(terms) != 1 or not isinstance(terms[0], Not):
        return None
    part = terms[0].part
    if not isinstance(part, Where) or part.values or not part.key.startswith("has_"):
        return None
    return part if part.key.removeprefix("has_") in PRESENCE_LINKS else None


def _carrying(less: Where) -> tuple[str, dict[str, object]]:
    """The files carrying a presence dimension, read from its links: its condition, a test of one
    file, under a list of the files linked at all, so the read costs the links, not the library."""
    where, bound = AssetFilter(where=less).predicate(whole=True)
    link, _ = PRESENCE_LINKS[less.key.removeprefix("has_")]
    return f"a.id IN (SELECT pl.asset_id FROM {link}) AND {where}", bound  # noqa: S608


def _only_opened(asset_filter: AssetFilter) -> bool:
    """Whether a filter asks only for the files the viewer opened (`opened`)."""
    terms = _terms(asset_filter.where)
    return len(terms) == 1 and isinstance(terms[0], Where) and terms[0].key == "opened"


def _counts_below(
    facet: str,
    stored: bool,
    words: WordMatches | None,
    hidden_only: bool,
    asset_filter: AssetFilter,
) -> bool:
    """Whether the folder column is the stored one under nothing narrowing, which counts each
    name with everything below it rather than the files directly in folders so named."""
    return (
        facet == "in"
        and stored
        and words is None
        and not hidden_only
        and not _constrains(asset_filter.where)
        and not asset_filter.folder_scope
        and asset_filter.folder_depth is FolderDepth.SUBTREE
    )


@dataclass(frozen=True, slots=True)
class _Column:
    """One facet column, decided: how its rows are read and what its Has and No rows need."""

    facet: str
    label: str
    query: str
    params: dict[str, object]
    size: int
    others: tuple[str, ...] | None
    cut: frozenset[str] | None
    #: Grouped from the files the filter keeps, which columns of one filter read together.
    walks: bool
    empty: bool
    asset_filter: AssetFilter
    asked: _Asked
    where: str
    bound: dict[str, object]
    stored: list[_Count | None]
    whole: bool
    locked: bool
    #: The kinds of file a column kept per kind is read for (`BY_KIND_COLUMNS`), or None.
    by_kind: frozenset[str] | None = None
    #: Read off the counts of what each user viewed (`BY_VIEWED_COLUMNS`).
    by_viewed: bool = False
    #: The one Site or person a column kept under it is read for (`BY_THING_COLUMNS`), or None.
    by_thing: tuple[str, str] | None = None
    #: Its Has row read off the counts kept under that thing (`BY_THING_PRESENCE`).
    has_by_thing: bool = False
    #: Read from its own links, not the files the filter keeps (`_links_first`): walked only
    #: beside columns that walk the same files.
    links_first: bool = False
    #: Under the absence of a dimension, read as the stored column less the files that carry it
    #: (`_absent`), or None.
    less: Where | None = None
    #: The value the files outside `_MARKED_REST`'s condition hold, where the column groups only
    #: the marked files and counts the rest from the stored total (`_with_rest`), or None.
    rest: str | None = None
    #: The folder column under nothing narrowing: each name counted with everything below it, as
    #: choosing one filters (`folder_names_counted`), not the files directly in folders so named.
    subtree: bool = False


@dataclass(frozen=True, slots=True)
class _Kept:
    """Which counts kept for it a column is read from (`_kept_source`); none of them, it is read
    from the stored column or the files the filter keeps."""

    by_kind: frozenset[str] | None = None
    by_viewed: bool = False
    by_thing: tuple[str, str] | None = None
    has_by_thing: bool = False
    others: tuple[str, ...] | None = None
    less: Where | None = None


#: `_walked_together`'s keys besides a column's own: its Has row, and the wall's counted total.
_HAS = "has:"
_TOTAL = "total:"
#: `_subtracted`'s keys, before a `_walked_together` key.
_LESS = "less:"


def _asks_presence(column: _Column) -> bool:
    """Whether a column's Has row is counted from the files the filter keeps (`_facet_presence`)."""
    return (
        column.facet in FACET_PRESENCE
        and not column.empty
        and column.others is None
        and column.less is None
        and not column.has_by_thing
        and (
            column.locked
            or (
                column.by_kind is None
                and not column.by_viewed
                and _constrains(column.asset_filter.where)
            )
        )
    )


def _counts_total(column: _Column) -> bool:
    """Whether a column's No row needs the wall's total counted, not stored (`_page_total`)."""
    return (
        column.facet in FACET_PRESENCE
        and not column.empty
        and _constrains(column.asset_filter.where)
        and not (column.whole and len(column.stored) == 1)
        and not column.by_viewed
        and column.less is None
    )


def _marked_rest(
    facet: str,
    label: str,
    kept: _Kept,
    asset_filter: AssetFilter,
    stored: Sequence[_Count | None],
    whole: bool,
    words: WordMatches | None,
) -> str | None:
    """The value a `_MARKED_REST` column's unmarked files hold, where it groups only the marked
    files: read from no other counts, on a wall whose total `_page_total` reads stored."""
    if facet not in _MARKED_REST or words is not None or label or kept != _Kept():
        return None
    if _constrains(asset_filter.where) and not (whole and len(stored) == 1):
        return None
    return _MARKED_REST[facet][1]


def _read_size(viewer: Viewer, column: _Column) -> int:
    """How many rows to read for a column: every value where they are cut after reading."""
    return _EVERY_VALUE if _told_apart(viewer, column.facet) else column.size


def _told_apart(viewer: Viewer, facet: str) -> bool:
    """Whether a column is kept to the names of folders this viewer may see: anybody but an
    admin is never told the name of a folder a file sits in that was not shared with them."""
    return facet == "in" and not viewer.is_admin


def _unlimited(params: Mapping[str, object]) -> str:
    """A column's binds less its own limit, so columns of one filter walk together."""
    return repr(sorted((name, value) for name, value in params.items() if name != "limit"))


def _files_of(rows: Sequence[Any]) -> int:
    """The `files` of a one-row count; no row is none."""
    return int(rows[0]["files"]) if rows else 0


class FileFacets(FacetSearch):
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
        return await self._answered(viewer, column, {})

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
        for key, column in riders:
            if key in groups:
                groups[key].append(column)
        for (where, _), together in groups.items():
            walked |= await self._walked_together(where, together)
        # The columns read as the stored ones less the files carrying a dimension share one walk.
        less = [column for column in columns if column.less is not None and not column.empty]
        if less:
            walked |= await self._subtracted(less)
        return {column.facet: await self._answered(viewer, column, walked) for column in columns}

    async def folder_names_counted(
        self,
        viewer: Viewer,
        names: Mapping[str, Sequence[str]],
        *,
        asset_filter: AssetFilter = NO_FILTER,
        hidden_only: bool = False,
        limit: int = 24,
        words: WordMatches | None = None,
        walk: bool = False,
    ) -> list[FacetCount]:
        """How many of the files this query reaches sit under each folder name: in a folder of
        that name or anywhere below one, as `in:` reads a name. `names` maps each name to the ids
        of its folders, which the caller has already checked this viewer may see.

        Asked of nothing else, a name of one folder (the folders below another of its own name
        left out, being inside it) reads that folder's kept count, which is what choosing it
        counts; a name whose files lie under several walks them (`walk`), as does every other
        question."""
        if not names:
            return []
        limit = max(1, min(limit, MAX_PAGE_SIZE))
        named = list(names)
        if (
            not walk
            and not _constrains(asset_filter.where)
            and not asset_filter.folder_scope
            and asset_filter.folder_depth is FolderDepth.SUBTREE
            and not hidden_only
            and words is None
        ):
            return await self._folder_names_kept(viewer, names, limit)
        first = len(asset_filter.folder_scope)
        scoped = replace(
            asset_filter,
            folder_scope=(*asset_filter.folder_scope, *(tuple(names[one]) for one in named)),
        )
        where, _, bound = _narrowed(viewer, scoped, words, whole=True)
        asked = _Asked(DEFAULT_SORT, None, None, None, hidden_only, False, None)
        params = self._asked_params(
            viewer,
            asked,
            reveal=self._reveal_existence(viewer),
            limit=max(1, min(limit, MAX_PAGE_SIZE)),
            offset=0,
            pinned_first=False,
            bound=bound,
        )
        rows = await self._db.fetch_all(
            # nosemgrep: sift-no-string-built-sql (the filter's own text and module constants)
            facet_query(
                where, joins=FOLDER_TREE_JOINS, value=FOLDER_TREE_VALUE, extra=FOLDER_TREE_FILES
            ),
            params | {"folder_groups_from": first},
        )
        return [
            FacetCount(value=named[int(row["facet_value"]) - first], count=int(row["files"]))
            for row in rows
        ]

    async def _folder_names_kept(
        self, viewer: Viewer, names: Mapping[str, Sequence[str]], limit: int
    ) -> list[FacetCount]:
        """`folder_names_counted` asked of nothing else: each name of one top folder off its kept
        count, the rest walked, in the order the walk sorts its rows."""
        named = list(names)
        above: dict[str, set[str]] = {}
        every = list(dict.fromkeys(folder for one in named for folder in names[one]))
        for row in await self._db.fetch_all(FOLDERS_ABOVE, {"folder_ids": json.dumps(every)}):
            above.setdefault(str(row["folder_id"]), set()).add(str(row["ancestor_id"]))
        tops = {
            index: [one for one in names[name] if not above.get(one, set()) & set(names[name])]
            for index, name in enumerate(named)
        }
        alone = {index: folders[0] for index, folders in tops.items() if len(folders) == 1}
        files: dict[str, int] = {}
        wanted = list(alone.values())
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            rows = await self._db.fetch_all(
                FOLDER_FILES_KEPT,
                {
                    "viewer": viewer.id,
                    "reveal": self._reveal_existence(viewer),
                    "folder_ids": json.dumps(wanted[start : start + MAX_PAGE_SIZE]),
                },
            )
            files.update((str(row["folder_id"]), int(row["files"])) for row in rows)
        kept = {index: files.get(folder, 0) for index, folder in alone.items()}
        rest = {named[index]: names[named[index]] for index in tops if index not in kept}
        walked = await self.folder_names_counted(viewer, rest, limit=limit, walk=True)
        counted = [(count, index) for index, count in kept.items() if count > 0]
        counted += [(one.count, named.index(one.value)) for one in walked]
        counted.sort(key=lambda one: (-one[0], one[1]))
        return [FacetCount(value=named[index], count=count) for count, index in counted[:limit]]

    async def _walked_together(
        self, where: str, columns: Sequence[_Column]
    ) -> dict[str, list[Any]]:
        """The rows of every walking column, Has row and counted total of `columns`, which share
        one filter, from one statement over the files it keeps, by the key each arm names."""
        arms: list[tuple[str, str, str, str]] = []
        keys: list[str] = []
        for column in columns:
            joins, value = FACETS[column.facet]
            if column.walks:
                keys.append(column.facet)
                arms.append((joins, value, column.label, concealed_value(column.facet)))
            if _asks_presence(column):
                _, kept = FACET_PRESENCE[column.facet]
                keys.append(_HAS + column.facet)
                has = FACET_HAS[column.facet] + (kept if column.locked else "")
                arms.append(("", "'any'", "", has))
        if any(_counts_total(column) for column in columns):
            keys.append(_TOTAL)
        params = columns[0].params | {f"column_{n}": key for n, key in enumerate(keys)}
        params["limit"] = max(int(cast(int, column.params["limit"])) for column in columns)
        rows = await self._db.fetch_all(
            facet_columns_query(where, arms, total=_TOTAL in keys), params
        )
        walked: dict[str, list[Any]] = {key: [] for key in keys}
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
        if facet in _ONLY_MARKED:
            # Only a file this viewer marked has a value here: their marks are read first, and the
            # files they keep tested, not every file the rest of the filter keeps.
            asset_filter = asset_filter.also(Where(_ONLY_MARKED[facet]))
        opened = words is None and _only_opened(asset_filter)
        stored, whole, asset_filter = await self._stored_terms(viewer, asset_filter, asked)
        empty = 0 in (
            _shown(row, reveal=reveal, named=1, hidden_only=hidden_only)[0] for row in stored
        )
        links_first = await self._links_first(viewer, facet, stored if whole else [], asked)
        # A column the filter itself splits by, under nothing else: the stored column, cut.
        cut = _cut_to(asset_filter, _PARTITION_COLUMNS.get(facet))
        # Placeholders behind a shut vault: a hidden name is left out, its files still counted.
        locked = reveal == 1 and not self._reveal_named(viewer)
        stored_column = await self._stored_column(viewer, facet, asset_filter, cut, locked)
        kept = (
            _Kept()
            if stored_column
            else await self._kept_source(
                viewer, facet, asset_filter, asked, stored, whole, locked, opened, words
            )
        )
        joins, value = FACETS[facet]
        label = FACET_LABELS.get(facet, "")
        size = max(1, min(limit, MAX_PAGE_SIZE))
        rest = _marked_rest(facet, label, kept, asset_filter, stored, whole, words)
        grouped = asset_filter.also(Where(_MARKED_REST[facet][0])) if rest is not None else None
        where, _, bound = _narrowed(viewer, grouped or asset_filter, words, whole=not links_first)
        return _Column(
            facet=facet,
            label=label,
            query=STORED_COLUMNS[facet]
            if stored_column
            # A concealed value never reaches the group; its files count under their other values.
            else facet_query(
                where, joins=joins, value=value, label=label, extra=concealed_value(facet)
            ),
            params=self._asked_params(
                viewer,
                asked,
                reveal=reveal,
                limit=size if rest is None and not _told_apart(viewer, facet) else _EVERY_VALUE,
                offset=0,
                pinned_first=False,
                bound=bound,
            ),
            size=size,
            cut=cut,
            walks=not empty and kept == _Kept() and cut is None and not stored_column,
            subtree=_counts_below(facet, stored_column, words, hidden_only, asset_filter),
            empty=empty,
            asset_filter=asset_filter,
            asked=asked,
            where=where,
            bound=bound,
            stored=stored,
            whole=whole,
            locked=locked,
            links_first=links_first,
            others=kept.others,
            less=kept.less,
            rest=rest,
            by_kind=kept.by_kind,
            by_viewed=kept.by_viewed,
            by_thing=kept.by_thing,
            has_by_thing=kept.has_by_thing,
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
        what the viewer opened, under one thing, or the stored column less the other kinds."""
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
        if facet in _COMPLEMENTED and whole:
            return _Kept(
                others=await self._others(viewer, asset_filter, stored, asked, facet, locked)
            )
        if words is None:
            return _Kept(less=await self._absent(viewer, facet, asset_filter, asked, locked))
        return _Kept()

    async def _absent(
        self, viewer: Viewer, facet: str, asset_filter: AssetFilter, asked: _Asked, locked: bool
    ) -> Where | None:
        """The presence condition a question of its absence alone leaves out, where the column is
        stored and fewer files carry the dimension than lack it, so the stored column less theirs
        is cheaper than its own; else None. Behind a shut vault's placeholders a file whose every
        name is hidden lacks it, and a Has row leaves it out, which no stored count can tell: those
        files are concealed ones, counted apart (`_CONCEALED_LACKING`)."""
        less = _absent_term(asset_filter)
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
        self, viewer: Viewer, asked: _Asked, walked: Mapping[str, Sequence[Any]]
    ) -> int:
        """The wall's total under the absence of a dimension: every file less those carrying it,
        counted in the walk of those (`_subtracted`)."""
        stats = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        reveal = self._reveal_existence(viewer)
        every, _ = _shown(stats, reveal=reveal, named=1, hidden_only=asked.hidden_only)
        return every - _files_of(walked[_LESS + _TOTAL])

    async def _subtracted(self, columns: Sequence[_Column]) -> dict[str, list[Any]]:
        """What the files carrying a dimension hold, for columns read as the stored ones less them
        (`_absent`), all of one filter: each column, its Has row and their total, in one walk of
        those files read from the dimension's links, under `_LESS` keys."""
        where, bound = _carrying(cast(Where, columns[0].less))
        arms: list[tuple[str, str, str, str]] = []
        keys: list[str] = []
        for column in columns:
            joins, value = FACETS[column.facet]
            keys.append(_LESS + column.facet)
            arms.append((joins, value, column.label, concealed_value(column.facet)))
            if column.facet in FACET_PRESENCE:
                keys.append(_LESS + _HAS + column.facet)
                arms.append(("", "'any'", "", FACET_HAS[column.facet]))
        keys.append(_LESS + _TOTAL)
        params = columns[0].params | bound | {"limit": _EVERY_VALUE}
        params |= {f"column_{n}": key for n, key in enumerate(keys)}
        rows = await self._db.fetch_all(facet_columns_query(where, arms, total=True), params)
        walked: dict[str, list[Any]] = {key: [] for key in keys}
        for row in rows:
            walked[str(row["facet_key"])].append(row)
        return walked

    async def _by_viewed(self, viewer: Viewer, facet: str, locked: bool) -> bool:
        """Whether a column of what the viewer opened, under nothing else, is read off their own
        counts of what they viewed. Behind placeholders a hidden folder's name is left out, which
        no count can tell."""
        return facet in BY_VIEWED_COLUMNS and not (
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
        if column.less is not None and _LESS + column.facet not in walked:
            walked = {**walked, **await self._subtracted([column])}
        facet, params = column.facet, column.params
        rows, has = await self._column_rows(viewer, column, walked)
        if _told_apart(viewer, facet):
            seen = {folder.name for folder in await self._folders(viewer)}
            rows = [row for row in rows if str(row["facet_value"]) in seen][: column.size]
        if column.rest is not None:
            rows = await self._with_rest(viewer, column, rows)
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
        totalled = walked.get(_TOTAL) if _counts_total(column) else None
        if column.by_viewed and facet in FACET_PRESENCE:
            totalled = await self._db.fetch_all(BY_VIEWED_TOTAL, params)
        if column.less is not None and facet in FACET_PRESENCE:
            totalled = [{"files": await self._less_total(viewer, column.asked, walked)}]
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
        return [{"facet_value": value, "files": files} for files, value in ordered[: column.size]]

    async def _column_rows(
        self, viewer: Viewer, column: _Column, walked: Mapping[str, Sequence[Any]]
    ) -> tuple[Sequence[Any], int | None]:
        """A column's rows, from the source it was decided for, and its Has row where that source
        counts it."""
        facet, params, cut = column.facet, column.params, column.cut
        size = _read_size(viewer, column)
        if column.by_kind is not None:
            return await self._kind_rows(column, column.by_kind)
        if column.by_thing is not None:
            return await self._thing_rows(viewer, column, column.by_thing)
        if column.by_viewed:
            return await self._viewed_rows(column)
        if column.others is not None:
            kinds = AssetFilter(where=Where("media_type", column.others)).predicate(whole=True)
            return await self._by_complement(facet, kinds if column.others else None, params, size)
        if column.less is not None:
            given = (walked[_LESS + facet], walked.get(_LESS + _HAS + facet, ()))
            rows, has = await self._by_complement(
                facet, _carrying(column.less), params, size, given
            )
            if has is not None and column.locked:
                dimension = column.less.key.removeprefix("has_")
                lacking = await self._db.fetch_all(_CONCEALED_LACKING[facet, dimension], params)
                has -= _files_of(lacking)
            return rows, has
        if column.subtree:
            return await self._folder_rows(viewer, column), None
        if facet in walked:
            return walked[facet][: int(cast(int, params["limit"]))], None
        if cut is None:
            return await self._db.fetch_all(column.query, params), None
        every = await self._db.fetch_all(column.query, params | {"limit": MAX_PAGE_SIZE})
        return [row for row in every if str(row["facet_value"]) in cut][:size], None

    async def _folder_rows(self, viewer: Viewer, column: _Column) -> list[Any]:
        """The folder column with each name counted with everything below it, as choosing it
        filters; any other name keeps its own count, which only an admin is shown."""
        named = folders_named(await self._folders(viewer), "", viewer)
        named.pop("", None)
        counted = await self.folder_names_counted(viewer, named, limit=column.size)
        found: list[Any] = [{"facet_value": one.value, "files": one.count} for one in counted]
        held = {str(row["facet_value"]) for row in found}
        for row in await self._db.fetch_all(column.query, column.params):
            if str(row["facet_value"]) not in held:
                found.append(row)
        found.sort(key=lambda row: -int(row["files"]))
        return found[: column.size]

    async def _kind_rows(
        self, column: _Column, by_kind: frozenset[str]
    ) -> tuple[Sequence[Any], int | None]:
        """A column kept per kind, read for the kinds asked (`BY_KIND_COLUMNS`)."""
        params = column.params | {"kinds": json.dumps(sorted(by_kind))}
        rows = await self._db.fetch_all(BY_KIND_COLUMNS[column.facet], params)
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
        rows = await self._db.fetch_all(BY_THING_COLUMNS[thing][column.facet], under)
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

    async def _viewed_rows(self, column: _Column) -> tuple[Sequence[Any], int | None]:
        """A column of what the viewer opened, off their counts of it (`BY_VIEWED_COLUMNS`)."""
        rows = await self._db.fetch_all(BY_VIEWED_COLUMNS[column.facet], column.params)
        if column.facet not in BY_VIEWED_PRESENCE or column.locked:
            return rows, None
        presence = BY_VIEWED_PRESENCE[column.facet]
        return rows, _files_of(await self._db.fetch_all(presence, column.params))

    async def _others(
        self,
        viewer: Viewer,
        asset_filter: AssetFilter,
        stored: Sequence[_Count | None],
        asked: _Asked,
        facet: str,
        locked: bool,
    ) -> tuple[str, ...] | None:
        """The kinds a question of kinds alone leaves out, where they hold fewer files than it
        keeps, so its stored column less theirs is cheaper than its own; else None."""
        kinds = _cut_to(asset_filter, "media")
        # Behind a shut vault's placeholders a column leaves out a hidden name, and its Has row a
        # file whose only names are hidden, which no stored count can tell: it is counted whole.
        if kinds is None or len(stored) != 1 or locked:
            return None
        reveal = self._reveal_existence(viewer)
        hidden_only = asked.hidden_only
        kept, _ = _shown(stored[0], reveal=reveal, named=1, hidden_only=hidden_only)
        stats = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        every, _ = _shown(stats, reveal=reveal, named=1, hidden_only=hidden_only)
        if every - kept >= kept:
            return None
        return tuple(sorted(MEDIA_TYPES - kinds))

    async def _by_complement(
        self,
        facet: str,
        others: tuple[str, dict[str, object]] | None,
        params: dict[str, object],
        size: int,
        given: tuple[Sequence[Any], Sequence[Any]] | None = None,
    ) -> tuple[list[dict[str, Any]], int | None]:
        """A column read as the stored column less the column of the files `others` keeps, a
        condition and its binds (None: none), with the files carrying the dimension at all for a
        presence facet, the same way; `given` holds those two already read (`_subtracted`)."""
        joins, value = FACETS[facet]
        label = FACET_LABELS.get(facet, "")
        every = await self._db.fetch_all(STORED_COLUMNS[facet], params | {"limit": _EVERY_VALUE})
        where, bound = others or ("0", {})
        theirs = params | bound | {"limit": _EVERY_VALUE}
        left: dict[str, int] = {}
        has: int | None = None
        if others is not None:
            column = facet_query(where, joins=joins, value=value, extra=concealed_value(facet))
            for row in given[0] if given else await self._db.fetch_all(column, theirs):
                left[str(row["facet_value"])] = int(row["files"])
        if facet in FACET_PRESENCE:
            link, _ = FACET_PRESENCE[facet]
            asked = params | {"presence": "has_" + facet}
            some = await self._db.fetch_all(STORED_PRESENCE, asked)
            gone = (
                given[1]
                if given
                else await self._db.fetch_all(facet_query(where, joins=link, value="'any'"), theirs)
                if others is not None
                else []
            )
            has = _files_of(some) - _files_of(gone)
        less = [
            (int(row["files"]) - left.get(str(row["facet_value"]), 0), str(row["facet_value"]), row)
            for row in every
        ]
        less = sorted(
            (one for one in less if one[0] > 0),
            key=lambda one: (-one[0], _tie_order(facet, one[1])),
        )
        rows: list[dict[str, Any]] = [
            {
                "facet_value": value,
                "files": files,
                **({"facet_label": row["facet_label"]} if label else {}),
            }
            for files, value, row in less[:size]
        ]
        return rows, has

    async def _links_first(
        self, viewer: Viewer, facet: str, stored: Sequence[_Count | None], asked: _Asked
    ) -> bool:
        """Whether a column is read from its own links rather than from the files the filter keeps
        (`AssetFilter.predicate`): when fewer files carry the dimension at all than the one stored
        term the question is, as a handful of tags against every video."""
        if facet not in FACET_PRESENCE or len(stored) != 1:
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
                facet_query(where, joins=link, value="'any'", extra=kept if locked else ""),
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
