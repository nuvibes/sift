# SPDX-License-Identifier: AGPL-3.0-or-later
"""A shuffled wall of files for anybody but an admin, ordered in memory over the ids of the files
they are shown (`asset_orders.id_keys`): neither the order nor its cost follows any other file."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING, NamedTuple

import numpy as np

from sift.kernel.access.constraints import AssetFilter, Node, Where
from sift.kernel.access.repository.asset_orders import id_keys
from sift.kernel.access.repository.asset_positions import (
    LISTED_ROWS,
    THEIR_IDS,
    their_ids_query,
)
from sift.kernel.access.repository.read_file_counts import (
    FileCounts,
    WordMatches,
    _Asked,
    _asks_rows,
    _constrains,
    _narrowed,
    _shown,
)
from sift.kernel.access.repository.views import AssetPage, _asset_view
from sift.kernel.access.viewer import Viewer

if TYPE_CHECKING:
    import numpy.typing as npt

    from sift.kernel.access.repository.read_files import _Page
    from sift.kernel.db import Row

#: The shuffle, by the name a sort is asked by.
SHUFFLED = "random"

#: What follows a Photo Set's own sequence where the shuffle is asked of a guest: the id alone.
_AFTER_SEQUENCE = "id_asc"


def their_sort(viewer: Viewer, sort: str, photo_set_id: str | None) -> str:
    """The order a wall is read in: a Photo Set's files stand in its own sequence, which leaves a
    shuffle nothing to say, and for a guest not by the library's row numbers."""
    if viewer.is_admin or sort != SHUFFLED or photo_set_id is None:
        return sort
    return _AFTER_SEQUENCE


class _Files(NamedTuple):
    """Files with their keys, in no order."""

    ids: npt.NDArray[np.bytes_]
    keys: npt.NDArray[np.uint64]

    def between(self, start: int, stop: int) -> list[str]:
        """The files at places `start` up to `stop` of the shuffle, in its order."""
        stop = min(stop, self.ids.size)
        if start >= stop:
            return []
        among = np.argpartition(self.keys, (start, stop - 1))[start:stop]
        order = np.lexsort((self.ids[among], self.keys[among]))
        return [one.decode() for one in self.ids[among][order]]

    def before(self, key: np.uint64) -> int:
        return int(np.count_nonzero(self.keys < key))

    def through(self, key: np.uint64) -> int:
        """The files up to a key and with it: the row a page follows may have left the wall."""
        return int(np.count_nonzero(self.keys <= key))


class TheirShuffles(FileCounts):
    """The shuffled walls of anybody but an admin."""

    async def _their_files(
        self,
        viewer: Viewer,
        asked: _Asked,
        asset_filter: AssetFilter,
        words: WordMatches | None,
        also: Node | None = None,
    ) -> tuple[npt.NDArray[np.bytes_], int | None]:
        """The ids of every file a wall shows, and their bytes, or None for the kept ones where
        nothing narrows it."""
        reveal = self._reveal_existence(viewer)
        narrowed = (
            also is not None
            or _constrains(asset_filter.where)
            or asset_filter.leaving
            or asked.tag_id is not None
            or asked.collection_id is not None
            or asked.hidden_only
        )
        if narrowed:
            where, _, bound = _narrowed(viewer, asset_filter, words, also)
            theirs = _asks_rows(asset_filter.where)
            # nosemgrep: sift-no-string-built-sql (the filter's own text and module constants)
            row = await self._db.fetch_one(
                their_ids_query(where, theirs=theirs),
                self._asked_params(
                    viewer,
                    asked,
                    reveal=reveal,
                    limit=1,
                    offset=0,
                    pinned_first=False,
                    bound=bound,
                ),
            )
        else:
            row = await self._db.fetch_one(THEIR_IDS, {"viewer": viewer.id, "reveal": reveal})
        ids = _ids_in(None if row is None else row["ids"])
        return ids, int(row["total_bytes"]) if narrowed and row is not None else None

    async def _their_shuffle(
        self,
        viewer: Viewer,
        asked: _Asked,
        asset_filter: AssetFilter,
        words: WordMatches | None,
    ) -> tuple[list[_Files], int | None]:
        """A wall's files as they stand: its pins first where it floats them, then the rest; and
        their bytes (`_their_files`)."""
        ids, size = await self._their_files(viewer, asked, asset_filter, words)
        keys = id_keys(ids, asked.seed)
        if not asked.pinned_first:
            return [_Files(ids, keys)], size
        pins, _ = await self._their_files(viewer, asked, asset_filter, words, Where("pinned"))
        first = np.isin(ids, pins)
        return [_Files(ids[first], keys[first]), _Files(ids[~first], keys[~first])], size

    async def _their_shuffled_page(self, page: _Page) -> AssetPage:
        """A page of the shuffle, its total the files the shuffle was made of."""
        viewer, asked = page.viewer, page.asked
        files, size = await self._their_shuffle(viewer, asked, page.asset_filter, page.words)
        start = page.offset
        if page.after is not None:
            # Only a wall that floats no pin is continued from a row.
            start += files[0].through(id_keys(_one(page.after), asked.seed)[0])
        listed: list[str] = []
        begun = 0
        for part in files:
            listed += part.between(max(0, start - begun), max(0, start + page.limit - begun))
            begun += part.ids.size
        rows = await self._their_rows(page, listed)
        if size is None:
            size = _shown(
                page.stats, reveal=page.reveal, named=self._reveal_named(viewer), hidden_only=False
            )[1]
        items = [_asset_view(row, viewer) for row in rows]
        return AssetPage(items=items, total=begun, total_bytes=size)

    async def _their_rows(self, page: _Page, listed: Sequence[str]) -> list[Row]:
        """The rows of these files in this order, each under every rule again."""
        if not listed:
            return []
        params = self._asked_params(
            page.viewer,
            page.asked,
            reveal=page.reveal,
            limit=page.limit,
            offset=0,
            pinned_first=False,
            bound=self._unfiltered(),
        )
        rows = await self._db.fetch_all(LISTED_ROWS, params | {"listed_ids": json.dumps(listed)})
        place = {asset_id: at for at, asset_id in enumerate(listed)}
        return sorted(rows, key=lambda row: place[str(row["id"])])

    async def _their_shuffled_place(
        self,
        viewer: Viewer,
        asset_id: str,
        asked: _Asked,
        asset_filter: AssetFilter,
        words: WordMatches | None,
    ) -> int | None:
        """A file's place in the shuffle, or None where the wall does not show it."""
        mine = _one(asset_id)
        files, _ = await self._their_shuffle(viewer, asked, asset_filter, words)
        begun = 0
        for part in files:
            if np.any(part.ids == mine[0]):
                return begun + part.before(id_keys(mine, asked.seed)[0])
            begun += part.ids.size
        return None


def _ids_in(text: str | None) -> npt.NDArray[np.bytes_]:
    """The ids one text parts by commas, none for no text: ids of one length, as Sift gives them,
    are cut where they stand, which reads a large wall's without an object for each."""
    if not text:
        return np.zeros(0, dtype=np.bytes_)
    width = (text + ",").index(",")
    if (len(text) + 1) % (width + 1) == 0 and text.isascii():
        cut = np.frombuffer((text + ",").encode(), dtype=np.uint8).reshape(-1, width + 1)
        if np.all(cut[:, width] == ord(",")) and text.count(",") == len(cut) - 1:
            return np.ascontiguousarray(cut[:, :width]).view(f"S{width}").reshape(-1)
    return np.array([one.encode() for one in text.split(",")], dtype=np.bytes_)


def _one(asset_id: str) -> npt.NDArray[np.bytes_]:
    return np.array([asset_id.encode()], dtype=np.bytes_)
