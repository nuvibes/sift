# SPDX-License-Identifier: AGPL-3.0-or-later
"""The People wall and its lookups, scoped to the viewer asking."""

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
    """The Sites a People wall is filtered to, as the JSON array it binds, when that is ALL it is.

    A Site's People are those with a file there OR a username there
    (`_A_USERNAME_SHOWS_ITS_PERSON`). Read off the file filter every reader of the wall already
    carries, so the list, its count and its facets describe the same people. Exactly one `sites`
    condition and nothing else, or None: anything else falls back to files, which can only show
    fewer people, never more.
    """
    return only_values_of(asset_filter, "sites")


#: A handful of people by id, as the unfiltered People wall draws them, off the stored counts, each
#: sought by its id: the wall's own `:person_ids` test reads every person to keep a few.
_PEOPLE_BY_IDS = _one_seam(
    people_query(_POINT_WHERE),
    "people_query",
    "AND (:person_ids IS NULL OR p.id IN (SELECT value FROM json_each(:person_ids)))",
    "AND p.id IN (SELECT value FROM json_each(:person_ids))",
)

#: The same people by id with their covers and nothing else: what a chip asks (`covers_by_ids`).
_PEOPLE_COVERS_BY_IDS = covers_by_ids(_PEOPLE_BY_IDS, "_PEOPLE_BY_IDS")

#: Which of them this viewer may be shown, and nothing about them (`shown_by_ids`).
_PEOPLE_SHOWN_BY_IDS = shown_by_ids(_PEOPLE_BY_IDS, "_PEOPLE_BY_IDS")

#: Everybody with reference faces this viewer may be shown, as the unfiltered wall reads them, one
#: page in the order of their names; beside each row how many match and how many of those may
#: leave the machine. The wall's rules decide who is visible, `face_reference_counts` who is known.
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
    """One page of `known_people_page`: each person with her reference faces and starters, and
    how many people match and may be shared in all."""

    people: list[tuple[PersonSuggestion, int, int]]
    total: int
    shareable: int


class PeopleReads(RepositoryCore):
    """The scoped reads of people."""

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
        """What the people on this wall are made of, along one dimension, under every filtering
        the listing takes, so the panel describes the wall as it is being looked at."""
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
        """People this viewer may know about, most-seen first: the one people suggester.

        The name only; an alias or a username is `resolve_alias_targets`. `anywhere` matches inside
        the name, for the box that filters the wall, where a surname must find somebody. `site_id`
        is a Site's People. `count_narrowed` makes a row's number how many of theirs are on THIS
        wall, which a card that opens the filtered wall has to say; off, every file of theirs.
        """
        if limit < 1:
            raise ValueError("a suggestion list needs at least one row")
        limit = min(limit, MAX_PAGE_SIZE)

        where, bound = asset_filter.predicate()
        # ...and the wall's OWN rows, filtered by what the thing is rather than by its files. A
        # second seam beside the file filter rather than part of it; see `_row_narrowed`.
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
        # Nothing on the page means nothing to read a total from: nobody, or past the end.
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
        """What the people statement binds. One place; see `_tag_params`. `count_narrowed` is off
        for a by-id read: a person's own page counts every file of theirs this viewer may see."""
        return {
            "viewer": viewer.id,
            "is_admin": 1 if viewer.is_admin else 0,
            "list_empty": self._lists_empty_rows(viewer, asset_filter),
            "reveal": self._reveal_existence(viewer),
            "reveal_named": self._reveal_named(viewer),
            # A read naming its row by id keeps the name of a row the walls draw as a locked tile;
            # see `_LOCKED_TILE`. Worked out here, beside the id it is about, so no caller can
            # bind the id and forget the other.
            "by_id": 1 if person_id is not None or person_ids is not None else 0,
            "person_id": person_id,
            # A set of ids, for the batched read; None is no filter. See `visible_people`.
            "person_ids": person_ids,
            "site_id": site_id,
            # A wall filtered to one Site and nothing else also lists the people with a USERNAME
            # there. Off the same filter the statement filters by, so no caller can bind one and
            # not the other. See `username_sites_of`.
            "username_sites": username_sites_of(asset_filter),
            # ...and one filtered to one tag, the people carrying it themselves. See
            # `own_tags_of`.
            "own_tags": own_tags_of(asset_filter),
            "prefix": prefix,
            "like": _like_anywhere(prefix) if anywhere else _like_prefix(prefix),
            "entity_sort": _entity_sort(sort),
            # Which tally a card on this wall prints. See `suggest_people`.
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
        """How far into the People wall somebody sits, counting from zero. None if they are not in it.

        What `position_of` is for the grid: the address carries the person, and this turns it back
        into a place. Every argument matches `suggest_people`, the file filter, the row filter and
        `count_narrowed` included, since a position only means anything in the list it came from.
        None for somebody this viewer may not be shown and for an id never minted, alike.
        """
        # An id that is not an id matches nothing, and is never bound as NULL: the statement reads
        # a NULL here as "no filter" and would answer with the position of an arbitrary row.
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
                # The wall is never filtered to one person, and this must not be either: binding an
                # id here would rank a list of one and every answer would be position zero. Neither
                # by-id filtering is bound, for that one reason.
                person_id=None,
                site_id=site_id,
                prefix=prefix,
                anywhere=anywhere,
                # Not read by this statement: it ranks the whole wall and picks one row out of the
                # ranking. Bound anyway, because `_person_params` binds everything the people
                # statement can take and that is the whole point of there being one place. Writing
                # this dictionary out by hand would leave a parameter added there unbound here, and
                # the failure is a hard error at the driver.
                limit=1,
                sort=sort,
                asset_filter=asset_filter,
                count_narrowed=count_narrowed,
            )
            | {"position_of": person_id},
        )
        if not rows:
            return None
        # ROW_NUMBER counts from one and an offset counts from zero. Converted here, once, rather
        # than at each caller.
        return int(rows[0]["position"]) - 1

    async def visible_person(self, viewer: Viewer, person_id: str) -> PersonSuggestion | None:
        """One person, if this viewer may be shown them; None is "no such person" and "not for you"
        alike. The list's own query, filtered to one id, never a second opinion about who exists."""
        # A non-id is never bound: the statement reads a NULL as "no filter".
        if not _is_object_id(person_id):
            return None
        rows = await self._db.fetch_all(
            PERSON_BY_ID,
            self._unfiltered() | self._person_params(viewer, person_id=person_id, limit=1),
        )
        return _suggested(rows[0]) if rows else None

    async def not_found_by(self, viewer: Viewer, text: str | None) -> tuple[Where, ...]:
        """See `alias_sources.not_found_by`."""
        return await alias_sources.not_found_by(self._db, viewer, text)

    async def visible_people(
        self, viewer: Viewer, person_ids: Sequence[str]
    ) -> dict[str, PersonSuggestion]:
        """The people among these ids that this viewer may be shown, keyed by id: the batched
        `visible_person`. Absent is "not allowed" and "not there" alike. Bounded by the caller's
        list, never a page. No `_is_object_id` guard: the ids bind as a JSON array, where a non-id
        simply matches nothing.
        """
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
        """The covers of the people among these ids that this viewer may be shown, keyed by id:
        `visible_people` with nothing read but the cover, for a chip that only asks whether it has
        a picture. Absent is "not allowed" and "not there" alike."""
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
        """Which of these ids `visible_people` would answer for, read without the rows: a list
        that names one page asks this of all of it."""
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
        """The people with reference faces this viewer may be shown, named like `name` anywhere,
        ordered by name and paged in the statement: `limit` None is everyone. Named as a by-id read
        names them, so a person the walls draw as a locked tile keeps her name here too."""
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
            # Past the end: the totals ride on the rows, so one row of the first page says them.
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
        """Everyone this term names: by their name, by an alias, or by a linked username. The one
        resolver, for search and the People screen alike. Scoped, since an answer says somebody by
        that name is here: a vaulted person is named to nobody."""
        if limit < 1:
            raise ValueError("a suggestion list needs at least one row")
        limit = min(limit, MAX_PAGE_SIZE)

        cleaned = term.strip()
        if not cleaned:
            # No query for an empty box, which would match everybody.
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
