# SPDX-License-Identifier: AGPL-3.0-or-later
"""One facet column under a wall of files, decided: what it is read from and the rules that
decide it, which read nothing themselves."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from sift.kernel.access.constraints import (
    PRESENCE_LINKS,
    AssetFilter,
    FolderDepth,
    Not,
    Where,
)
from sift.kernel.access.repository.asset_facets import (
    FACET_PRESENCE,
    FOLDERS_SHOWN,
    STORED_COLUMNS,
    folders_named,
)
from sift.kernel.access.repository.assets import (
    concealed_value,
    facet_query,
)
from sift.kernel.access.repository.facets_by_kind import BY_KIND_PRESENCE
from sift.kernel.access.repository.read_file_counts import (
    _ROW_LEAVES,
    WordMatches,
    _Asked,
    _constrains,
    _Count,
    _terms,
)
from sift.kernel.access.repository.their_facets import facet_of, stored_for
from sift.kernel.access.repository.views import Folder
from sift.kernel.access.shared_files import BOTH_WAYS
from sift.kernel.access.viewer import Viewer

#: The columns where a file holds any value but one only with a mark of the viewer's or a Loop:
#: the condition that is exactly those files, and the value every other file holds. Where the
#: wall's total is stored, the marked files are grouped and the rest is the total less them.
_MARKED_REST: dict[str, tuple[str | None, str]] = {
    "fav": ("favorite", "no"),
    "rating": ("rated", "none"),
    "o_count": ("o_counted", "0"),
    "viewed": ("opened", "none"),
    "loops": ("looped", "none"),
    "pmv": ("pmv_creator", "no"),
    # Kept local or asked at least once is every file with another value.
    "enrichment": ("asked_or_local", "never"),
    "created": ("made_here", "library"),
    # No condition: the column's own join lists them (`_lists_its_files`).
    "sharing": (None, "none"),
}

#: Every value of a column, read whole where one column is taken from another.
_EVERY_VALUE = 1_000_000

#: The columns valued by a name that sorts without regard to ASCII case (`COLLATE NOCASE`), so a
#: column taken from another breaks a tie as the column's own statement does.
_NOCASE = frozenset({"tags", "sites", "usernames"})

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


def _carrying(less: Where, *, theirs: bool) -> tuple[str, dict[str, object]]:
    """The files a column is read less: those of some kinds, or those carrying a presence
    dimension, read from its links: its condition, a test of one file, under a list of the files
    linked at all, so the read costs the links, not the library."""
    if less.key == "media_type":
        return AssetFilter(where=less).predicate(whole=not theirs)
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
    asset_filter: AssetFilter,
) -> bool:
    """Whether the folder column is the stored one under nothing narrowing, which counts each
    name with everything below it rather than the files directly in folders so named, the
    concealed ones alone included."""
    return (
        facet == "in"
        and stored
        and words is None
        and not _constrains(asset_filter.where)
        and not asset_filter.folder_scope
        and asset_filter.folder_depth is FolderDepth.SUBTREE
    )


#: The files carrying a dimension: walked, counted off what is kept of them
#: (`facets_carrying.CARRYING_COLUMNS`), or none of the viewer's.
LESS_WALKED = "walked"
LESS_KEPT = "kept"
LESS_NOTHING = "nothing"


@dataclass(frozen=True, slots=True)
class _Column:
    """One facet column, decided: how its rows are read and what its Has and No rows need."""

    facet: str
    label: str
    query: str
    params: dict[str, object]
    size: int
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
    #: Read as the stored column less these files: under the absence of a dimension those that
    #: carry it (`_absent`), under some kinds those of the others (`_others`); or None.
    less: Where | None = None
    #: Where what `less` takes away is read (`LESS_WALKED` and beside it).
    less_from: str = LESS_WALKED
    #: The value the files outside `_MARKED_REST`'s condition hold, where the column groups only
    #: the marked files and counts the rest from the stored total (`_with_rest`), or None.
    rest: str | None = None
    #: Behind placeholders, its Has row is a kept count less the concealed files it leaves out.
    has_kept: bool = False
    #: None of the viewer's files carries the dimension: no value, and a Has row of none.
    bare: bool = False
    #: The folder column under nothing narrowing: each name counted with everything below it, as
    #: choosing one filters (`folder_names_counted`), not the files directly in folders so named.
    subtree: bool = False
    #: Read for anybody but an admin: from their own files first (`facet_query`).
    theirs: bool = False
    #: The words the filter matches, which a folder name walked again is read under.
    words: WordMatches | None = None
    #: The folder column's folders the viewer may see, read once for every use of the column.
    folders: tuple[Folder, ...] = ()

    @property
    def placed(self) -> bool:
        """The folder column of a walk: its files grouped by the folders holding their copies
        (`PLACES_ARM`), each group then counted under every name above it."""
        return self.facet == "in" and self.walks


@dataclass(frozen=True, slots=True)
class _Kept:
    """Which counts kept for it a column is read from (`_kept_source`); none of them, it is read
    from the stored column or the files the filter keeps."""

    by_kind: frozenset[str] | None = None
    by_viewed: bool = False
    by_thing: tuple[str, str] | None = None
    has_by_thing: bool = False
    less: Where | None = None
    less_from: str = LESS_WALKED


def _asks_presence(column: _Column) -> bool:
    """Whether a column's Has row is counted from the files the filter keeps (`_facet_presence`)."""
    return (
        column.facet in FACET_PRESENCE
        and not column.empty
        and not column.bare
        and column.less is None
        and not column.has_by_thing
        and not column.has_kept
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


def _read_as(
    facet: str, where: str, label: str, stored: bool, theirs: bool, *, listed: bool = False
) -> str:
    """A column's statement: its stored counts, or the files the filter keeps grouped by it,
    with `listed` those of its own join alone (`_lists_its_files`)."""
    if stored:
        return stored_for(STORED_COLUMNS[facet], theirs=theirs)
    joins, value = facet_of(facet, theirs=theirs)
    if listed:
        joins = joins.replace("LEFT JOIN", "JOIN", 1)
    # A concealed value never reaches the group; its files count under their other values.
    return facet_query(
        where, joins=joins, value=value, label=label, extra=concealed_value(facet), theirs=theirs
    )


def _marked_rest(
    facet: str,
    label: str,
    kept: _Kept,
    asset_filter: AssetFilter,
    stored: Sequence[_Count | None],
    whole: bool,
    words: WordMatches | None,
    theirs: bool,
) -> str | None:
    """The value a `_MARKED_REST` column's unmarked files hold, where it groups only the marked
    files: read from no other counts, on a wall whose total `_page_total` reads stored. For
    anybody but an admin only where the marked files are found among their own."""
    if facet not in _MARKED_REST or words is not None or label or kept != _Kept():
        return None
    marked = _MARKED_REST[facet][0]
    if theirs and (marked is None or marked in _ROW_LEAVES):
        return None
    if _constrains(asset_filter.where) and not (whole and len(stored) == 1):
        return None
    return _MARKED_REST[facet][1]


def _part_way(facet: str, asset_filter: AssetFilter) -> bool:
    """Whether the View status column's opened files are counted, not grouped: under nothing that
    narrows, where the count kept of what the viewer opened holds exactly them."""
    return facet == "viewed" and not _constrains(asset_filter.where) and not asset_filter.leaving


def _marked_files(facet: str, rest: str | None, asset_filter: AssetFilter) -> AssetFilter:
    """The files a column groups: with a `rest`, the marked ones alone."""
    marked = _MARKED_REST[facet][0] if rest is not None else None
    if marked is None:
        return asset_filter
    return asset_filter.also(Where("resuming" if _part_way(facet, asset_filter) else marked))


def _lists_its_files(facet: str, rest: str | None) -> bool:
    """Whether a column's marked files are listed by its own join, read alone from that list: a
    condition as well would list them twice."""
    return rest is not None and _MARKED_REST[facet][0] is None


#: How many values the Sharing status column is read as, before `sharing_apart`.
_SHARING_READ = 4


def sharing_apart(rows: Sequence[Any]) -> list[dict[str, Any]]:
    """Sharing status with each file both shared and restricted counted under the two,
    ordered as a column is."""
    files = {str(row["facet_value"]): int(row["files"]) for row in rows}
    both = files.pop(BOTH_WAYS, 0)
    if both:
        files |= {way: files.get(way, 0) + both for way in ("shared", "restricted")}
    return [
        {"facet_value": value, "files": count}
        for value, count in sorted(files.items(), key=lambda one: (-one[1], one[0]))
    ]


def _has_is_kept(facet: str, locked: bool, stored: bool, kept: _Kept) -> bool:
    """Whether a Has row behind placeholders is read off a kept count (`_has_kept`)."""
    by_kind = kept.by_kind is not None and facet in BY_KIND_PRESENCE
    return locked and facet in FACET_PRESENCE and (stored or by_kind)


def _from_its_links(column: _Column) -> _Column:
    """A `links_first` column no other shares a walk with: its files listed from its links, which
    SQLite left to itself may instead look for in every file the filter keeps."""
    link, _ = PRESENCE_LINKS[column.facet]
    where = f"a.id IN (SELECT pl.asset_id FROM {link}) AND ({column.where})"  # noqa: S608
    if not column.walks:
        return replace(column, where=where)
    query = _read_as(column.facet, where, column.label, False, column.theirs)
    return replace(column, where=where, query=query)


def _read_size(viewer: Viewer, column: _Column) -> int:
    """How many rows to read for a column: every value where they are cut after reading."""
    if column.facet == "sharing":
        return max(column.size, _SHARING_READ)
    return _EVERY_VALUE if _told_apart(viewer, column.facet) else column.size


def _told_apart(viewer: Viewer, facet: str) -> bool:
    """Whether a column is kept to the names of folders this viewer may see: anybody but an
    admin is never told the name of a folder a file sits in that was not shared with them."""
    return facet == "in" and not viewer.is_admin


def _unlimited(params: Mapping[str, object]) -> str:
    """A column's binds less its own limit and the folder column's own list, so columns of one
    filter walk together."""
    own = ("limit", FOLDERS_SHOWN)
    return repr(sorted((name, value) for name, value in params.items() if name not in own))


def _shown_folders(viewer: Viewer, folders: Sequence[Folder]) -> str:
    """The folders a name resolves to for `in:`, which the folder column under a filter reads."""
    shown = folders_named(folders, "", viewer)
    return json.dumps([one for ids in shown.values() for one in ids])


def _names_borne(
    viewer: Viewer, folders: Sequence[Folder], *, spelled: bool = False
) -> dict[str, str]:
    """The name each folder the viewer is shown counts under, by id: the one `in:` reads for
    every spelling of it, or with `spelled` the folder's own."""
    shown = folders_named(folders, "", viewer)
    names = {one: name for name, ids in shown.items() for one in ids if name}
    return {one.id: one.name for one in folders if one.id in names} if spelled else names


def _files_of(rows: Sequence[Any]) -> int:
    """The `files` of a one-row count; no row is none."""
    return int(rows[0]["files"]) if rows else 0
