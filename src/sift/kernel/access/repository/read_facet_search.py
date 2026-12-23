# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which kept counts a facet column is read from (stored, per kind, under one thing), and a column
of names searched by the text typed into its box, read from the same counts its own column is."""

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.access.constraints import NO_FILTER, AssetFilter, Where
from sift.kernel.access.kept_counts import CountsOf, kept_counts
from sift.kernel.access.repository.asset_facets import (
    BY_THING_COLUMNS,
    BY_THING_MATCHED,
    FILLED_LATER,
    KEPT_FILLED_LATER,
    NATIONALITIES_AMONG,
    PRESENCE_WORDS,
    SEARCHED_NAMES,
    STORED_COLUMNS,
    STORED_MATCHED,
    concealed_value,
    name_holds,
    searched_files,
)
from sift.kernel.access.repository.assets import DEFAULT_SORT, FACET_LABELS, facet_query
from sift.kernel.access.repository.facets_by_kind import (
    BY_KIND_COLUMNS,
    BY_KIND_FILLED_LATER,
    BY_KIND_MATCHED,
)
from sift.kernel.access.repository.read_file_counts import (
    FileCounts,
    WordMatches,
    _Asked,
    _constrains,
    _Count,
    _cut_to,
    _narrowed,
    _terms,
)
from sift.kernel.access.repository.their_facets import facet_of, stored_for
from sift.kernel.access.repository.views import FacetCount
from sift.kernel.access.viewer import Viewer
from sift.kernel.access.visibility_by_media import THING_WHOLE_NOW, WHOLE_NOW
from sift.kernel.access.visibility_by_thing import THING_TERMS
from sift.kernel.paging import MAX_PAGE_SIZE

# Whether this user hides any folder, which a shut vault's placeholders leave its name out for.
HIDES_A_FOLDER = "SELECT 1 FROM folder_user_state WHERE user_id = ? AND hidden = 1 LIMIT 1"

# The files the viewer's kept counts hold under the things the names holding `:match` lead to: a
# searched column's walk from those names costs about this many (`_from_names`).
_NAMES_FILES = """
SELECT COALESCE(SUM(c.permitted), 0) AS files
  FROM <<NAMES>>
  CROSS JOIN <<KEPT>> c
    ON c.user_id = :viewer AND c.kind = '<<KIND>>' AND c.object_id = <<THING>>
 WHERE instr(LOWER(fxn.name), LOWER(:match)) > 0
"""
# A walked column kept to the codes asked.
_AMONG = "\n   AND {value} IN (SELECT value FROM json_each(:among))"


def _names_files(facet: str, kind: str, link: str, thing: str) -> str:
    """That sum for one searched column: its own names (`SEARCHED_NAMES`) up to `link`, the join
    to a file's row, each by the kept count of the `thing` it reaches."""
    names, _, _ = SEARCHED_NAMES[facet][1].partition(f" CROSS JOIN {link} ")
    return (
        _NAMES_FILES.replace("<<NAMES>>", names)
        .replace(
            "<<KEPT>>",
            kept_counts(CountsOf.THING, "permitted", reader=":viewer", kind="'<<KIND>>'"),
        )
        .replace("<<KIND>>", kind)
        .replace("<<THING>>", thing)
    )


NAMES_FILES = {
    facet: _names_files(facet, kind, link, thing)
    for facet, kind, link, thing in (
        ("tags", "tag", "asset_tags fxm", "fxn.id"),
        ("photo_sets", "photo_set", "photo_set_items fxm", "fxn.id"),
        ("collections", "collection", "collection_items fxm", "fxn.id"),
        ("songs", "song", "song_files fxm", "fxn.id"),
        ("artists", "song", "song_files fxm", "fxj.song_id"),
        ("people", "person", "asset_people fxm", "fxn.id"),
        ("usernames", "username", "asset_usernames fxm", "fxn.id"),
        ("sites", "username", "asset_usernames fxm", "fxu.id"),
        ("network", "username", "asset_usernames fxm", "fxu.id"),
    )
}


class FacetSearch(FileCounts):
    """The kept counts a column may be read from, and the search of a column of names."""

    async def facet_names_matched(
        self,
        viewer: Viewer,
        facet: str,
        match: str,
        *,
        asset_filter: AssetFilter = NO_FILTER,
        hidden_only: bool = False,
        limit: int = 24,
        words: WordMatches | None = None,
    ) -> list[FacetCount]:
        """The values of one `SEARCHED_NAMES` column whose shown name holds `match`, ignoring
        case, each counted as the column counts it: off the counts kept for the question where
        the column's own read takes them (stored, per kind, under one thing), else from the files
        the filter keeps under a matching name. A name the column leaves out stays out."""
        reveal = self._reveal_existence(viewer)
        asked = _Asked(DEFAULT_SORT, None, None, None, hidden_only, False, None)
        locked = reveal == 1 and not self._reveal_named(viewer)
        stored, whole, asset_filter = await self._stored_terms(viewer, asset_filter, asked)
        # A list of every file under a name is the library's, so only an admin's read takes one.
        theirs = not viewer.is_admin
        where, _, bound = _narrowed(viewer, asset_filter, words, whole=not theirs)
        params = self._asked_params(
            viewer,
            asked,
            reveal=reveal,
            limit=max(1, min(limit, MAX_PAGE_SIZE)),
            offset=0,
            pinned_first=False,
            bound=bound,
        ) | {"match": match.strip()}
        label = FACET_LABELS.get(facet, "")
        if await self._stored_column(viewer, facet, asset_filter, None, locked):
            query = stored_for(STORED_MATCHED[facet], theirs=theirs)
        elif (
            whole
            and facet in BY_KIND_MATCHED
            and (kinds := await self._by_kind(viewer, facet, asset_filter, stored, locked))
        ):
            query = stored_for(BY_KIND_MATCHED[facet], theirs=theirs)
            params["kinds"] = json.dumps(sorted(kinds))
        elif whole and (
            thing := await self._by_thing(viewer, facet, asset_filter, stored, locked, words)
        ):
            query = stored_for(BY_THING_MATCHED[thing[0]][facet], theirs=theirs)
            params["thing"] = thing[1]
        else:
            joins, value = facet_of(facet, theirs=theirs)
            held = name_holds(SEARCHED_NAMES[facet][0])
            names_first = not theirs and await self._from_names(
                viewer, facet, match.strip(), asset_filter, stored
            )
            if names_first:
                held += searched_files(facet)
                # The names' files lead, so each is asked its kind rather than every one listed.
                where, _, bound = _narrowed(viewer, asset_filter, words)
                params |= bound
            query = facet_query(
                where,
                joins=joins,
                value=value,
                label=label,
                extra=concealed_value(facet) + held,
                theirs=theirs,
            )
        # nosemgrep: sift-no-string-built-sql (the filter's own text and module constants)
        rows = await self._db.fetch_all(query, params)
        return [
            FacetCount(
                value=str(row["facet_value"]),
                count=int(row["files"]),
                label=str(row["facet_label"]) if label else None,
            )
            for row in rows
            if str(row["facet_value"]).lower() not in PRESENCE_WORDS
        ]

    async def facet_values_among(
        self,
        viewer: Viewer,
        facet: str,
        among: Sequence[str],
        *,
        asset_filter: AssetFilter = NO_FILTER,
        hidden_only: bool = False,
        limit: int = 24,
        words: WordMatches | None = None,
    ) -> list[FacetCount]:
        """The values of a column of codes (`CODED_FACETS`) among `among`, each counted as the
        column counts it: asked of nothing else, off the viewer's kept counts, a seek per code;
        else from the files the filter keeps, kept to those codes."""
        reveal = self._reveal_existence(viewer)
        asked = _Asked(DEFAULT_SORT, None, None, None, hidden_only, False, None)
        locked = reveal == 1 and not self._reveal_named(viewer)
        _, _, asset_filter = await self._stored_terms(viewer, asset_filter, asked)
        theirs = not viewer.is_admin
        where, _, bound = _narrowed(viewer, asset_filter, words, whole=not theirs)
        params = self._asked_params(
            viewer,
            asked,
            reveal=reveal,
            limit=max(1, min(limit, MAX_PAGE_SIZE)),
            offset=0,
            pinned_first=False,
            bound=bound,
        ) | {"among": json.dumps([code.strip().upper() for code in among])}
        if words is None and await self._stored_column(viewer, facet, asset_filter, None, locked):
            query = NATIONALITIES_AMONG
        else:
            joins, value = facet_of(facet, theirs=theirs)
            query = facet_query(
                where,
                joins=joins,
                value=value,
                extra=concealed_value(facet) + _AMONG.format(value=value),
                theirs=theirs,
            )
        # nosemgrep: sift-no-string-built-sql (the filter's own text and module constants)
        rows = await self._db.fetch_all(query, params)
        return [FacetCount(value=str(row["facet_value"]), count=int(row["files"])) for row in rows]

    async def _from_names(
        self,
        viewer: Viewer,
        facet: str,
        match: str,
        asset_filter: AssetFilter,
        stored: Sequence[_Count | None],
    ) -> bool:
        """Whether a searched column's walk starts from the files under a matching name rather
        than from the files the filter keeps: under no narrowing, or where the names hold fewer
        files than a stored count says one of the filter's terms does. Each walk costs the files
        it starts from; the answer is the same either way."""
        if not _constrains(asset_filter.where):
            return True
        bounds = [0 if row is None else int(row["permitted"]) for row in stored]
        if not bounds:
            return False
        named = await self._db.fetch_one(NAMES_FILES[facet], {"viewer": viewer.id, "match": match})
        return named is not None and int(named["files"]) < min(bounds)

    async def _stored_column(
        self,
        viewer: Viewer,
        facet: str,
        asset_filter: AssetFilter,
        cut: frozenset[str] | None,
        locked: bool,
    ) -> bool:
        """Whether a column is the stored one: the question narrows nothing, or only by the
        partition it counts. Behind placeholders the folder column is, only while no folder is
        hidden."""
        stored = (
            (not _constrains(asset_filter.where) or cut is not None)
            and facet in STORED_COLUMNS
            and (facet not in FILLED_LATER or await self._whole(FILLED_LATER[facet]))
        )
        if stored and facet == "in" and locked:
            return await self._db.fetch_one(HIDES_A_FOLDER, (viewer.id,)) is None
        return stored

    async def _by_thing(
        self,
        viewer: Viewer,
        facet: str,
        asset_filter: AssetFilter,
        stored: Sequence[_Count | None],
        locked: bool,
        words: WordMatches | None,
    ) -> tuple[str, str] | None:
        """The one Site or person a question of that thing alone asks, where its column is kept
        under it and the counts hold every file; else None. Behind placeholders a hidden folder's
        name is left out, which no count of its files can tell, so that column is counted from the
        files."""
        terms = _terms(asset_filter.where)
        if words is not None or len(terms) != 1 or len(stored) != 1:
            return None
        term = terms[0]
        if not isinstance(term, Where) or len(term.values) != 1:
            return None
        thing = THING_TERMS.get(term.key)
        if thing is None or facet not in BY_THING_COLUMNS[thing]:
            return None
        hides = facet == "in" and locked
        if hides and await self._db.fetch_one(HIDES_A_FOLDER, (viewer.id,)) is not None:
            return None
        if not await self._whole(KEPT_FILLED_LATER.get(facet, THING_WHOLE_NOW)):
            return None
        return thing, str(term.values[0])

    async def _by_kind(
        self,
        viewer: Viewer,
        facet: str,
        asset_filter: AssetFilter,
        stored: Sequence[_Count | None],
        locked: bool,
    ) -> frozenset[str] | None:
        """The kinds a question of kinds alone asks, where its column is kept per kind and the
        counts hold every file; else None. Behind placeholders a hidden folder's name is left out,
        which no count of its files can tell, so that column is counted from the files."""
        kinds = _cut_to(asset_filter, "media")
        if kinds is None or facet not in BY_KIND_COLUMNS or len(stored) != 1:
            return None
        hides = facet == "in" and locked
        if hides and await self._db.fetch_one(HIDES_A_FOLDER, (viewer.id,)) is not None:
            return None
        whole = await self._whole(
            KEPT_FILLED_LATER.get(facet)
            or BY_KIND_FILLED_LATER.get(facet)
            or FILLED_LATER.get(facet, WHOLE_NOW)
        )
        return kinds if whole else None
