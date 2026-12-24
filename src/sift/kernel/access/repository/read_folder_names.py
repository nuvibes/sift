# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many of the files a query reaches sit under each folder name, as `in:` reads a name: off the
counts kept by name where they say it, any other walked."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from sift.kernel.access.constraints import NO_FILTER, AssetFilter, FolderDepth
from sift.kernel.access.repository.asset_facets import (
    FOLDER_TREE_JOINS,
    FOLDER_TREE_START,
    FOLDER_TREE_VALUE,
    folders_named,
)
from sift.kernel.access.repository.assets import DEFAULT_SORT, facet_query
from sift.kernel.access.repository.folders import (
    FOLDER_FILES_KEPT,
    FOLDERS_ABOVE,
    FOLDERS_HOLDING,
    FOLDERS_PER_NAME,
    NAMES_KEPT,
)
from sift.kernel.access.repository.read_file_counts import (
    FileCounts,
    WordMatches,
    _Asked,
    _constrains,
    _narrowed,
)
from sift.kernel.access.repository.views import FacetCount, Folder
from sift.kernel.access.viewer import Viewer
from sift.kernel.access.visibility_by_media import COLUMN_WHOLE_NOW
from sift.kernel.paging import MAX_PAGE_SIZE

#: The bind naming the rows of `PLACES_ARM` among a panel's.
PLACES_KEY = "column_places"

#: The kept files grouped by the folders holding their copies, one id per copy: files kept in the
#: same folders sit under the same names, so the names are read once a group, not once a file.
PLACES_ARM = (
    "\nSELECT :" + PLACES_KEY + " AS facet_key,"  # noqa: S608 (module constants only)
    " (SELECT group_concat(fxl.folder_id) FROM asset_locations fxl WHERE fxl.asset_id = a.id)"
    " AS facet_value, COUNT(*) AS files, NULL AS facet_label"
    "\n  FROM kept a\n GROUP BY facet_value"
)


class FolderNameCounts(FileCounts):
    """The counts of a wall's files by folder name."""

    async def _folder_rows(
        self,
        viewer: Viewer,
        asset_filter: AssetFilter,
        hidden_only: bool,
        size: int | None,
        kept: tuple[str, Mapping[str, object]] | None = None,
        *,
        read: Sequence[Any] | None = None,
        words: WordMatches | None = None,
        folders: Sequence[Folder] = (),
        apart: tuple[str, Mapping[str, object]] | None = None,
    ) -> list[Any]:
        """The folder column with each name the viewer is shown counted as choosing it filters,
        every name where `size` is None. A name is read off rows counted by exact name where they
        say it (`_names_kept`), any other walked: `kept` reads the counts kept by name for this
        question (whole, per kind, under one thing, of what was viewed) once they hold every
        file; `read` holds such rows already read; every value of each. A name no folder of the
        viewer's bears keeps its row, which only an admin is shown. Ties by name, as the walk of
        a filter's files breaks them. `folders`, those the viewer may see, where already read;
        `apart` reads the question's own counts by folder, for a name of one top folder."""
        folders = folders or await self._folders(viewer)
        named = folders_named(folders, "", viewer)
        named.pop("", None)
        rows = (
            list(await self._db.fetch_all(*kept))
            if kept is not None and await self._whole(COLUMN_WHOLE_NOW)
            else read
        )
        said = (
            None if rows is None else {str(row["facet_value"]): int(row["files"]) for row in rows}
        )
        counted = await self.folder_names_counted(
            viewer,
            named,
            asset_filter=asset_filter,
            hidden_only=hidden_only,
            limit=max(1, len(named)),
            words=words,
            said=said,
            apart=apart,
        )
        found: list[Any] = [{"facet_value": one.value, "files": one.count} for one in counted]
        borne = {name.casefold() for name in named}
        found += [row for row in rows or () if str(row["facet_value"]).casefold() not in borne]
        found.sort(key=lambda row: (-int(row["files"]), str(row["facet_value"])))
        return found if size is None else found[:size]

    async def _named_by_place(
        self, rows: Sequence[Any], bears: Mapping[str, str], *, direct: bool = False
    ) -> list[dict[str, Any]]:
        """Each folder name with its files among groups of `PLACES_ARM`: a group counts once
        under each name that `bears`, by folder id, gives a folder of its own or one above, as
        `in:` reads a name; with `direct` its own folders alone. Most files first, ties by name."""
        # A file with no copy in a folder sits under none.
        groups = [
            (set(str(row["facet_value"]).split(",")), int(row["files"]))
            for row in rows
            if row["facet_value"] is not None
        ]
        above = {folder: {folder} for held, _ in groups for folder in held}
        if not direct:
            asked = {"folder_ids": json.dumps(sorted(above))}
            for row in await self._db.fetch_all(FOLDERS_ABOVE, asked):
                above[str(row["folder_id"])].add(str(row["ancestor_id"]))
        counts: Counter[str] = Counter()
        for held, files in groups:
            for name in {bears[one] for folder in held for one in above[folder] if one in bears}:
                counts[name] += files
        ordered = sorted(counts.items(), key=lambda one: (-one[1], one[0]))
        return [{"facet_value": name, "files": files} for name, files in ordered]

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
        said: Mapping[str, int] | None = None,
        apart: tuple[str, Mapping[str, object]] | None = None,
    ) -> list[FacetCount]:
        """How many of the files this query reaches sit under each folder name: in a folder of
        that name or anywhere below one, as `in:` reads a name. `names` maps each name to the ids
        of its folders, which the caller has already checked this viewer may see.

        A name counts by name say reads them: asked of nothing else, its kept count; else `said`,
        the question's own counts by name. Asked of nothing else, a name of one top
        folder reads that folder's kept count, which is what choosing it counts; any other name
        walks the files (`walk`), as does every other question."""
        if not names:
            return []
        limit = max(1, limit)
        named = list(names)
        if (
            not walk
            and not asset_filter.folder_scope
            and asset_filter.folder_depth is FolderDepth.SUBTREE
            and (
                said is not None
                or (not _constrains(asset_filter.where) and not hidden_only and words is None)
            )
        ):
            return await self._folder_names_kept(
                viewer, names, limit, said, asset_filter, hidden_only, words, apart
            )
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
            limit=limit,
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
        self,
        viewer: Viewer,
        names: Mapping[str, Sequence[str]],
        limit: int,
        said: Mapping[str, int] | None,
        asset_filter: AssetFilter,
        hidden_only: bool,
        words: WordMatches | None,
        apart: tuple[str, Mapping[str, object]] | None = None,
    ) -> list[FacetCount]:
        """`folder_names_counted` off counts by name: a name they say off them, any other of one
        top folder off that folder's kept count, asked of nothing else or read by `apart`; the
        rest walked, in the order the walk sorts its rows."""
        order = {name: index for index, name in enumerate(names)}
        plain = not _constrains(asset_filter.where) and not hidden_only and words is None
        by_folder = plain or apart is not None
        by_name = await self._names_kept(viewer, names, said)
        names = {name: folders for name, folders in names.items() if name not in by_name}
        named = list(names)
        above: dict[str, set[str]] = {}
        every = (
            list(dict.fromkeys(folder for one in named for folder in names[one]))
            if by_folder
            else []
        )
        for row in await self._db.fetch_all(FOLDERS_ABOVE, {"folder_ids": json.dumps(every)}):
            above.setdefault(str(row["folder_id"]), set()).add(str(row["ancestor_id"]))
        tops = {
            index: [one for one in names[name] if not above.get(one, set()) & set(names[name])]
            for index, name in enumerate(named)
        }
        alone = {
            index: folders[0] for index, folders in tops.items() if len(folders) == 1 and by_folder
        }
        files: dict[str, int] = {}
        wanted = list(alone.values())
        read, binds = apart or (FOLDER_FILES_KEPT, {})
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            asked = {
                "viewer": viewer.id,
                "reveal": self._reveal_existence(viewer),
                "folder_ids": json.dumps(wanted[start : start + MAX_PAGE_SIZE]),
            }
            # nosemgrep: sift-no-string-built-sql (module constants)
            rows = await self._db.fetch_all(read, {**asked, **binds})
            files.update((str(row["folder_id"]), int(row["files"])) for row in rows)
        by_top = {index: files.get(folder, 0) for index, folder in alone.items()}
        rest = {named[index]: names[named[index]] for index in tops if index not in by_top}
        walked = await self.folder_names_counted(
            viewer,
            rest,
            asset_filter=asset_filter,
            hidden_only=hidden_only,
            limit=limit,
            words=words,
            walk=True,
        )
        counted = [(count, named[index]) for index, count in by_top.items() if count > 0]
        counted += [(one.count, one.value) for one in walked]
        counted += [(count, name) for name, count in by_name.items() if count > 0]
        counted.sort(key=lambda one: (-one[0], order[one[1]]))
        return [FacetCount(value=name, count=count) for count, name in counted[:limit]]

    async def _names_said_whole(
        self, viewer: Viewer, names: Mapping[str, Sequence[str]]
    ) -> list[str]:
        """The names a count kept by exact name says whole: spelled one way, and borne by none but
        the folders given. For anybody but an admin only a folder holding a file they are shown is
        asked about, as no other adds to their count: whether another folder bears a name is
        nothing they are told, by an answer or by its time."""
        if not viewer.is_admin:
            rows = await self._db.fetch_all(FOLDERS_HOLDING, {"viewer": viewer.id})
            holding = {str(row["folder_id"]): str(row["name"]) for row in rows}
            bearing: dict[str, set[str]] = {}
            for held, spelled in holding.items():
                bearing.setdefault(spelled.casefold(), set()).add(held)
            whole = []
            for name, folders in names.items():
                given = {held for held in folders if held in holding}
                alike = all(holding[held] == name for held in given)
                if alike and bearing.get(name.casefold(), set()) == given:
                    whole.append(name)
            return whole
        borne = {
            str(row["name"]): int(row["folders"])
            for row in await self._db.fetch_all(FOLDERS_PER_NAME)
        }
        spellings: dict[str, set[str]] = {}
        for spelled in borne:
            spellings.setdefault(spelled.casefold(), set()).add(spelled)
        return [
            name
            for name, folders in names.items()
            if spellings.get(name.casefold()) == {name} and borne[name] == len(set(folders))
        ]

    async def _names_kept(
        self, viewer: Viewer, names: Mapping[str, Sequence[str]], said: Mapping[str, int] | None
    ) -> dict[str, int]:
        """The count by name of each name it says, from `said`, else its own kept count once those
        hold every file; the other names are left out (`_names_said_whole`): their count by
        exact name is not what choosing them counts."""
        if said is None and not await self._whole(COLUMN_WHOLE_NOW):
            return {}
        whole = await self._names_said_whole(viewer, names)
        if said is not None:
            return {name: said.get(name, 0) for name in whole}
        read: dict[str, int] = {}
        for start in range(0, len(whole), MAX_PAGE_SIZE):
            asked: dict[str, object] = {
                "viewer": viewer.id,
                "reveal": self._reveal_existence(viewer),
                "names": json.dumps(whole[start : start + MAX_PAGE_SIZE]),
            }
            rows = await self._db.fetch_all(NAMES_KEPT, asked)
            read.update((str(row["name"]), int(row["files"])) for row in rows)
        return {name: read.get(name, 0) for name in whole}
