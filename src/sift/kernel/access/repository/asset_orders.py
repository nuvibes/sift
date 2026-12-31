# SPDX-License-Identifier: AGPL-3.0-or-later
"""The orders a wall of files is sorted by: each sort's ORDER BY tail, the shuffle, and the
seek that continues a page after a row."""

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

#: The shuffle is a permutation of the row numbers below the smallest power of two above the
#: highest one (`shuffle_binds`), so a position in it names one row and a page is read position
#: by position. Each round adds a number and multiplies by an odd one, both drawn from the seed, and
#: all but the last rotate by half the width, carrying the high bits down: each a bijection modulo
#: that power. Every product stays inside SQLite's signed 64-bit integers, or the key turns float.
_ROUNDS = 6
#: The widest shuffle: products of two numbers below 2^31, or of one and 2^31 + 1, stay below 2^63.
_MOST_BITS = 31
_FEWEST_BITS = 2


def _rotated(x: str, by: str) -> str:
    """`x` rotated right by `by` bits within the shuffle's width: `:shuffle_twice` is the width's
    power plus one, so the product holds `x` twice side by side and one shift reads the rotation."""
    return f"(((({x}) * :shuffle_twice) >> :{by}) & :shuffle_mask)"


def _shuffle_key(row: str) -> str:
    """A row number's position in the shuffle, as SQL (`_ROUNDS` rounds of an add and a multiply,
    rotated between). Any row expression, so `_SEEK_AFTER` keys the anchor with the same text."""
    x = row
    for n in range(1, _ROUNDS + 1):
        x = f"(((({x}) + :shuffle_add_{n}) & :shuffle_mask) * :shuffle_times_{n}) & :shuffle_mask"
        if n < _ROUNDS:
            x = _rotated(x, f"shuffle_turn_{n}")
    return x


def shuffle_keys(rows: npt.NDArray[np.int64], binds: Mapping[str, int]) -> npt.NDArray[np.int64]:
    """`_shuffle_key` of many row numbers in one go, the same arithmetic in memory: a place counted
    over a wall's row numbers reads no key from the engine (`FileReads.position_of`)."""
    mask = binds["shuffle_mask"]
    x = rows.astype(np.int64)
    for n in range(1, _ROUNDS + 1):
        x = (((x + binds[f"shuffle_add_{n}"]) & mask) * binds[f"shuffle_times_{n}"]) & mask
        if n < _ROUNDS:
            x = ((x * binds["shuffle_twice"]) >> binds[f"shuffle_turn_{n}"]) & mask
    return x


def rows_at(positions: npt.NDArray[np.int64], binds: Mapping[str, int]) -> npt.NDArray[np.int64]:
    """`_shuffled_row` of many positions in one go: `shuffle_keys` undone."""
    mask = binds["shuffle_mask"]
    x = positions.astype(np.int64)
    for n in range(_ROUNDS, 0, -1):
        if n < _ROUNDS:
            x = ((x * binds["shuffle_twice"]) >> binds[f"shuffle_unturn_{n}"]) & mask
        x = (((x * binds[f"shuffle_undo_{n}"]) & mask) + binds[f"shuffle_unadd_{n}"]) & mask
    return x


#: How much of an id a guest's shuffle keys: more than the length of any Sift gives.
_ID_BYTES = 32


def id_keys(ids: npt.NDArray[np.bytes_], seed: int | None) -> npt.NDArray[np.uint64]:
    """Each file's key in the shuffle of anybody but an admin, from its own id and the seed. A
    row number would tell them how many files were added between two of theirs. Two of a million
    files share a key about once in forty million walls."""
    high, low = shuffle_of(seed)
    keys = np.full(ids.size, high << 32 | low, dtype=np.uint64)
    parts = ids.astype(f"S{_ID_BYTES}").view("<u8").reshape(ids.size, _ID_BYTES // 8)
    for part in parts.T:
        keys = _each_drawn(keys ^ part)
    return keys


def _shuffled_row(position: str) -> str:
    """The row number at a position in the shuffle, as SQL: `_shuffle_key` undone step by step."""
    x = position
    for n in range(_ROUNDS, 0, -1):
        if n < _ROUNDS:
            x = _rotated(x, f"shuffle_unturn_{n}")
        x = f"((((({x}) * :shuffle_undo_{n}) & :shuffle_mask) + :shuffle_unadd_{n}) & :shuffle_mask)"
    return x


# Every tail ends on `a.id`, a total order, so two files that tie cannot swap between pages.
# `NULLS LAST` keeps a file with no duration or size out of the front of "longest".
_ORDER_TAILS: dict[str, str] = {
    "newest": "          a.added_at DESC, a.id DESC",
    # When THIS user last opened it.
    "viewed": (
        "          (SELECT s.last_viewed_at FROM asset_user_state s"
        " WHERE s.asset_id = a.id AND s.user_id = :viewer) DESC NULLS LAST, a.id DESC"
    ),
    "oldest": "          a.added_at ASC, a.id ASC",
    # When its record was last edited (`kernel.access.edited`); pages by offset.
    "edited": (
        "          (SELECT e.edited_at FROM asset_edits e WHERE e.asset_id = a.id)"
        " DESC NULLS LAST, a.added_at DESC, a.id DESC"
    ),
    # Not `COLLATE NOCASE`, which folds ASCII only; see `kernel.sorting`.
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
    # How many times THIS user opened it; a file never opened has no row, so NULLS LAST.
    "most_viewed": (
        "          (SELECT s.view_count FROM asset_user_state s"
        " WHERE s.asset_id = a.id AND s.user_id = :viewer) DESC NULLS LAST, a.id DESC"
    ),
    # Times THIS user pressed the O mark; `NULLIF` puts a zero behind with the never touched.
    "o_count": (
        "          NULLIF((SELECT s.o_count FROM asset_user_state s"
        " WHERE s.asset_id = a.id AND s.user_id = :viewer), 0) DESC NULLS LAST, a.id DESC"
    ),
    # THIS user's heart and stars, off the `mine` join.
    "favorite": "          COALESCE(mine.favorite, 0) DESC, a.added_at DESC, a.id DESC",
    "rating": "          mine.rating DESC NULLS LAST, a.added_at DESC, a.id DESC",
    # When THIS user hearted it, off their `opinions`, by the opinion's id: a ULID never goes down,
    # where a clock steps backwards. A heart with no history sorts behind.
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
    # A shuffle that holds still while paged: a function of the row and the seed, not `random()`.
    "random": "          " + _shuffle_key("a.rowid") + ", a.id",
    # Closest match first; no text scores NULL and falls through to newest.
    "relevance": "          rl.score ASC NULLS LAST, a.added_at DESC, a.id DESC",
    # Nearest by meaning, apart from bm25 `relevance`. What the TEXT matched leads, or a literal
    # match the model did not name sorts behind every guess. Nothing ranked falls through to newest.
    "similarity": (
        "          rl.score ASC NULLS LAST, sm.score ASC NULLS LAST, a.added_at DESC, a.id DESC"
    ),
}

#: The orders a key of THIS viewer's leads, by sort: the condition that is exactly the keyed files,
#: and the order an index walks the rest in, so a page costs what the viewer marked, not the library.
KEYED_FIRST: dict[str, tuple[str, str]] = {
    "rating": ("rated", "newest"),
    "favorite": ("favorite", "newest"),
    "viewed": ("viewed", "id_desc"),
    # `view_count` is never NULL on a state row, so any row of this viewer's is keyed.
    "most_viewed": ("state_kept", "id_desc"),
    "o_count": ("o_counted", "id_desc"),
    "favorited": ("hearted", "id_desc"),
    "favorited_oldest": ("hearted", "id_asc"),
    "edited": ("edited_kept", "newest"),
}

#: The `KEYED_FIRST` sorts whose keyed files are walked off the viewer's own rows in an index's
#: order (`assets._DRIVES`): by sort, the order of those rows and the condition that keys one. The
#: order reads the state row the drive starts from, so it equals the sort's own over those files.
MINE_ORDERED: dict[str, tuple[str, str]] = {
    "viewed": ("viewed_mine", "mine.last_viewed_at IS NOT NULL"),
    "most_viewed": ("most_viewed_mine", "1"),
    "o_count": ("o_count_mine", "mine.o_count != 0"),
}

#: The orders only a part of a `KEYED_FIRST` page is read in: never a sort a caller names.
_REST_TAILS: dict[str, str] = {
    "id_desc": "          a.id DESC",
    "id_asc": "          a.id ASC",
    "viewed_mine": "          mine.last_viewed_at DESC, mine.asset_id DESC",
    "most_viewed_mine": "          mine.view_count DESC, mine.asset_id DESC",
    "o_count_mine": "          mine.o_count DESC, mine.asset_id DESC",
    "edited_drive": "          e.edited_at DESC, a.added_at DESC, a.id DESC",
}

#: The `KEYED_FIRST` sorts whose keyed files are walked from the table holding the key: by sort, the
#: drive (`assets._DRIVES`) and its index's order, which equals the sort's own over those rows.
ORDER_DRIVES: dict[str, tuple[str, str]] = {
    **{sort: ("mine:" + sort, tail) for sort, (tail, _) in MINE_ORDERED.items()},
    "edited": ("edits:edited", "edited_drive"),
}

#: A drive's order as the second read of an ids-first page, which does not join the drive, states it.
_OUTER_ORDERS = {"edited_drive": "edited"}


def outer_order(sort: str) -> str:
    """The order the second read of an ids-first page sorts its rows by (`_OUTER_ORDERS`)."""
    return _OUTER_ORDERS.get(sort) or _THEIR_OUTER.get(sort, sort)


#: How many shuffles there are; the route bounds a seed by it and the client mints below it.
SHUFFLE_MODULUS = 2147483647

#: Spreads a seed over 64 bits before it is split in two. Odd, so two seeds never share a shuffle.
_SEED_SPREAD = 0x9E3779B97F4A7C15


def shuffle_of(seed: int | None) -> tuple[int, int]:
    """The two halves of a seed the shuffle key binds: `:shuffle_offset` and `:shuffle_stride`.

    Any integer is folded into the space, so the key's arithmetic cannot overflow. No seed means
    today, from the machine's local midnight, so a wall holds still for a visit.
    """
    chosen = day_start(today()) if seed is None else seed
    spread = (chosen % SHUFFLE_MODULUS) * _SEED_SPREAD & 0xFFFFFFFFFFFFFFFF
    return spread & 0xFFFFFFFF, spread >> 32


def shuffle_bits(library: int | None) -> int:
    """The shuffle's width for a library whose highest row number is `library`: every row has a
    position, and at least half the positions are rows. None is the widest."""
    if library is None:
        return _MOST_BITS
    return max(_FEWEST_BITS, min(_MOST_BITS, int(library).bit_length()))


def library_of_width(bits: int) -> int:
    """The highest row number a shuffle `bits` wide spans, so `shuffle_bits` of it is `bits`
    (folded into the widths there are)."""
    return (1 << max(_FEWEST_BITS, min(_MOST_BITS, int(bits)))) - 1


def shuffle_binds(seed: int | None, library: int | None) -> dict[str, int]:
    """What the shuffle's key and its inverse bind, for one seed over one library's row numbers.

    The width follows the library, so a library passing a power of two is shuffled anew.
    """
    bits = shuffle_bits(library)
    mask = (1 << bits) - 1
    binds = {"shuffle_mask": mask, "shuffle_twice": mask + 2}
    high, low = shuffle_of(seed)
    state = high << 32 | low
    for n in range(1, _ROUNDS + 1):
        state, drawn = _drawn(state)
        # Odd, so each multiply is a bijection; 5 modulo 8, so none leaves the low bits as they are.
        add, times = drawn & mask, (drawn >> 32) & mask & ~7 | 5
        # A turn of 1 to `bits - 1` to the right, so no bit is carried by every seed the same way.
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


#: The step and the two multipliers of a splitmix64 stream.
_STEP, _FIRST, _SECOND = 0x9E3779B97F4A7C15, 0xBF58476D1CE4E5B9, 0x94D049BB133111EB


def _drawn(state: int) -> tuple[int, int]:
    """The next state and number of a splitmix64 stream, so every round's numbers follow from the
    whole seed and two near seeds draw unrelated rounds."""
    state = (state + _STEP) & 0xFFFFFFFFFFFFFFFF
    z = state
    z = ((z ^ (z >> 30)) * _FIRST) & 0xFFFFFFFFFFFFFFFF
    z = ((z ^ (z >> 27)) * _SECOND) & 0xFFFFFFFFFFFFFFFF
    return state, z ^ (z >> 31)


def _each_drawn(states: npt.NDArray[np.uint64]) -> npt.NDArray[np.uint64]:
    """`_drawn`'s number for each of many states, in arithmetic that wraps at 64 bits itself."""
    z = states + np.uint64(_STEP)
    z = (z ^ (z >> np.uint64(30))) * np.uint64(_FIRST)
    z = (z ^ (z >> np.uint64(27))) * np.uint64(_SECOND)
    return z ^ (z >> np.uint64(31))


#: How to continue a page from the row before it, for the sorts an index answers: one seek from
#: that row's key rather than a probe per row an offset passes over. Each is the tail's key compared
#: as a row value with the tail's NULLS LAST. Orders that read outside the row page by offset.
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
    # Here so a continued page follows THAT row whatever was added since; no index answers it.
    "random": (f"({_shuffle_key('a.rowid')}, a.id) > ({_shuffle_key(':after_key')}, :after_id)"),
}


def _before_last(key: str, ahead: str) -> str:
    """The rows before the one keyed `:after_key`, `:after_id` under an order of `key` with empty
    values last: `ahead` is how a key before it compares, the id breaking a tie the same way."""
    return (
        f"(:after_key IS NULL AND ({key} IS NOT NULL OR a.id {ahead} :after_id))"
        f" OR (:after_key IS NOT NULL AND {key} IS NOT NULL"
        f" AND ({key}, a.id) {ahead} (:after_key, :after_id))"
    )


_NAME_KEY = "COALESCE(a.filename_sort, a.original_filename)"

#: The rows before one, by order: `_SEEK_AFTER`'s other side, for a place counted from either end.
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

#: The orders of the files a `KEYED_FIRST` sort's key leaves out, by the id alone: the rows after
#: and before the one a place is counted for.
_REST_SEEKS: dict[str, tuple[str, str]] = {
    "id_desc": ("a.id < :after_id", "a.id > :after_id"),
    "id_asc": ("a.id > :after_id", "a.id < :after_id"),
}


def seek_sides(sort: str) -> tuple[str, str]:
    """The rows after and before one row under `sort`: a seekable sort, a rest order, or either
    as a viewer's own keys hold it (`THEIR_ORDERS`)."""
    if sort in _REST_SEEKS:
        return _REST_SEEKS[sort]
    if sort in _THEIR_SEEKS:
        return _THEIR_SEEKS[sort]
    return _SEEK_AFTER[sort], _SEEK_BEFORE[sort]


if set(_SEEK_BEFORE) != set(_SEEK_AFTER):  # pragma: no cover (an edit to one table)
    raise RuntimeError("the seek predicates name different sorts on their two sides")

#: The column each seekable sort's key is read from on the row a page continues after.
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

#: The sorts a page may be continued under; the client sends `after` only for these.
SEEKABLE_SORTS: frozenset[str] = frozenset(_SEEK_AFTER)

#: The index each order walks, by sort (`content.schema`'s sort indexes): a page of many of the
#: library's files names it, so its walk stops at the page whatever the planner was told.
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

if set(ORDER_INDEXES) != SEEKABLE_SORTS - {"random"}:  # pragma: no cover (an edit to one table)
    raise RuntimeError("an order an index walks names no index")


def walks_order(kept: int, library: int) -> bool:
    """Whether a page of a filter keeping `kept` files is cheaper walked in its order's index than
    read from its members and sorted: the walk costs about `50 * library / kept` probes for a page
    of fifty, the sort about `2 * kept`, as `assets.drive_for` weighs the verdict side."""
    return kept * kept >= 25 * max(library, 1)


if set(_SEEK_AFTER) != set(
    _SEEK_KEY_OF
):  # pragma: no cover (an edit to one table and not the other)
    raise RuntimeError("the seek predicates and the seek keys name different sorts")


_SEEK_OPEN = "\n AND ("
_SEEK_CLOSE = ")"


_SEEK_ANCHOR = "SELECT <<KEY>> AS key FROM assets WHERE id = ?"

_SEEK_ANCHORS: dict[str, str] = {
    sort: _SEEK_ANCHOR.replace("<<KEY>>", key) for sort, key in _SEEK_KEY_OF.items()
}


def seek_anchor(sort: str) -> str:
    """The statement that reads a row's key under `sort`, binding the row's id."""
    return _SEEK_ANCHORS[sort]


# --- the same orders off a viewer's own kept keys (`viewer_orders`) ------------------------------

#: A file's keys as its viewer's own row `k` holds them, by the text a library order reads. The
#: verdict's own key stands for the id where the verdict is what is walked.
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
    """An order's text reading the viewer's own row in place of the file's."""
    for library, theirs in keys:
        text = text.replace(library, theirs)
    if re.search(r"\b[ae]\.", text):  # pragma: no cover (an order added with a key not kept)
        raise RuntimeError("an order reads a key no viewer's row keeps")
    return text


#: The kept key each indexed order leads with (`viewer_orders.INDEXES`).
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

if set(_LEADS) != set(ORDER_INDEXES):  # pragma: no cover (an edit to one table)
    raise RuntimeError("an order an index walks has no kept key")

#: The verdict walked in its own key's order: the drive `assets._DRIVES` already holds.
_BY_VERDICT = "verdict"

#: The orders anybody but an admin walks off their own rows, so a page or a place passes no file
#: they are not shown: by sort, the drive (`assets._DRIVES`) and the order it is read in.
THEIR_ORDERS: dict[str, tuple[str, str]] = (
    {sort: ("theirs:" + sort, sort + "_theirs") for sort in ORDER_INDEXES}
    | {rest: (_BY_VERDICT, rest + "_theirs") for rest in _REST_SEEKS}
    | {"edited": ("theirs:edited", "edited_theirs")}
)

#: Each drive's index and what it adds to the viewer's seek: the Edited order's index is sparse.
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

#: Each walked off an index of the viewer's own rows, so a page of it stops at its last row.
THEIR_WALKS: frozenset[str] = frozenset(_THEIR_TAILS)


def their_order(sort: str, *, admin: bool) -> tuple[str, str] | None:
    """The drive and order a walk under `sort` reads for anybody but an admin, or None: an admin,
    or an order no kept key holds."""
    return None if admin else THEIR_ORDERS.get(sort)


#: What a request gets when it names no sort or one not offered; the added_at index serves it.
DEFAULT_SORT = "newest"

#: Closest match first, named once because the search route defaults to it and the grid does not.
RELEVANCE = "relevance"

#: Nearest first by what a model made of the words.
SIMILARITY = "similarity"

#: Every sort a caller may name; the router refuses anything else with a 422.
SORT_KEYS: frozenset[str] = frozenset(_ORDER_TAILS)


def order_tail(sort: str) -> str:
    """The ORDER BY tail of a sort, or of a rest order (`_REST_TAILS`); an unknown key is the
    default."""
    known = _ORDER_TAILS.get(sort) or _REST_TAILS.get(sort) or _THEIR_TAILS.get(sort)
    return known or _ORDER_TAILS[DEFAULT_SORT]


def ordering_for(sort: str | None, asset_filter: AssetFilter, *, by_meaning: bool = False) -> str:
    """The order a page is read in: the one named, else what the filter searched for decides."""
    if sort is not None:
        # Closest match with no words but a `like:` ranking is closeness to that file.
        if sort == RELEVANCE and not asset_filter.text and asset_filter.neighbours:
            return SIMILARITY
        return sort
    if asset_filter.text:
        return SIMILARITY if by_meaning else RELEVANCE
    # With no words, a ranking is a `like:`, which reads closest first.
    return SIMILARITY if asset_filter.neighbours else DEFAULT_SORT
