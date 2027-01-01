# SPDX-License-Identifier: AGPL-3.0-or-later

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

_MARKED_REST: dict[str, tuple[str | None, str]] = {
    "fav": ("favorite", "no"),
    "rating": ("rated", "none"),
    "o_count": ("o_counted", "0"),
    "viewed": ("opened", "none"),
    "loops": ("looped", "none"),
    "pmv": ("pmv_creator", "no"),
    "enrichment": ("asked_or_local", "never"),
    "created": ("made_here", "library"),
    "sharing": (None, "none"),
}

_EVERY_VALUE = 1_000_000

_NOCASE = frozenset({"tags", "sites", "usernames"})

_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _tie_order(facet: str, value: str) -> str:
    return value.translate(_ASCII_LOWER) if facet in _NOCASE else value


def _absent_term(asset_filter: AssetFilter) -> Where | None:
    terms = _terms(asset_filter.where)
    if len(terms) != 1 or not isinstance(terms[0], Not):
        return None
    part = terms[0].part
    if not isinstance(part, Where) or part.values or not part.key.startswith("has_"):
        return None
    return part if part.key.removeprefix("has_") in PRESENCE_LINKS else None


def _carrying(less: Where, *, theirs: bool) -> tuple[str, dict[str, object]]:
    if less.key == "media_type":
        return AssetFilter(where=less).predicate(whole=not theirs)
    where, bound = AssetFilter(where=less).predicate(whole=True)
    link, _ = PRESENCE_LINKS[less.key.removeprefix("has_")]
    return f"a.id IN (SELECT pl.asset_id FROM {link}) AND {where}", bound  # noqa: S608


def _only_opened(asset_filter: AssetFilter) -> bool:
    terms = _terms(asset_filter.where)
    return len(terms) == 1 and isinstance(terms[0], Where) and terms[0].key == "opened"


def _counts_below(
    facet: str,
    stored: bool,
    words: WordMatches | None,
    asset_filter: AssetFilter,
) -> bool:
    return (
        facet == "in"
        and stored
        and words is None
        and not _constrains(asset_filter.where)
        and not asset_filter.folder_scope
        and asset_filter.folder_depth is FolderDepth.SUBTREE
    )


LESS_WALKED = "walked"
LESS_KEPT = "kept"
LESS_NOTHING = "nothing"


@dataclass(frozen=True, slots=True)
class _Column:
    facet: str
    label: str
    query: str
    params: dict[str, object]
    size: int
    cut: frozenset[str] | None
    walks: bool
    empty: bool
    asset_filter: AssetFilter
    asked: _Asked
    where: str
    bound: dict[str, object]
    stored: list[_Count | None]
    whole: bool
    locked: bool
    by_kind: frozenset[str] | None = None
    by_viewed: bool = False
    by_thing: tuple[str, str] | None = None
    has_by_thing: bool = False
    links_first: bool = False
    less: Where | None = None
    less_from: str = LESS_WALKED
    rest: str | None = None
    has_kept: bool = False
    bare: bool = False
    subtree: bool = False
    theirs: bool = False
    words: WordMatches | None = None
    folders: tuple[Folder, ...] = ()

    @property
    def placed(self) -> bool:
        return self.facet == "in" and self.walks


@dataclass(frozen=True, slots=True)
class _Kept:
    by_kind: frozenset[str] | None = None
    by_viewed: bool = False
    by_thing: tuple[str, str] | None = None
    has_by_thing: bool = False
    less: Where | None = None
    less_from: str = LESS_WALKED


def _asks_presence(column: _Column) -> bool:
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
    if stored:
        return stored_for(STORED_COLUMNS[facet], theirs=theirs)
    joins, value = facet_of(facet, theirs=theirs)
    if listed:
        joins = joins.replace("LEFT JOIN", "JOIN", 1)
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
    if facet not in _MARKED_REST or words is not None or label or kept != _Kept():
        return None
    marked = _MARKED_REST[facet][0]
    if theirs and (marked is None or marked in _ROW_LEAVES):
        return None
    if _constrains(asset_filter.where) and not (whole and len(stored) == 1):
        return None
    return _MARKED_REST[facet][1]


def _part_way(facet: str, asset_filter: AssetFilter) -> bool:
    return facet == "viewed" and not _constrains(asset_filter.where) and not asset_filter.leaving


def _marked_files(facet: str, rest: str | None, asset_filter: AssetFilter) -> AssetFilter:
    marked = _MARKED_REST[facet][0] if rest is not None else None
    if marked is None:
        return asset_filter
    return asset_filter.also(Where("resuming" if _part_way(facet, asset_filter) else marked))


def _lists_its_files(facet: str, rest: str | None) -> bool:
    return rest is not None and _MARKED_REST[facet][0] is None


_SHARING_READ = 4


def sharing_apart(rows: Sequence[Any]) -> list[dict[str, Any]]:
    files = {str(row["facet_value"]): int(row["files"]) for row in rows}
    both = files.pop(BOTH_WAYS, 0)
    if both:
        files |= {way: files.get(way, 0) + both for way in ("shared", "restricted")}
    return [
        {"facet_value": value, "files": count}
        for value, count in sorted(files.items(), key=lambda one: (-one[1], one[0]))
    ]


def _has_is_kept(facet: str, locked: bool, stored: bool, kept: _Kept) -> bool:
    by_kind = kept.by_kind is not None and facet in BY_KIND_PRESENCE
    return locked and facet in FACET_PRESENCE and (stored or by_kind)


def _from_its_links(column: _Column) -> _Column:
    link, _ = PRESENCE_LINKS[column.facet]
    where = f"a.id IN (SELECT pl.asset_id FROM {link}) AND ({column.where})"  # noqa: S608
    if not column.walks:
        return replace(column, where=where)
    query = _read_as(column.facet, where, column.label, False, column.theirs)
    return replace(column, where=where, query=query)


def _read_size(viewer: Viewer, column: _Column) -> int:
    if column.facet == "sharing":
        return max(column.size, _SHARING_READ)
    return _EVERY_VALUE if _told_apart(viewer, column.facet) else column.size


def _told_apart(viewer: Viewer, facet: str) -> bool:
    return facet == "in" and not viewer.is_admin


def _unlimited(params: Mapping[str, object]) -> str:
    own = ("limit", FOLDERS_SHOWN)
    return repr(sorted((name, value) for name, value in params.items() if name not in own))


def _shown_folders(viewer: Viewer, folders: Sequence[Folder]) -> str:
    shown = folders_named(folders, "", viewer)
    return json.dumps([one for ids in shown.values() for one in ids])


def _names_borne(
    viewer: Viewer, folders: Sequence[Folder], *, spelled: bool = False
) -> dict[str, str]:
    shown = folders_named(folders, "", viewer)
    names = {one: name for name, ids in shown.items() for one in ids if name}
    return {one.id: one.name for one in folders if one.id in names} if spelled else names


def _files_of(rows: Sequence[Any]) -> int:
    return int(rows[0]["files"]) if rows else 0
