# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many of the files a query reaches sit under each folder name, as `in:` reads a name: a name
of one folder off its kept count, any other walked."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace

from sift.kernel.access.constraints import NO_FILTER, AssetFilter, FolderDepth
from sift.kernel.access.repository.asset_facets import (
    FOLDER_TREE_JOINS,
    FOLDER_TREE_START,
    FOLDER_TREE_VALUE,
)
from sift.kernel.access.repository.assets import DEFAULT_SORT, facet_query
from sift.kernel.access.repository.folders import FOLDER_FILES_KEPT, FOLDERS_ABOVE
from sift.kernel.access.repository.read_file_counts import (
    FileCounts,
    WordMatches,
    _Asked,
    _constrains,
    _narrowed,
)
from sift.kernel.access.repository.views import FacetCount
from sift.kernel.access.viewer import Viewer
from sift.kernel.paging import MAX_PAGE_SIZE


class FolderNameCounts(FileCounts):
    """The counts of a wall's files by folder name."""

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
        # A list of every file of a kind is the library's, so only an admin's read takes one.
        where, _, bound = _narrowed(viewer, scoped, words, whole=viewer.is_admin)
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
        # An admin's walk starts from the folders; anybody else's from their own files.
        statement = (
            facet_query(where, joins="", value=FOLDER_TREE_VALUE, start=FOLDER_TREE_START)
            if viewer.is_admin
            else facet_query(where, joins=FOLDER_TREE_JOINS, value=FOLDER_TREE_VALUE, theirs=True)
        )
        rows = await self._db.fetch_all(
            # nosemgrep: sift-no-string-built-sql (the filter's own text and module constants)
            statement,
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
