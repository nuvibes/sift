# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files a list of ids comes to for one viewer: which they may see or act on, their rows,
their sizes, their names on disk and what they carry."""

from __future__ import annotations

import json
from collections.abc import Collection, Sequence
from pathlib import PurePosixPath
from typing import Final

from sift.kernel.access.constraints import AssetFilter, Where
from sift.kernel.access.repository.asset_positions import their_ids_query
from sift.kernel.access.repository.assets import (
    _PRESENT_LOCATIONS_OF_ASSETS,
    DEFAULT_SORT,
    newest_filed_query,
)
from sift.kernel.access.repository.read_file_counts import WordMatches, _Asked, _asks_rows
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.repository.views import Actionable, AssetView, Memberships, _is_object_id
from sift.kernel.access.viewer import Viewer
from sift.kernel.access.visibility_verdict import FILE_SEEN_BY_VIEWER, seen_by
from sift.kernel.db import in_clause
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.sql_splice import splice

# Which of a list of files this user may act on: a row per permitted file, with the vault's answer.
# Absent means refused, or not there: the same answer on purpose.
_STANDING_OF = (
    "SELECT asset_id, concealed FROM viewer_assets WHERE user_id = ? AND asset_id IN (?*)"
)

#: Which of a list of files the viewer may see: the wall's own rule with no filter but those ids
#: (`visible_assets`), the file there and its verdict row showing it. A seek per id.
_VISIBLE_OF = splice(
    "SELECT link.asset_id FROM (SELECT a.id AS asset_id FROM json_each(:ids) j"
    " CROSS JOIN assets a ON a.id = j.value) link WHERE {{SEEN}}",
    SEEN=FILE_SEEN_BY_VIEWER,
)
#: The bytes of those of a list of files this viewer may see, and how many of them have a size.
_SIZES_OF = splice(
    "SELECT COALESCE(SUM(link.size_bytes), 0) AS size_bytes, COUNT(link.size_bytes) AS counted"
    " FROM (SELECT a.id AS asset_id, a.size_bytes FROM json_each(:ids) j"
    " CROSS JOIN assets a ON a.id = j.value) link WHERE {{SEEN}}",
    SEEN=FILE_SEEN_BY_VIEWER,
)

#: How many of a list of files carry each person, Site, collection, photo set, song and tag. NOT
#: scoped: every caller resolves the files through `actionable_of` first, and every write these
#: counts are drawn for is an admin's, so a scope here could never fire. Not for a non-admin.
_TAG_MEMBERSHIPS = (
    "SELECT tag_id AS id, COUNT(*) AS carried FROM asset_tags"
    " WHERE asset_id IN (?*) GROUP BY tag_id"
)
_PERSON_MEMBERSHIPS = (
    "SELECT person_id AS id, COUNT(*) AS carried FROM asset_people"
    " WHERE asset_id IN (?*) GROUP BY person_id"
)
_COLLECTION_MEMBERSHIPS = (
    "SELECT collection_id AS id, COUNT(*) AS carried FROM collection_items"
    " WHERE asset_id IN (?*) GROUP BY collection_id"
)
_PHOTO_SET_MEMBERSHIPS = (
    "SELECT photo_set_id AS id, COUNT(*) AS carried FROM photo_set_items"
    " WHERE asset_id IN (?*) GROUP BY photo_set_id"
)
#: A file carries at most one song, so this is a count of the files on each song.
_SONG_MEMBERSHIPS = (
    "SELECT song_id AS id, COUNT(*) AS carried FROM song_files"
    " WHERE asset_id IN (?*) GROUP BY song_id"
)
#: A file is filed under a username, and a Site holds several, so `COUNT(DISTINCT ...)`.
_SITE_MEMBERSHIPS = (
    "SELECT ac.site_id AS id, COUNT(DISTINCT aa.asset_id) AS carried"
    " FROM asset_usernames aa JOIN usernames ac ON ac.id = aa.username_id"
    " WHERE aa.asset_id IN (?*) GROUP BY ac.site_id"
)

_MEMBERSHIPS: Final = {
    "people": _PERSON_MEMBERSHIPS,
    "sites": _SITE_MEMBERSHIPS,
    "collections": _COLLECTION_MEMBERSHIPS,
    "photo_sets": _PHOTO_SET_MEMBERSHIPS,
    "tags": _TAG_MEMBERSHIPS,
    "songs": _SONG_MEMBERSHIPS,
}


class ListedFileReads(FileReads):
    """The scoped reads of the files a list of ids names."""

    async def visible_of(self, viewer: Viewer, asset_ids: Sequence[str]) -> set[str]:
        """Which of these files this viewer may see: the ids `assets_of` keys, by a membership test
        bounded by the caller's list, never a page, which the page cap would cut short."""
        wanted = sorted(set(asset_ids))
        if not wanted:
            return set()
        rows = await self._db.fetch_all(_VISIBLE_OF, {"ids": json.dumps(wanted)} | seen_by(viewer))
        return {str(row["asset_id"]) for row in rows}

    async def visible_ids(
        self,
        viewer: Viewer,
        asset_filter: AssetFilter,
        *,
        hidden_only: bool = False,
        words: WordMatches | None = None,
    ) -> list[str]:
        """The ids of every file `visible_assets` would count for this viewer, newest first: one
        statement over the rows its total counts, so one moment of the library."""
        asked = _Asked(DEFAULT_SORT, None, None, None, hidden_only, False, None)
        page = await self._page_of(
            viewer, asked, asset_filter, words, limit=1, offset=0, after=None
        )
        if page is None:
            return []
        params = self._asked_params(
            viewer,
            asked,
            reveal=page.reveal,
            limit=1,
            offset=0,
            pinned_first=False,
            bound=page.count_bound,
        )
        theirs = not viewer.is_admin and _asks_rows(page.asset_filter.where)
        # nosemgrep: sift-no-string-built-sql (the filter's own text and module constants)
        row = await self._db.fetch_one(their_ids_query(page.count_where, theirs=theirs), params)
        listed = "" if row is None else str(row["ids"] or "")
        return sorted(listed.split(","), reverse=True) if listed else []

    async def sizes_of(self, viewer: Viewer, asset_ids: Sequence[str]) -> tuple[int, int]:
        """The bytes of these files this viewer may see and how many of them had a size, in one
        statement; a file the vault holds back counts only while the vault is open."""
        wanted = sorted(set(asset_ids))
        if not wanted:
            return 0, 0
        shown = {"viewer": viewer.id, "reveal": 1 if viewer.show_hidden else 0}
        # An aggregate with no grouping: always exactly one row.
        (row,) = await self._db.fetch_all(_SIZES_OF, {"ids": json.dumps(wanted)} | shown)
        return int(row["size_bytes"]), int(row["counted"])

    async def assets_of(self, viewer: Viewer, asset_ids: Sequence[str]) -> dict[str, AssetView]:
        """The rows for these ids that this viewer may see, keyed by id, a page at a time. Absent
        means not allowed or not there, and a caller must not tell those apart."""
        wanted = sorted(set(asset_ids))
        found: dict[str, AssetView] = {}
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            chunk = wanted[start : start + MAX_PAGE_SIZE]
            page = await self.visible_assets(
                viewer,
                limit=len(chunk),
                asset_filter=AssetFilter(where=Where("assets", tuple(chunk))),
            )
            found.update((item.asset.id, item) for item in page.items)
        return found

    async def newest_under_usernames(
        self, viewer: Viewer, username_ids: Sequence[str]
    ) -> dict[str, str]:
        """The newest file this viewer may see under each of these usernames, through the wall's own
        statement, keyed by username. Absent means nothing to see or no such username, alike."""
        wanted = [one for one in dict.fromkeys(username_ids) if _is_object_id(one)]
        if not wanted:
            return {}
        # The seek is by username, so the filter names nothing more.
        where, bound = AssetFilter().predicate()
        rows = await self._db.fetch_all(
            newest_filed_query(where),
            self._params(
                viewer,
                asset_id=None,
                reveal=self._reveal_existence(viewer),
                limit=len(wanted),
                offset=0,
                bound=bound,
            )
            | {"newest_of": json.dumps(wanted)},
        )
        return {str(row["username_id"]): str(row["asset_id"]) for row in rows}

    async def standing_of(self, viewer: Viewer, asset_ids: Sequence[str]) -> dict[str, bool]:
        """Which of these files this viewer may be shown, each with whether their vault conceals
        it; absent means not allowed or not there, alike, and a concealed file is present only where
        the grid would show it. `actionable_of`'s probe without the reasons or the denial log, for a
        screen deciding what to draw; `assets_of` when a name or a size is wanted."""
        revealed = self._reveal_existence(viewer) == 1
        standing = await self._standing(viewer, asset_ids)
        return {one: hidden for one, hidden in standing.items() if revealed or not hidden}

    async def _standing(self, viewer: Viewer, asset_ids: Sequence[str]) -> dict[str, bool]:
        """Each of these files this viewer is permitted, with whether their vault conceals it."""
        wanted = [asset_id for asset_id in dict.fromkeys(asset_ids) if _is_object_id(asset_id)]
        standing: dict[str, bool] = {}
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            chunk = wanted[start : start + MAX_PAGE_SIZE]
            sql, values = in_clause(_STANDING_OF, chunk)
            rows = await self._db.fetch_all(sql, [viewer.id, *values])
            standing.update((str(row["asset_id"]), bool(row["concealed"])) for row in rows)
        return standing

    async def actionable_of(self, viewer: Viewer, asset_ids: Sequence[str]) -> Actionable:
        """Which of these a viewer may WRITE to, and why not for the rest: the batch form of
        `open_asset`, so a write over a selection has the whole answer before it writes. A viewer
        may act on exactly what they may open; an id only THEIR open vault shows is concealed by
        their own lock, anything else absent is refused. A refusal is logged, a concealment is not.
        """
        standing = await self._standing(viewer, asset_ids)
        allowed: list[str] = []
        concealed: list[str] = []
        refused: list[str] = []
        # The caller's order, de-duplicated: two mentions of one id are one item.
        for asset_id in dict.fromkeys(asset_ids):
            hidden = standing.get(asset_id)
            if hidden is None:
                self._log_denied(viewer, asset_id)
                refused.append(asset_id)
            elif hidden and not viewer.show_hidden:
                concealed.append(asset_id)
            else:
                allowed.append(asset_id)
        return Actionable(
            allowed=tuple(allowed),
            concealed=tuple(concealed),
            refused=tuple(refused),
            hidden=tuple(one for one in allowed if standing[one]),
        )

    async def memberships_of(
        self, asset_ids: Sequence[str], *, kinds: Collection[str] = tuple(_MEMBERSHIPS)
    ) -> Memberships:
        """How many of these files carry each person, Site, collection, photo set, song and tag:
        what a picker needs to draw a tick or a half tick.

        **Hand it only ids `actionable_of` allowed.** It takes no viewer, so nobody can read a scope
        into it (the statements say why there is none). Paged: a selection runs to thousands. A
        kind left out of `kinds` is not read, and comes back empty."""
        wanted = [asset_id for asset_id in dict.fromkeys(asset_ids) if _is_object_id(asset_id)]
        tallies: dict[str, dict[str, int]] = {kind: {} for kind in _MEMBERSHIPS}
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            chunk = wanted[start : start + MAX_PAGE_SIZE]
            for kind in kinds:
                tally = tallies[kind]
                sql, values = in_clause(_MEMBERSHIPS[kind], chunk)
                for row in await self._db.fetch_all(sql, values):
                    # Added rather than assigned: a selection wider than one page is several
                    # statements, and each answers about its own page only.
                    tally[str(row["id"])] = tally.get(str(row["id"]), 0) + int(row["carried"])
        return Memberships(**tallies)

    async def names_on_disk(self, viewer: Viewer, asset_ids: Sequence[str]) -> dict[str, str]:
        """What each of these files is called now (a renamed file keeps its `original_filename`),
        keyed by asset id: the first present copy's relative path, as `locate` serves, not the
        resolved one, which can be a content address. Absent means not allowed, not there or no
        copy present, alike."""
        allowed = await self.assets_of(viewer, asset_ids)
        if not allowed:
            return {}
        names: dict[str, str] = {}
        wanted = sorted(allowed)
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            chunk = wanted[start : start + MAX_PAGE_SIZE]
            rows = await self._db.fetch_all(_PRESENT_LOCATIONS_OF_ASSETS, (json.dumps(chunk),))
            for row in rows:
                names.setdefault(str(row["asset_id"]), PurePosixPath(str(row["rel_path"])).name)
        return names
