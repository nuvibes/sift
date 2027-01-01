# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from sift.kernel.access import alias_sources
from sift.kernel.access.constraints import (
    NO_FILTER,
    NO_NARROWING,
    AssetFilter,
    EntityNarrowing,
    Where,
)
from sift.kernel.access.repository.core import _POINT_WHERE, RepositoryCore
from sift.kernel.access.repository.entities import (
    _ALIAS_TARGETS,
    ENTITY_SORT_SEEN,
    PERSON_BY_ID,
    _entity_sort,
    people_position,
    people_query,
)
from sift.kernel.access.repository.views import (
    AliasMatch,
    FacetCount,
    PeoplePage,
    PersonSuggestion,
    ShownCover,
    _is_object_id,
    _like_anywhere,
    _like_prefix,
    _shown_cover,
    _suggested,
)
from sift.kernel.access.repository.walls import (
    _one_seam,
    covers_by_ids,
    only_values_of,
    own_tags_of,
    plain_order,
    shown_by_ids,
)
from sift.kernel.access.viewer import Viewer
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.sql_splice import splice


def username_sites_of(asset_filter: AssetFilter) -> str | None:
    return only_values_of(asset_filter, "sites")


_PEOPLE_BY_IDS = _one_seam(
    people_query(_POINT_WHERE),
    "people_query",
    "AND (:person_ids IS NULL OR p.id IN (SELECT value FROM json_each(:person_ids)))",
    "AND p.id IN (SELECT value FROM json_each(:person_ids))",
)

_PEOPLE_COVERS_BY_IDS = covers_by_ids(_PEOPLE_BY_IDS, "_PEOPLE_BY_IDS")

_PEOPLE_SHOWN_BY_IDS = shown_by_ids(_PEOPLE_BY_IDS, "_PEOPLE_BY_IDS")

_KNOWN_PEOPLE = splice(
    """
SELECT v.*, k.faces AS known_faces, k.starters AS known_starters,
       COUNT(*) OVER () AS known_total,
       SUM(k.faces > 0 AND NOT (v.keep_local OR v.keep_from_swaps)) OVER () AS known_shareable
  FROM ({{WALL}}) AS v
  JOIN face_reference_counts k ON k.person_id = v.id
  JOIN people n ON n.id = v.id
 WHERE (:known_name = '' OR n.name LIKE :known_like ESCAPE '\\')
 ORDER BY COALESCE(n.name_sort, n.name), v.id
 LIMIT :known_limit OFFSET :known_offset
""",
    WALL=_one_seam(
        people_query(_POINT_WHERE),
        "people_query",
        "AND (:person_ids IS NULL OR p.id IN (SELECT value FROM json_each(:person_ids)))",
        "AND p.id IN (SELECT person_id FROM face_reference_counts)",
    ),
)


@dataclass(frozen=True, slots=True)
class KnownPeoplePage:
    people: list[tuple[PersonSuggestion, int, int]]
    total: int
    shareable: int


class PeopleReads(RepositoryCore):
    async def people_facets(
        self,
        viewer: Viewer,
        facet: str,
        *,
        limit: int = 24,
        prefix: str = "",
        anywhere: bool = False,
        site_id: str | None = None,
        asset_filter: AssetFilter = NO_FILTER,
        narrowing: EntityNarrowing = NO_NARROWING,
        match: str | None = None,
        among: Sequence[str] | None = None,
    ) -> list[FacetCount]:
        return await self._entity_facets(
            "person",
            facet,
            asset_filter=asset_filter,
            narrowing=narrowing,
            match=match,
            among=among,
            params=self._person_params(
                viewer,
                person_id=None,
                site_id=site_id,
                prefix=prefix,
                anywhere=anywhere,
                limit=max(1, min(limit, MAX_PAGE_SIZE)),
                asset_filter=asset_filter,
            ),
        )

    async def suggest_people(
        self,
        viewer: Viewer,
        prefix: str = "",
        *,
        limit: int = 20,
        offset: int = 0,
        site_id: str | None = None,
        anywhere: bool = False,
        sort: str = ENTITY_SORT_SEEN,
        asset_filter: AssetFilter = NO_FILTER,
        narrowing: EntityNarrowing = NO_NARROWING,
        count_narrowed: bool = False,
    ) -> PeoplePage:
        if limit < 1:
            raise ValueError("a suggestion list needs at least one row")
        limit = min(limit, MAX_PAGE_SIZE)

        where, bound = asset_filter.predicate()
        narrowed, picked = narrowing.predicate()
        params = self._person_params(
            viewer,
            person_id=None,
            site_id=site_id,
            prefix=prefix,
            anywhere=anywhere,
            limit=limit,
            offset=max(0, offset),
            sort=sort,
            asset_filter=asset_filter,
            count_narrowed=count_narrowed,
        )
        rows = await self._db.fetch_all(
            people_query(
                where,
                narrowed,
                plain=plain_order(
                    params, "person_id", "person_ids", "site_id", "username_sites", "own_tags"
                ),
            ),
            bound | picked | params,
        )
        total = int(rows[0]["total_count"]) if rows else 0
        return PeoplePage(items=[_suggested(row) for row in rows], total=total)

    def _person_params(
        self,
        viewer: Viewer,
        *,
        person_id: str | None,
        person_ids: str | None = None,
        site_id: str | None = None,
        prefix: str = "",
        anywhere: bool = False,
        limit: int,
        offset: int = 0,
        sort: str = ENTITY_SORT_SEEN,
        asset_filter: AssetFilter = NO_FILTER,
        count_narrowed: bool = False,
    ) -> dict[str, object]:
        return {
            "viewer": viewer.id,
            "is_admin": 1 if viewer.is_admin else 0,
            "list_empty": self._lists_empty_rows(viewer, asset_filter),
            "reveal": self._reveal_existence(viewer),
            "reveal_named": self._reveal_named(viewer),
            "by_id": 1 if person_id is not None or person_ids is not None else 0,
            "person_id": person_id,
            "person_ids": person_ids,
            "site_id": site_id,
            "username_sites": username_sites_of(asset_filter),
            "own_tags": own_tags_of(asset_filter),
            "prefix": prefix,
            "like": _like_anywhere(prefix) if anywhere else _like_prefix(prefix),
            "entity_sort": _entity_sort(sort),
            "count_narrowed": 1 if count_narrowed else 0,
            "limit": limit,
            "offset": offset,
        }

    async def position_of_person(
        self,
        viewer: Viewer,
        person_id: str,
        prefix: str = "",
        *,
        site_id: str | None = None,
        anywhere: bool = False,
        sort: str = ENTITY_SORT_SEEN,
        asset_filter: AssetFilter = NO_FILTER,
        narrowing: EntityNarrowing = NO_NARROWING,
        count_narrowed: bool = False,
    ) -> int | None:
        if not _is_object_id(person_id):
            return None

        where, bound = asset_filter.predicate()
        narrowed, picked = narrowing.predicate()
        rows = await self._db.fetch_all(
            people_position(where, narrowed),
            bound
            | picked
            | self._person_params(
                viewer,
                person_id=None,
                site_id=site_id,
                prefix=prefix,
                anywhere=anywhere,
                limit=1,
                sort=sort,
                asset_filter=asset_filter,
                count_narrowed=count_narrowed,
            )
            | {"position_of": person_id},
        )
        if not rows:
            return None
        return int(rows[0]["position"]) - 1

    async def visible_person(self, viewer: Viewer, person_id: str) -> PersonSuggestion | None:
        if not _is_object_id(person_id):
            return None
        rows = await self._db.fetch_all(
            PERSON_BY_ID,
            self._unfiltered() | self._person_params(viewer, person_id=person_id, limit=1),
        )
        return _suggested(rows[0]) if rows else None

    async def not_found_by(self, viewer: Viewer, text: str | None) -> tuple[Where, ...]:
        return await alias_sources.not_found_by(self._db, viewer, text)

    async def visible_people(
        self, viewer: Viewer, person_ids: Sequence[str]
    ) -> dict[str, PersonSuggestion]:
        wanted = sorted(set(person_ids))
        found: dict[str, PersonSuggestion] = {}
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            chunk = wanted[start : start + MAX_PAGE_SIZE]
            rows = await self._db.fetch_all(
                _PEOPLE_BY_IDS,
                self._unfiltered()
                | self._person_params(
                    viewer, person_id=None, person_ids=json.dumps(chunk), limit=len(chunk)
                ),
            )
            for row in rows:
                one = _suggested(row)
                found[one.id] = one
        return found

    async def people_covers(
        self, viewer: Viewer, person_ids: Sequence[str]
    ) -> dict[str, ShownCover]:
        wanted = sorted(set(person_ids))
        found: dict[str, ShownCover] = {}
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            chunk = wanted[start : start + MAX_PAGE_SIZE]
            rows = await self._db.fetch_all(
                _PEOPLE_COVERS_BY_IDS,
                self._unfiltered()
                | self._person_params(
                    viewer, person_id=None, person_ids=json.dumps(chunk), limit=len(chunk)
                ),
            )
            found.update((one.id, one) for one in map(_shown_cover, rows))
        return found

    async def people_shown(self, viewer: Viewer, person_ids: Sequence[str]) -> set[str]:
        wanted = sorted(set(person_ids))
        shown: set[str] = set()
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            chunk = wanted[start : start + MAX_PAGE_SIZE]
            rows = await self._db.fetch_all(
                _PEOPLE_SHOWN_BY_IDS,
                self._unfiltered()
                | self._person_params(
                    viewer, person_id=None, person_ids=json.dumps(chunk), limit=len(chunk)
                ),
            )
            shown.update(str(row["id"]) for row in rows)
        return shown

    async def known_people_page(
        self, viewer: Viewer, *, name: str = "", offset: int = 0, limit: int | None = None
    ) -> KnownPeoplePage:
        params = (
            self._unfiltered()
            | self._person_params(viewer, person_id=None, limit=-1)
            | {
                "by_id": 1,
                "known_name": name,
                "known_like": _like_anywhere(name),
                "known_limit": -1 if limit is None else max(0, limit),
                "known_offset": max(0, offset),
            }
        )
        rows = await self._db.fetch_all(_KNOWN_PEOPLE, params)
        if not rows and offset > 0:
            first = await self._db.fetch_all(
                _KNOWN_PEOPLE, params | {"known_limit": 1, "known_offset": 0}
            )
            return KnownPeoplePage(
                people=[],
                total=int(first[0]["known_total"]) if first else 0,
                shareable=int(first[0]["known_shareable"] or 0) if first else 0,
            )
        return KnownPeoplePage(
            people=[
                (_suggested(row), int(row["known_faces"]), int(row["known_starters"]))
                for row in rows
            ],
            total=int(rows[0]["known_total"]) if rows else 0,
            shareable=int(rows[0]["known_shareable"] or 0) if rows else 0,
        )

    async def resolve_alias_targets(
        self, viewer: Viewer, term: str, *, limit: int = 20
    ) -> AliasMatch:
        if limit < 1:
            raise ValueError("a suggestion list needs at least one row")
        limit = min(limit, MAX_PAGE_SIZE)

        cleaned = term.strip()
        if not cleaned:
            return AliasMatch(term=cleaned, person_ids=())

        rows = await self._db.fetch_all(
            _ALIAS_TARGETS,
            {
                "viewer": viewer.id,
                "is_admin": 1 if viewer.is_admin else 0,
                "reveal": self._reveal_existence(viewer),
                "reveal_named": self._reveal_named(viewer),
                "term": cleaned,
                "limit": limit,
            },
        )
        return AliasMatch(term=cleaned, person_ids=tuple(row["id"] for row in rows))
