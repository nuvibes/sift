# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING, NamedTuple

import numpy as np

from sift.kernel.access.constraints import AssetFilter, Node, Where
from sift.kernel.access.repository.asset_orders import (
    id_keys,
    library_of_width,
    rows_at,
    shuffle_binds,
    shuffle_bits,
    shuffle_keys,
)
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
from sift.kernel.access.viewer_orders import LETTERS, SHUFFLED_INDEX, SPREAD, SPREAD_LETTERS
from sift.kernel.db import sole_row

if TYPE_CHECKING:
    import numpy.typing as npt

    from sift.kernel.access.repository.read_files import _Page
    from sift.kernel.db import Row

SHUFFLED = "random"

_AFTER_SEQUENCE = "id_asc"


_SPREAD_BITS = 5 * SPREAD_LETTERS

_GROUPS_A_FILE_BITS = 3

_LETTER_AT = np.full(256, len(LETTERS) - 1, dtype=np.int64)
_LETTER_AT[np.frombuffer(LETTERS.encode(), dtype=np.uint8)] = np.arange(len(LETTERS))
_LETTER_AT[0] = 0


def _spread(ids: npt.NDArray[np.bytes_]) -> npt.NDArray[np.int64]:
    letters = ids.view(np.uint8).reshape(ids.size, ids.itemsize)
    if ids.itemsize < SPREAD_LETTERS or not np.all(letters[:, -1]):
        apart = [one.rjust(max(ids.itemsize, SPREAD_LETTERS), b"\0") for one in ids.tolist()]
        letters = np.frombuffer(b"".join(apart), dtype=np.uint8).reshape(ids.size, -1)
    spread = np.zeros(ids.size, dtype=np.int64)
    for n in range(1, SPREAD_LETTERS + 1):
        spread = spread << 5 | _LETTER_AT[letters[:, -n]]
    return spread


_KEYED_TOGETHER = 16_384


def _group_bits(width: int) -> int:
    return min(_SPREAD_BITS, width + _GROUPS_A_FILE_BITS)


def their_keys(ids: npt.NDArray[np.bytes_], seed: int | None, width: int) -> npt.NDArray[np.uint64]:
    bits = _group_bits(width)
    binds = shuffle_binds(seed, library_of_width(bits))
    keys = np.empty(ids.size, dtype=np.uint64)
    for start in range(0, ids.size, _KEYED_TOGETHER):
        some = ids[start : start + _KEYED_TOGETHER]
        groups = shuffle_keys(_spread(some) >> (_SPREAD_BITS - bits), binds)
        within = id_keys(some, seed) >> np.uint64(bits)
        keys[start : start + some.size] = groups.astype(np.uint64) << np.uint64(64 - bits) | within
    return keys


_THEIRS_IN = (
    "SELECT k.asset_id AS id FROM json_each(:groups) r"  # noqa: S608
    f" CROSS JOIN viewer_order_keys k INDEXED BY {SHUFFLED_INDEX} ON k.user_id = :viewer"
    f" AND ({SPREAD.replace('asset_id', 'k.asset_id')})"
    " BETWEEN r.value AND r.value + :span"
    " CROSS JOIN viewer_assets v ON v.user_id = :viewer AND v.asset_id = k.asset_id"
    " AND (:reveal = 1 OR v.concealed = 0)"
)
_ANY_LEFT = "SELECT 1 FROM viewer_leftover WHERE user_id = ? LIMIT 1"

_MOST_GROUPS = 32_768


_GROUP_COST, _FILE_COST = 5, 55


def their_sort(viewer: Viewer, sort: str, photo_set_id: str | None) -> str:
    if viewer.is_admin or sort != SHUFFLED or photo_set_id is None:
        return sort
    return _AFTER_SEQUENCE


class _Files(NamedTuple):
    ids: npt.NDArray[np.bytes_]
    keys: npt.NDArray[np.uint64]

    def between(self, start: int, stop: int) -> list[str]:
        stop = min(stop, self.ids.size)
        if start >= stop:
            return []
        among = np.argpartition(self.keys, (start, stop - 1))[start:stop]
        order = np.lexsort((self.ids[among], self.keys[among]))
        return [one.decode() for one in self.ids[among][order]]

    def before(self, key: np.uint64) -> int:
        return int(np.count_nonzero(self.keys < key))

    def through(self, key: np.uint64) -> int:
        return int(np.count_nonzero(self.keys <= key))


class TheirShuffles(FileCounts):
    def _their_width(self, viewer: Viewer, stats: Row | None, asked: int | None) -> int:
        if asked is not None:
            return shuffle_bits(library_of_width(asked))
        shown, _ = _shown(stats, reveal=self._reveal_existence(viewer), named=0, hidden_only=False)
        return shuffle_bits(shown)

    async def _their_files(
        self,
        viewer: Viewer,
        asked: _Asked,
        asset_filter: AssetFilter,
        words: WordMatches | None,
        also: Node | None = None,
    ) -> tuple[npt.NDArray[np.bytes_], int | None]:
        reveal = self._reveal_existence(viewer)
        narrowed = also is not None or _narrows(asked, asset_filter)
        if narrowed:
            where, _, bound = _narrowed(viewer, asset_filter, words, also)
            theirs = _asks_rows(asset_filter.where)
            # nosemgrep: sift-no-string-built-sql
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
        their = sole_row(row)
        return _ids_in(their["ids"]), int(their["total_bytes"]) if narrowed else None

    async def _their_shuffle(
        self,
        viewer: Viewer,
        asked: _Asked,
        asset_filter: AssetFilter,
        words: WordMatches | None,
        width: int,
    ) -> tuple[list[_Files], int | None]:
        ids, size = await self._their_files(viewer, asked, asset_filter, words)
        keys = their_keys(ids, asked.seed, width)
        if not asked.pinned_first:
            return [_Files(ids, keys)], size
        pins, _ = await self._their_files(viewer, asked, asset_filter, words, Where("pinned"))
        first = np.isin(ids, pins)
        return [_Files(ids[first], keys[first]), _Files(ids[~first], keys[~first])], size

    async def _their_shuffled_page(self, page: _Page, asked_width: int | None) -> AssetPage:
        viewer = page.viewer
        width = self._their_width(viewer, page.stats, asked_width)
        size: int | None = None
        if await self._walks(page, width):
            listed = await self._walked(page, width)
            begun, _ = _shown(page.stats, reveal=page.reveal, named=0, hidden_only=False)
        else:
            listed, begun, size = await self._sorted(page, width)
        rows = await self._their_rows(page, listed)
        if size is None:
            size = _shown(
                page.stats, reveal=page.reveal, named=self._reveal_named(viewer), hidden_only=False
            )[1]
        items = [_asset_view(row, viewer) for row in rows]
        return AssetPage(items=items, total=begun, total_bytes=size, shuffle_width=width)

    async def _sorted(self, page: _Page, width: int) -> tuple[list[str], int, int | None]:
        asked = page.asked
        files, size = await self._their_shuffle(
            page.viewer, asked, page.asset_filter, page.words, width
        )
        start = page.offset
        if page.after is not None:
            start += files[0].through(their_keys(_one(page.after), asked.seed, width)[0])
        listed: list[str] = []
        begun = 0
        for part in files:
            listed += part.between(max(0, start - begun), max(0, start + page.limit - begun))
            begun += part.ids.size
        return listed, begun, size

    async def _walks(self, page: _Page, width: int) -> bool:
        if page.stats is None or page.words is not None or _narrows(page.asked, page.asset_filter):
            return False
        held = int(page.stats["permitted"])
        shown, _ = _shown(page.stats, reveal=page.reveal, named=0, hidden_only=False)
        walked = page.offset + page.limit
        if not walks_their_index(held, shown, walked, width):
            return False
        return await self._db.fetch_one(_ANY_LEFT, (page.viewer.id,)) is None

    async def _walked(self, page: _Page, width: int) -> list[str]:
        viewer, asked = page.viewer, page.asked
        first: list[str] = []
        skip = page.offset
        pins = np.zeros(0, dtype=np.bytes_)
        if asked.pinned_first:
            pins, _ = await self._their_files(
                viewer, asked, page.asset_filter, None, Where("pinned")
            )
            first = _Files(pins, their_keys(pins, asked.seed, width)).between(
                skip, skip + page.limit
            )
            skip = max(0, skip - pins.size)
        need = skip + page.limit - len(first)
        bits = _group_bits(width)
        below = _SPREAD_BITS - bits
        binds = shuffle_binds(asked.seed, library_of_width(bits))
        past = None if page.after is None else their_keys(_one(page.after), asked.seed, width)[0]
        at = 0 if past is None else int(past) >> (64 - bits)
        shown, _ = _shown(page.stats, reveal=page.reveal, named=0, hidden_only=False)
        stride = min(_MOST_GROUPS, 16 + need * (1 << bits) * 5 // (4 * shown))
        listed: list[str] = []
        while len(listed) < need and at < 1 << bits:
            groups = rows_at(np.arange(at, min(1 << bits, at + stride)), binds)
            rows = await self._db.fetch_all(
                # nosemgrep: sift-no-string-built-sql
                _THEIRS_IN,
                {
                    "groups": json.dumps(np.sort(groups << below).tolist()),
                    "span": (1 << below) - 1,
                    "viewer": viewer.id,
                    "reveal": page.reveal,
                },
            )
            ids = np.array([str(row["id"]).encode() for row in rows], dtype=np.bytes_)
            ids = ids[~np.isin(ids, pins)]
            keys = their_keys(ids, asked.seed, width)
            if past is not None:
                ids, keys = ids[keys > past], keys[keys > past]
            listed += _Files(ids, keys).between(0, ids.size)
            at += stride
        return first + listed[skip:need]

    async def _their_rows(self, page: _Page, listed: Sequence[str]) -> list[Row]:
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
        width: int,
    ) -> int | None:
        mine = _one(asset_id)
        files, _ = await self._their_shuffle(viewer, asked, asset_filter, words, width)
        begun = 0
        for part in files:
            if np.any(part.ids == mine[0]):
                return begun + part.before(their_keys(mine, asked.seed, width)[0])
            begun += part.ids.size
        return None


def _narrows(asked: _Asked, asset_filter: AssetFilter) -> bool:
    return (
        _constrains(asset_filter.where)
        or asset_filter.leaving
        or asked.tag_id is not None
        or asked.collection_id is not None
        or asked.hidden_only
    )


def walks_their_index(held: int, shown: int, walked: int, width: int) -> bool:
    if shown == 0:
        return False
    groups = walked * (1 << _group_bits(width)) // shown
    return _GROUP_COST * groups + _FILE_COST * walked * held // shown < held


def _ids_in(text: str | None) -> npt.NDArray[np.bytes_]:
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
