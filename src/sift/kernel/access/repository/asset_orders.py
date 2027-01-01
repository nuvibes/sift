# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import numpy as np

from sift.kernel.access import viewer_orders
from sift.kernel.when import day_start, today

if TYPE_CHECKING:
    from collections.abc import Mapping

    import numpy.typing as npt

    from sift.kernel.access.constraints import AssetFilter

# quirk: SQLite turns an integer product past 64 bits into a float
_ROUNDS = 6
_MOST_BITS = 31
_FEWEST_BITS = 2


def _rotated(x: str, by: str) -> str:
    return f"(((({x}) * :shuffle_twice) >> :{by}) & :shuffle_mask)"


def _shuffle_key(row: str) -> str:
    x = row
    for n in range(1, _ROUNDS + 1):
        x = f"(((({x}) + :shuffle_add_{n}) & :shuffle_mask) * :shuffle_times_{n}) & :shuffle_mask"
        if n < _ROUNDS:
            x = _rotated(x, f"shuffle_turn_{n}")
    return x


def shuffle_keys(rows: npt.NDArray[np.int64], binds: Mapping[str, int]) -> npt.NDArray[np.int64]:
    mask = binds["shuffle_mask"]
    x = rows.astype(np.int64)
    for n in range(1, _ROUNDS + 1):
        x = (((x + binds[f"shuffle_add_{n}"]) & mask) * binds[f"shuffle_times_{n}"]) & mask
        if n < _ROUNDS:
            x = ((x * binds["shuffle_twice"]) >> binds[f"shuffle_turn_{n}"]) & mask
    return x


def rows_at(positions: npt.NDArray[np.int64], binds: Mapping[str, int]) -> npt.NDArray[np.int64]:
    mask = binds["shuffle_mask"]
    x = positions.astype(np.int64)
    for n in range(_ROUNDS, 0, -1):
        if n < _ROUNDS:
            x = ((x * binds["shuffle_twice"]) >> binds[f"shuffle_unturn_{n}"]) & mask
        x = (((x * binds[f"shuffle_undo_{n}"]) & mask) + binds[f"shuffle_unadd_{n}"]) & mask
    return x


_ID_BYTES = 32


def id_keys(ids: npt.NDArray[np.bytes_], seed: int | None) -> npt.NDArray[np.uint64]:
    high, low = shuffle_of(seed)
    keys = np.full(ids.size, high << 32 | low, dtype=np.uint64)
    parts = ids.astype(f"S{_ID_BYTES}").view("<u8").reshape(ids.size, _ID_BYTES // 8)
    for part in parts.T:
        keys = _each_drawn(keys ^ part)
    return keys


def _shuffled_row(position: str) -> str:
    x = position
    for n in range(_ROUNDS, 0, -1):
        if n < _ROUNDS:
            x = _rotated(x, f"shuffle_unturn_{n}")
        x = f"((((({x}) * :shuffle_undo_{n}) & :shuffle_mask) + :shuffle_unadd_{n}) & :shuffle_mask)"
    return x


_ORDER_TAILS: dict[str, str] = {
    "newest": "          a.added_at DESC, a.id DESC",
    "viewed": (
        "          (SELECT s.last_viewed_at FROM asset_user_state s"
        " WHERE s.asset_id = a.id AND s.user_id = :viewer) DESC NULLS LAST, a.id DESC"
    ),
    "oldest": "          a.added_at ASC, a.id ASC",
    "edited": (
        "          (SELECT e.edited_at FROM asset_edits e WHERE e.asset_id = a.id)"
        " DESC NULLS LAST, a.added_at DESC, a.id DESC"
    ),
    "name_az": (
        "          COALESCE(a.filename_sort, a.original_filename) ASC NULLS LAST, a.id ASC"
    ),
    "name_za": (
        "          COALESCE(a.filename_sort, a.original_filename) DESC NULLS LAST, a.id DESC"
    ),
    "longest": "          a.duration_ms DESC NULLS LAST, a.id DESC",
    "shortest": "          a.duration_ms ASC NULLS LAST, a.id ASC",
    "largest": "          a.size_bytes DESC NULLS LAST, a.id DESC",
    "smallest": "          a.size_bytes ASC NULLS LAST, a.id ASC",
    "most_viewed": (
        "          (SELECT s.view_count FROM asset_user_state s"
        " WHERE s.asset_id = a.id AND s.user_id = :viewer) DESC NULLS LAST, a.id DESC"
    ),
    "o_count": (
        "          NULLIF((SELECT s.o_count FROM asset_user_state s"
        " WHERE s.asset_id = a.id AND s.user_id = :viewer), 0) DESC NULLS LAST, a.id DESC"
    ),
    "favorite": "          COALESCE(mine.favorite, 0) DESC, a.added_at DESC, a.id DESC",
    "rating": "          mine.rating DESC NULLS LAST, a.added_at DESC, a.id DESC",
    "favorited": (
        "          (SELECT MAX(o.id) FROM opinions o"
        " WHERE o.subject_kind = 'asset' AND o.subject_id = a.id AND o.user_id = :viewer"
        " AND o.kind = 'favorite' AND o.after = 1) DESC NULLS LAST, a.id DESC"
    ),
    "favorited_oldest": (
        "          (SELECT MAX(o.id) FROM opinions o"
        " WHERE o.subject_kind = 'asset' AND o.subject_id = a.id AND o.user_id = :viewer"
        " AND o.kind = 'favorite' AND o.after = 1) ASC NULLS LAST, a.id ASC"
    ),
    "random": "          " + _shuffle_key("a.rowid") + ", a.id",
    "relevance": "          rl.score ASC NULLS LAST, a.added_at DESC, a.id DESC",
    "similarity": (
        "          rl.score ASC NULLS LAST, sm.score ASC NULLS LAST, a.added_at DESC, a.id DESC"
    ),
}

KEYED_FIRST: dict[str, tuple[str, str]] = {
    "rating": ("rated", "newest"),
    "favorite": ("favorite", "newest"),
    "viewed": ("viewed", "id_desc"),
    "most_viewed": ("state_kept", "id_desc"),
    "o_count": ("o_counted", "id_desc"),
    "favorited": ("hearted", "id_desc"),
    "favorited_oldest": ("hearted", "id_asc"),
    "edited": ("edited_kept", "newest"),
}

MINE_ORDERED: dict[str, tuple[str, str]] = {
    "viewed": ("viewed_mine", "mine.last_viewed_at IS NOT NULL"),
    "most_viewed": ("most_viewed_mine", "1"),
    "o_count": ("o_count_mine", "mine.o_count != 0"),
}

_REST_TAILS: dict[str, str] = {
    "id_desc": "          a.id DESC",
    "id_asc": "          a.id ASC",
    "viewed_mine": "          mine.last_viewed_at DESC, mine.asset_id DESC",
    "most_viewed_mine": "          mine.view_count DESC, mine.asset_id DESC",
    "o_count_mine": "          mine.o_count DESC, mine.asset_id DESC",
    "edited_drive": "          e.edited_at DESC, a.added_at DESC, a.id DESC",
}

ORDER_DRIVES: dict[str, tuple[str, str]] = {
    **{sort: ("mine:" + sort, tail) for sort, (tail, _) in MINE_ORDERED.items()},
    "edited": ("edits:edited", "edited_drive"),
}

_OUTER_ORDERS = {"edited_drive": "edited"}


def outer_order(sort: str) -> str:
    return _OUTER_ORDERS.get(sort) or _THEIR_OUTER.get(sort, sort)


SHUFFLE_MODULUS = 2147483647

_SEED_SPREAD = 0x9E3779B97F4A7C15


def shuffle_of(seed: int | None) -> tuple[int, int]:
    chosen = day_start(today()) if seed is None else seed
    spread = (chosen % SHUFFLE_MODULUS) * _SEED_SPREAD & 0xFFFFFFFFFFFFFFFF
    return spread & 0xFFFFFFFF, spread >> 32


def shuffle_bits(library: int | None) -> int:
    if library is None:
        return _MOST_BITS
    return max(_FEWEST_BITS, min(_MOST_BITS, int(library).bit_length()))


def library_of_width(bits: int) -> int:
    return (1 << max(_FEWEST_BITS, min(_MOST_BITS, int(bits)))) - 1


def shuffle_binds(seed: int | None, library: int | None) -> dict[str, int]:
    bits = shuffle_bits(library)
    mask = (1 << bits) - 1
    binds = {"shuffle_mask": mask, "shuffle_twice": mask + 2}
    high, low = shuffle_of(seed)
    state = high << 32 | low
    for n in range(1, _ROUNDS + 1):
        state, drawn = _drawn(state)
        add, times = drawn & mask, (drawn >> 32) & mask & ~7 | 5
        state, spun = _drawn(state)
        turn = 1 + spun % (bits - 1)
        binds |= {
            f"shuffle_add_{n}": add,
            f"shuffle_times_{n}": times,
            f"shuffle_unadd_{n}": (mask + 1 - add) & mask,
            f"shuffle_undo_{n}": pow(times, -1, mask + 1),
            f"shuffle_turn_{n}": turn,
            f"shuffle_unturn_{n}": bits - turn,
        }
    return binds


_STEP, _FIRST, _SECOND = 0x9E3779B97F4A7C15, 0xBF58476D1CE4E5B9, 0x94D049BB133111EB


def _drawn(state: int) -> tuple[int, int]:
    state = (state + _STEP) & 0xFFFFFFFFFFFFFFFF
    z = state
    z = ((z ^ (z >> 30)) * _FIRST) & 0xFFFFFFFFFFFFFFFF
    z = ((z ^ (z >> 27)) * _SECOND) & 0xFFFFFFFFFFFFFFFF
    return state, z ^ (z >> 31)


def _each_drawn(states: npt.NDArray[np.uint64]) -> npt.NDArray[np.uint64]:
    z = states + np.uint64(_STEP)
    z = (z ^ (z >> np.uint64(30))) * np.uint64(_FIRST)
    z = (z ^ (z >> np.uint64(27))) * np.uint64(_SECOND)
    return z ^ (z >> np.uint64(31))


_SEEK_AFTER: dict[str, str] = {
    "newest": "(a.added_at, a.id) < (:after_key, :after_id)",
    "oldest": "(a.added_at, a.id) > (:after_key, :after_id)",
    "name_az": (
        "(:after_key IS NULL AND COALESCE(a.filename_sort, a.original_filename) IS NULL"
        " AND a.id > :after_id)"
        " OR (:after_key IS NOT NULL AND ("
        "COALESCE(a.filename_sort, a.original_filename) IS NULL"
        " OR (COALESCE(a.filename_sort, a.original_filename), a.id) > (:after_key, :after_id)))"
    ),
    "name_za": (
        "(:after_key IS NULL AND COALESCE(a.filename_sort, a.original_filename) IS NULL"
        " AND a.id < :after_id)"
        " OR (:after_key IS NOT NULL AND ("
        "COALESCE(a.filename_sort, a.original_filename) IS NULL"
        " OR (COALESCE(a.filename_sort, a.original_filename), a.id) < (:after_key, :after_id)))"
    ),
    "longest": (
        "(:after_key IS NULL AND a.duration_ms IS NULL AND a.id < :after_id)"
        " OR (:after_key IS NOT NULL AND (a.duration_ms IS NULL"
        " OR (a.duration_ms, a.id) < (:after_key, :after_id)))"
    ),
    "shortest": (
        "(:after_key IS NULL AND a.duration_ms IS NULL AND a.id > :after_id)"
        " OR (:after_key IS NOT NULL AND (a.duration_ms IS NULL"
        " OR (a.duration_ms, a.id) > (:after_key, :after_id)))"
    ),
    "largest": (
        "(:after_key IS NULL AND a.size_bytes IS NULL AND a.id < :after_id)"
        " OR (:after_key IS NOT NULL AND (a.size_bytes IS NULL"
        " OR (a.size_bytes, a.id) < (:after_key, :after_id)))"
    ),
    "smallest": (
        "(:after_key IS NULL AND a.size_bytes IS NULL AND a.id > :after_id)"
        " OR (:after_key IS NOT NULL AND (a.size_bytes IS NULL"
        " OR (a.size_bytes, a.id) > (:after_key, :after_id)))"
    ),
    "random": (f"({_shuffle_key('a.rowid')}, a.id) > ({_shuffle_key(':after_key')}, :after_id)"),
}


def _before_last(key: str, ahead: str) -> str:
    return (
        f"(:after_key IS NULL AND ({key} IS NOT NULL OR a.id {ahead} :after_id))"
        f" OR (:after_key IS NOT NULL AND {key} IS NOT NULL"
        f" AND ({key}, a.id) {ahead} (:after_key, :after_id))"
    )


_NAME_KEY = "COALESCE(a.filename_sort, a.original_filename)"

_SEEK_BEFORE: dict[str, str] = {
    "newest": "(a.added_at, a.id) > (:after_key, :after_id)",
    "oldest": "(a.added_at, a.id) < (:after_key, :after_id)",
    "name_az": _before_last(_NAME_KEY, "<"),
    "name_za": _before_last(_NAME_KEY, ">"),
    "longest": _before_last("a.duration_ms", ">"),
    "shortest": _before_last("a.duration_ms", "<"),
    "largest": _before_last("a.size_bytes", ">"),
    "smallest": _before_last("a.size_bytes", "<"),
    "random": (f"({_shuffle_key('a.rowid')}, a.id) < ({_shuffle_key(':after_key')}, :after_id)"),
}

_REST_SEEKS: dict[str, tuple[str, str]] = {
    "id_desc": ("a.id < :after_id", "a.id > :after_id"),
    "id_asc": ("a.id > :after_id", "a.id < :after_id"),
}


def seek_sides(sort: str) -> tuple[str, str]:
    if sort in _REST_SEEKS:
        return _REST_SEEKS[sort]
    if sort in _THEIR_SEEKS:
        return _THEIR_SEEKS[sort]
    return _SEEK_AFTER[sort], _SEEK_BEFORE[sort]


if set(_SEEK_BEFORE) != set(_SEEK_AFTER):  # pragma: no cover
    raise RuntimeError("the seek predicates name different sorts on their two sides")

_SEEK_KEY_OF: dict[str, str] = {
    "newest": "added_at",
    "oldest": "added_at",
    "name_az": "COALESCE(filename_sort, original_filename)",
    "name_za": "COALESCE(filename_sort, original_filename)",
    "longest": "duration_ms",
    "shortest": "duration_ms",
    "largest": "size_bytes",
    "smallest": "size_bytes",
    "random": "rowid",
}

SEEKABLE_SORTS: frozenset[str] = frozenset(_SEEK_AFTER)

ORDER_INDEXES: dict[str, str] = {
    "newest": "ix_assets_added_id",
    "oldest": "ix_assets_added_id",
    "name_az": "ix_assets_name",
    "name_za": "ix_assets_name",
    "longest": "ix_assets_duration",
    "shortest": "ix_assets_duration",
    "largest": "ix_assets_size",
    "smallest": "ix_assets_size",
}

if set(ORDER_INDEXES) != SEEKABLE_SORTS - {"random"}:  # pragma: no cover
    raise RuntimeError("an order an index walks names no index")


def walks_order(kept: int, library: int) -> bool:
    return kept * kept >= 25 * max(library, 1)


if set(_SEEK_AFTER) != set(_SEEK_KEY_OF):  # pragma: no cover
    raise RuntimeError("the seek predicates and the seek keys name different sorts")


_SEEK_OPEN = "\n AND ("
_SEEK_CLOSE = ")"


_SEEK_ANCHOR = "SELECT <<KEY>> AS key FROM assets WHERE id = ?"

_SEEK_ANCHORS: dict[str, str] = {
    sort: _SEEK_ANCHOR.replace("<<KEY>>", key) for sort, key in _SEEK_KEY_OF.items()
}


def seek_anchor(sort: str) -> str:
    return _SEEK_ANCHORS[sort]


_KEPT_KEYS = (
    ("COALESCE(a.filename_sort, a.original_filename)", "k.name"),
    ("a.added_at", "k.added_at"),
    ("a.duration_ms", "k.duration_ms"),
    ("a.size_bytes", "k.size_bytes"),
    ("e.edited_at", "k.edited_at"),
    ("a.id", "k.asset_id"),
)
_VERDICT_KEYS = (("a.id", "v.asset_id"),)


def _kept(text: str, keys: tuple[tuple[str, str], ...] = _KEPT_KEYS) -> str:
    for library, theirs in keys:
        text = text.replace(library, theirs)
    if re.search(r"\b[ae]\.", text):  # pragma: no cover
        raise RuntimeError("an order reads a key no viewer's row keeps")
    return text


_LEADS = {
    "newest": "added_at",
    "oldest": "added_at",
    "name_az": "name",
    "name_za": "name",
    "longest": "duration_ms",
    "shortest": "duration_ms",
    "largest": "size_bytes",
    "smallest": "size_bytes",
}

if set(_LEADS) != set(ORDER_INDEXES):  # pragma: no cover
    raise RuntimeError("an order an index walks has no kept key")

_BY_VERDICT = "verdict"

THEIR_ORDERS: dict[str, tuple[str, str]] = (
    {sort: ("theirs:" + sort, sort + "_theirs") for sort in ORDER_INDEXES}
    | {rest: (_BY_VERDICT, rest + "_theirs") for rest in _REST_SEEKS}
    | {"edited": ("theirs:edited", "edited_theirs")}
)

THEIR_DRIVES: dict[str, tuple[str, str]] = {
    "theirs:" + sort: (viewer_orders.INDEXES[lead], "") for sort, lead in _LEADS.items()
} | {"theirs:edited": (viewer_orders.INDEXES["edited_at"], " AND k.edited_at IS NOT NULL")}

_THEIR_TAILS: dict[str, str] = (
    {sort + "_theirs": _kept(_ORDER_TAILS[sort]) for sort in ORDER_INDEXES}
    | {rest + "_theirs": _kept(_REST_TAILS[rest], _VERDICT_KEYS) for rest in _REST_SEEKS}
    | {"edited_theirs": _kept(_REST_TAILS["edited_drive"])}
)

_THEIR_SEEKS: dict[str, tuple[str, str]] = {
    sort + "_theirs": (_kept(_SEEK_AFTER[sort]), _kept(_SEEK_BEFORE[sort]))
    for sort in ORDER_INDEXES
} | {
    rest + "_theirs": (_kept(after, _VERDICT_KEYS), _kept(before, _VERDICT_KEYS))
    for rest, (after, before) in _REST_SEEKS.items()
}

_THEIR_OUTER = {order: sort for sort, (_, order) in THEIR_ORDERS.items()}

THEIR_WALKS: frozenset[str] = frozenset(_THEIR_TAILS)


def their_order(sort: str, *, admin: bool) -> tuple[str, str] | None:
    return None if admin else THEIR_ORDERS.get(sort)


DEFAULT_SORT = "newest"

RELEVANCE = "relevance"

SIMILARITY = "similarity"

SORT_KEYS: frozenset[str] = frozenset(_ORDER_TAILS)


def order_tail(sort: str) -> str:
    known = _ORDER_TAILS.get(sort) or _REST_TAILS.get(sort) or _THEIR_TAILS.get(sort)
    return known or _ORDER_TAILS[DEFAULT_SORT]


def ordering_for(sort: str | None, asset_filter: AssetFilter, *, by_meaning: bool = False) -> str:
    if sort is not None:
        if sort == RELEVANCE and not asset_filter.text and asset_filter.neighbours:
            return SIMILARITY
        return sort
    if asset_filter.text:
        return SIMILARITY if by_meaning else RELEVANCE
    return SIMILARITY if asset_filter.neighbours else DEFAULT_SORT
