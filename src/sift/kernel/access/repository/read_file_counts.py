# SPDX-License-Identifier: AGPL-3.0-or-later
"""What every read of a wall of files shares: the question taken apart into its stored terms, the
binds a read takes, and the wall's total, stored where one count answers it and counted once a
question where none does."""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass, replace

from sift.kernel.access.constraints import (
    PREDICATES,
    AllOf,
    AnyOf,
    AssetFilter,
    Node,
    Not,
    Where,
)
from sift.kernel.access.filter_parts import FILES_LEAVING, LEAVING
from sift.kernel.access.kept_counts import BYTES, FILES, CountsOf, kept_counts
from sift.kernel.access.repository.asset_positions import LIBRARY_FILES, sorted_drive
from sift.kernel.access.repository.assets import (
    RANKED_LIST,
    assets_count_query,
    library_of_width,
)
from sift.kernel.access.repository.core import RepositoryCore
from sift.kernel.access.shared_files import unshared_total
from sift.kernel.access.viewer import Viewer
from sift.kernel.access.visibility_by_media import COLUMN_WHOLE_NOW
from sift.kernel.changes import mark_for, mark_of_every_view
from sift.kernel.db import Row, point_read
from sift.kernel.sql_splice import splice

# A user's stored counts and the highest row number handed out, one seek per page (`drive_for`).
# A User whose counts are refilling (`visibility_refill`) has a row even before their own is back:
# their counts read low until the refill ends, and `refilling` says so. `leaving`: a delete holds
# files, which the stored counts still count and no wall lists (`AssetFilter.leaving`).
_VIEWER_STATS = point_read(
    "access.viewer_stats",
    splice(
        "SELECT COALESCE(s.permitted, 0) AS permitted, COALESCE(s.concealed, 0) AS concealed,"
        " COALESCE(s.permitted_bytes, 0) AS permitted_bytes,"
        " COALESCE(s.concealed_bytes, 0) AS concealed_bytes,"
        " (SELECT MAX(rowid) FROM assets) AS library, r.user_id IS NOT NULL AS refilling,"
        " {{LEAVING}} AS leaving"
        " FROM (SELECT ?1 AS user_id) v"
        " LEFT JOIN {{KEPT}} s ON s.user_id = v.user_id"
        " LEFT JOIN visibility_refill r ON r.user_id = v.user_id"
        " WHERE s.user_id IS NOT NULL OR r.user_id IS NOT NULL",
        KEPT=kept_counts(CountsOf.LIBRARY, *FILES, *BYTES, reader="?1"),
        LEAVING=FILES_LEAVING,
    ),
)

#: The files of a wall a delete holds: walked from the held ids, so it costs what is held.
_HELD_HERE = "({{FILTER}}) AND {{LEAVING}}"

# One thing's stored counts for one user, kept as the walls' are; no row is nothing permitted.
_ENTITY_COUNT = point_read(
    "access.entity_count",
    splice(
        "SELECT permitted, concealed, permitted_bytes, concealed_bytes FROM {{KEPT}}"
        " WHERE user_id = ?1 AND kind = ?2 AND object_id = ?3",
        KEPT=kept_counts(CountsOf.THING, *FILES, *BYTES, reader="?1", kind="?2", object_id="?3"),
    ),
)

# Whether a tag has a tag filed under it, which `tags:` then takes in.
_TAG_BRANCHES = point_read("access.tag_branches", "SELECT 1 FROM tags WHERE parent_id = ? LIMIT 1")

#: The one-value conditions a stored count answers exactly, and the kind it is stored under.
_STORED_KINDS = {
    "people": "person",
    "usernames": "username",
    "collections": "collection",
    "photo_sets": "photo_set",
    "songs": "song",
    "sites": "site",
    "tags": "tag",
}

#: The conditions whose values split the library, a file under exactly one, so a count of several
#: values is the sum of theirs; by the kind each value's count is kept under.
_PARTITIONS = {"media_type": "media"}

#: How many questions' totals are carried to the pages that continue them.
_TOTALS_KEPT = 256

_WORD_LEAVES = frozenset({"text_match", "text_contains"})
_WORD_LIST = "a.id IN (SELECT value FROM json_each(:word_ids))"
#: The same for a list that is best match first, which a page ranks by (`ranked_by_its_list`).
_RANKED_WORD_LIST = f"a.id IN (SELECT value FROM {RANKED_LIST})"  # noqa: S608

#: The conditions that, for anybody but an admin, walk every file they may be shown: a kept list
#: stands for them too, so one walk answers the page, its total and every column. Not the folder,
#: whose subtree is a part of the statement it is asked in.
_WALKED_LEAVES = frozenset(
    key
    for key, text in PREDICATES.items()
    if " viewer_assets sv" in text and key not in _WORD_LEAVES and key != "folder"
)


@dataclass(frozen=True, slots=True)
class WordMatches:
    """One viewer's files holding some words, as a JSON array (`word_matches`)."""

    viewer: str
    words: tuple[str, tuple[str, ...]] | None
    ids: str
    count: int
    #: Whether `ids` is best match first, from the viewer's own index, for a page to order by.
    ranked: bool = False
    #: The other conditions every file of `ids` also passes (`things_of`).
    things: tuple[Node, ...] = ()


def _is_word(node: Node) -> bool:
    return isinstance(node, Where) and node.key in _WORD_LEAVES


def _asks_words(node: Node) -> bool:
    if isinstance(node, Not):
        return _asks_words(node.part)
    if isinstance(node, AllOf | AnyOf):
        return any(_asks_words(part) for part in node.parts)
    return _is_word(node)


def _words_alone(node: Node) -> bool:
    terms = _terms(node)
    return bool(terms) and all(map(_is_word, terms))


def _beside_an_or(node: Node) -> tuple[Node, ...]:
    """Each side of an OR, outside any NOT, that asks words and nothing else."""
    if isinstance(node, AnyOf):
        return tuple(
            found
            for part in node.parts
            for found in ((part,) if _words_alone(part) else _beside_an_or(part))
        )
    if isinstance(node, AllOf):
        return tuple(found for part in node.parts for found in _beside_an_or(part))
    return ()


def _swapped(node: Node, old: Node, new: Node) -> Node:
    """A tree with every `old` in it replaced by `new`."""
    if node == old:
        return new
    if isinstance(node, Not):
        return Not(_swapped(node.part, old, new))
    if isinstance(node, AllOf):
        return AllOf(tuple(_swapped(part, old, new) for part in node.parts))
    if isinstance(node, AnyOf):
        return AnyOf(tuple(_swapped(part, old, new) for part in node.parts))
    return node


def _word_side(where: Node) -> Node | None:
    """The one side of an OR asking every word the tree asks (a search by meaning's, the model's
    files OR the words'); None where words are asked anywhere else."""
    sides = _beside_an_or(where)
    if len(sides) != 1 or _asks_words(_swapped(where, sides[0], AllOf())):
        return None
    return sides[0]


#: What a condition on the viewer's own marks reads: only files they marked can pass it.
_THEIR_MARKS = " FROM asset_user_state s WHERE s.user_id = :viewer"

#: The conditions a file can pass whoever is shown it, asked of each file a walk of the library
#: passes: every one that does not start from the viewer's own files or marks.
_ROW_LEAVES = frozenset(
    key
    for key, text in PREDICATES.items()
    if key not in _WALKED_LEAVES | _WORD_LEAVES | {"folder"} and _THEIR_MARKS not in text
)


def _asks_rows(node: Node) -> bool:
    """Whether any condition of a tree, at any depth, is one of `_ROW_LEAVES`."""
    if isinstance(node, Not):
        return _asks_rows(node.part)
    if isinstance(node, AllOf | AnyOf):
        return any(_asks_rows(part) for part in node.parts)
    return node.key in _ROW_LEAVES


def _asks_sharing(node: Node) -> bool:
    if isinstance(node, Not):
        return _asks_sharing(node.part)
    if isinstance(node, AllOf | AnyOf):
        return any(_asks_sharing(part) for part in node.parts)
    return node.key in ("shared", "restricted")


def sharing_stands_on(asset_filter: AssetFilter, facet: str | None = None) -> str | None:
    """What a kept answer about who files are shared with is of besides its asker's own mark,
    which a guest's share does not move; None for any other question."""
    if facet == "sharing" or _asks_sharing(asset_filter.where):
        return mark_of_every_view()
    return None


def _constrains(node: Node) -> bool:
    """Whether a tree narrows anything: ALL of nothing, however nested, does not."""
    if isinstance(node, AllOf):
        return any(_constrains(part) for part in node.parts)
    return True


def _terms(node: Node) -> tuple[Node, ...]:
    """The conditions that must all hold, nested ALLs opened."""
    if isinstance(node, AllOf):
        return tuple(term for part in node.parts for term in _terms(part))
    return (node,)


#: One stored count: a row of `viewer_entity_counts`, or several of them added up.
_Count = Row | Mapping[str, int]

_COUNT_COLUMNS = ("permitted", "concealed", "permitted_bytes", "concealed_bytes")


def _summed(rows: Sequence[Row | None]) -> dict[str, int]:
    """Stored counts added column by column; no row adds nothing."""
    return {
        column: sum(0 if row is None else int(row[column]) for row in rows)
        for column in _COUNT_COLUMNS
    }


def _partition_of(term: Node) -> tuple[str, tuple[str, ...]] | None:
    """The kind and values of a term asking one or more values of a condition in `_PARTITIONS`,
    as one set or as ANY of several; None for any other term."""
    parts = term.parts if isinstance(term, AnyOf) else (term,)
    asked = [part for part in parts if isinstance(part, Where)]
    keys = {part.key for part in asked}
    if not parts or len(asked) != len(parts) or len(keys) != 1:
        return None
    kind = _PARTITIONS.get(keys.pop())
    if kind is None:
        return None
    return kind, tuple(sorted({str(value) for part in asked for value in part.values}))


def _cut_to(asset_filter: AssetFilter, kind: str | None) -> frozenset[str] | None:
    """The values a filter keeps when every term of it asks values of the partition kept as
    `kind`, so its column is the stored one cut to them; None when anything else is asked."""
    splits = [_partition_of(term) for term in _terms(asset_filter.where)]
    if kind is None or not splits:
        return None
    kept: list[frozenset[str]] = []
    for split in splits:
        if split is None or split[0] != kind:
            return None
        kept.append(frozenset(split[1]))
    return frozenset.intersection(*kept)


def _shown(row: _Count | None, *, reveal: int, named: int, hidden_only: bool) -> tuple[int, int]:
    """`(files, bytes)` of a stored count by the page's own two vault rules; no row is none."""
    if row is None:
        return 0, 0
    permitted, concealed = int(row["permitted"]), int(row["concealed"])
    permitted_bytes, concealed_bytes = int(row["permitted_bytes"]), int(row["concealed_bytes"])
    if hidden_only:
        return (concealed if reveal else 0), (concealed_bytes if named else 0)
    return (
        permitted if reveal else permitted - concealed,
        permitted_bytes if named else permitted_bytes - concealed_bytes,
    )


#: A wall narrowed by Sharing status, Shared, and nothing else.
_ONLY_SHARED = AssetFilter(where=Where("shared"))


def _asks_nothing_else(asked: _Asked) -> bool:
    return (
        asked.tag_id is None
        and asked.collection_id is None
        and asked.photo_set_id is None
        and not asked.hidden_only
    )


def _conjuncts(asset_filter: AssetFilter) -> tuple[Node, ...]:
    """Every condition that must hold, however the ALLs nest: a read adding one of its own to a
    filter still finds the filter's."""
    return _terms(asset_filter.where)


def things_of(asset_filter: AssetFilter) -> tuple[Node, ...]:
    """The conditions every file must pass that a kept list can stand for (`_WALKED_LEAVES`), in
    one order however the filter wrote them."""
    found = {
        part
        for part in _conjuncts(asset_filter)
        if isinstance(part, Where) and part.key in _WALKED_LEAVES
    }
    return tuple(sorted(found, key=repr))


def words_of(asset_filter: AssetFilter) -> tuple[str, tuple[str, ...]] | None:
    """Words every file must hold, or every file of one side of an OR (`_word_side`), and their
    leaves; None for none, or any asked in more than one place or under a NOT."""
    parts = _conjuncts(asset_filter)
    leaves = tuple(
        sorted({part.key for part in parts if isinstance(part, Where) and _is_word(part)})
    )
    rest = [part for part in parts if not _is_word(part)]
    if asset_filter.text is None:
        return None
    if leaves:
        return None if any(_asks_words(part) for part in rest) else (asset_filter.text, leaves)
    side = _word_side(asset_filter.where)
    if side is None:
        return None
    return asset_filter.text, tuple(
        sorted({part.key for part in _terms(side) if isinstance(part, Where)})
    )


def _stands_for(viewer: Viewer, asset_filter: AssetFilter, words: WordMatches) -> bool:
    """Whether a list is this viewer's own matches of the words this filter asks."""
    return (
        not viewer.is_admin
        and words.viewer == viewer.id
        and words.words == words_of(asset_filter)
        and set(words.things) <= set(_conjuncts(asset_filter))
    )


def _narrowed(
    viewer: Viewer,
    asset_filter: AssetFilter,
    words: WordMatches | None,
    also: Node | None = None,
    *,
    whole: bool = False,
    walked: bool = False,
) -> tuple[str, str | None, dict[str, object]]:
    """The filter's text and binds, its words read from `words` only if that is this viewer's list
    for these words; and what a page's second read re-applies (None: nothing). `whole` for a
    read of every file it keeps, `walked` for a page walked in its order (`AssetFilter.predicate`)."""
    parts = _conjuncts(asset_filter)
    listed = words.ids if words is not None and _stands_for(viewer, asset_filter, words) else None
    used = asset_filter
    side = None if listed is None or any(map(_is_word, parts)) else _word_side(used.where)
    if side is not None and listed is not None:
        # The list in the words' own place: it holds the conditions beside them too, which stay.
        files = Where("assets", tuple(json.loads(listed)))
        used = replace(asset_filter, where=_swapped(asset_filter.where, side, files))
        listed = None
    elif listed is not None and words is not None:
        stood_for = set(words.things)
        rest = tuple(
            part
            for part in parts
            if not (_is_word(part) and words.words is not None) and part not in stood_for
        )
        used = replace(asset_filter, where=AllOf(rest))
    plain, bound = (used if also is None else used.also(also)).predicate(whole=whole, walked=walked)
    if listed is None:
        return plain, None, bound
    if words is not None and words.ranked:
        return f"({plain} AND {_RANKED_WORD_LIST})", plain, bound | {"word_ranked": listed}
    return f"({plain} AND {_WORD_LIST})", plain, bound | {"word_ids": listed}


@dataclass(frozen=True, slots=True)
class _Asked:
    """Which wall of files a page is of: its order, and what a read binds besides its window."""

    sort: str
    tag_id: str | None
    collection_id: str | None
    photo_set_id: str | None
    hidden_only: bool
    pinned_first: bool
    seed: int | None
    #: The library's highest row number, which the shuffle's width follows; None is the widest.
    library: int | None = None


def _walk_library(sort: str, width: int | None, library: int) -> int:
    """The row numbers a page's shuffle spans: a walk's own width where its first page named one
    (`AssetPage.shuffle_width`), else the library as it stands."""
    if sort != "random" or width is None:
        return library
    return library_of_width(width)


def _library_of(stats: Row | None) -> int:
    """The library's highest row number, off the viewer's stored counts; none is zero."""
    return 0 if stats is None or stats["library"] is None else int(stats["library"])


def listed_now(asset_filter: AssetFilter, stats: Row | None) -> AssetFilter:
    """The filter a wall reads with, the files a delete holds left out while one does."""
    if stats is None or not stats["leaving"]:
        return asset_filter
    return replace(asset_filter, leaving=True)


def _drive_permitted(stats: Row | None) -> int:
    """How many files the viewer sees, as a walk's side is chosen by: the whole library while their
    counts refill, since those read low until the refill ends and a walk led by their verdicts
    would then cost with everything they see."""
    if stats is None:
        return 0
    if stats["refilling"]:
        return _library_of(stats)
    return int(stats["permitted"])


def _walk_span(viewer: Viewer, stats: Row | None) -> int:
    """How many files a walk in an order passes at most: the library's for an admin, their own
    for anybody else, whose walk reads their own keys."""
    return _library_of(stats) if viewer.is_admin else _drive_permitted(stats)


def _sorted_drive_of(stats: Row | None) -> str:
    """Which side a read of every file a wall keeps walks first (`sorted_drive`)."""
    return sorted_drive(_drive_permitted(stats), _library_of(stats))


class FileCounts(RepositoryCore):
    """The stored terms, binds and totals the reads of many files share."""

    #: The totals counted lately, by question and the change bus's mark (`_once`).
    _kept_totals: OrderedDict[tuple[Hashable, str], tuple[int, int]] | None = None

    #: The sets of counts filled after start-up known to hold every file, by their marker's read.
    _filled: frozenset[str] = frozenset()

    def _asked_params(
        self,
        viewer: Viewer,
        asked: _Asked,
        *,
        reveal: int,
        limit: int,
        offset: int,
        pinned_first: bool,
        bound: Mapping[str, object],
    ) -> dict[str, object]:
        """What a read of one wall of files binds, for the wall `asked` names."""
        named = {"reveal_named": self._reveal_named(viewer)}
        return named | self._params(
            viewer,
            asset_id=None,
            reveal=reveal,
            limit=limit,
            offset=offset,
            tag_id=asked.tag_id,
            collection_id=asked.collection_id,
            photo_set_id=asked.photo_set_id,
            hidden_only=asked.hidden_only,
            pinned_first=pinned_first,
            seed=asked.seed,
            library=asked.library,
            bound=bound,
        )

    async def _whole(self, marker: str) -> bool:
        """Whether a set of counts filled after start-up holds every file (`visibility_by_media`):
        once it does, it always does, so the answer is kept. All but the fourth set's, which a
        folder's rename makes stale."""
        if marker == COLUMN_WHOLE_NOW:
            held = await self._db.fetch_one(marker)
            return held is not None and bool(held["done"])
        if marker not in self._filled:
            held = await self._db.fetch_one(marker)
            if held is None or not bool(held["done"]):
                return False
            self._filled = self._filled | {marker}
        return True

    async def _page_total(
        self,
        viewer: Viewer,
        stats: Row | None,
        asset_filter: AssetFilter,
        asked: _Asked,
        where: str,
        bound: Mapping[str, object],
        *,
        reveal: int,
        limit: int,
        offset: int,
        stored: Sequence[_Count | None] | None = None,
        continued: bool = False,
        theirs: bool = False,
    ) -> tuple[int, int]:
        """`(files, bytes)` on the whole wall, pins included: stored for an unfiltered wall or one
        narrowed by one stored term (`stored`, every term of the question), else counted from the
        page's own seams, once a question. A vaulted file adds no bytes while the vault is shut."""
        named = self._reveal_named(viewer)
        narrowed = (
            _constrains(asset_filter.where)
            or asked.tag_id is not None
            or asked.collection_id is not None
        )
        if not narrowed or (stored is not None and len(stored) == 1):
            row = stats if not narrowed or stored is None else stored[0]
            files, size = _shown(row, reveal=reveal, named=named, hidden_only=asked.hidden_only)
            if not asset_filter.leaving:
                return files, size
            held, held_size = await self._held_here(viewer, asked, asset_filter, reveal=reveal)
            return files - held, size - held_size
        params = self._asked_params(
            viewer,
            asked,
            reveal=reveal,
            limit=limit,
            offset=offset,
            pinned_first=asked.pinned_first,
            bound=bound,
        )

        # A filter on a file's own row is asked of the viewer's own files, never of the library's;
        # `theirs` where the caller's `where` asks each file in turn.
        theirs = theirs or (not viewer.is_admin and _asks_rows(asset_filter.where))

        async def count() -> tuple[int, int]:
            shared = await self._shared_total(viewer, stats, asset_filter, asked, reveal)
            if shared is not None:
                return shared
            counted = await self._db.fetch_all(assets_count_query(where, theirs=theirs), params)
            return int(counted[0]["total_count"]), int(counted[0]["total_bytes"])

        question = (
            viewer.id,
            viewer.cache_stamp,
            reveal,
            named,
            asked.hidden_only,
            asked.tag_id,
            asked.collection_id,
            sharing_stands_on(asset_filter),
            # A digest, as a guest's words bind every file they match.
            hashlib.blake2b(
                repr(
                    (where, sorted((name, repr(value)) for name, value in bound.items()))
                ).encode(),
                digest_size=16,
            ).digest(),
        )
        mark = mark_for(viewer.id, admin=viewer.is_admin)
        return await self._once(question, mark, continued, count)

    async def _shared_total(
        self,
        viewer: Viewer,
        stats: Row | None,
        asset_filter: AssetFilter,
        asked: _Asked,
        reveal: int,
    ) -> tuple[int, int] | None:
        """`(files, bytes)` on a wall of the shared files and nothing else, by what it leaves out,
        off the stored total while that is whole; None for any other, or where listing is cheaper."""
        if asset_filter != _ONLY_SHARED or not viewer.is_admin or not _asks_nothing_else(asked):
            return None
        if stats is None or stats["refilling"]:
            return None
        named = self._reveal_named(viewer)
        left = await unshared_total(self._db, viewer.id, reveal=reveal, named=named)
        if left is None:
            return None
        files, size = _shown(stats, reveal=reveal, named=named, hidden_only=False)
        return max(0, files - left[0]), max(0, size - left[1])

    async def _held_here(
        self, viewer: Viewer, asked: _Asked, asset_filter: AssetFilter, *, reveal: int
    ) -> tuple[int, int]:
        """`(files, bytes)` a stored total counts on this wall that a delete holds."""
        where, bound = asset_filter.as_asked().predicate(whole=viewer.is_admin)
        params = self._asked_params(
            viewer, asked, reveal=reveal, limit=1, offset=0, pinned_first=False, bound=bound
        )
        held = await self._db.fetch_all(
            assets_count_query(splice(_HELD_HERE, FILTER=where, LEAVING=LEAVING)), params
        )
        return int(held[0]["total_count"]), int(held[0]["total_bytes"])

    async def _once(
        self,
        question: Hashable,
        mark: str | None,
        continued: bool,
        count: Callable[[], Awaitable[tuple[int, int]]],
    ) -> tuple[int, int]:
        """A question's total, counted on its first page and carried to the pages continuing it
        while nothing its asker may see has moved since (`mark`, theirs on the change bus)."""
        if self._kept_totals is None:
            self._kept_totals = OrderedDict()
        kept = self._kept_totals
        held = kept.get((question, mark)) if continued and mark is not None else None
        if held is not None:
            return held
        total = await count()
        if mark is not None:
            kept[(question, mark)] = total
            while len(kept) > _TOTALS_KEPT:
                kept.popitem(last=False)
        return total

    async def _stored_terms(
        self, viewer: Viewer, asset_filter: AssetFilter, asked: _Asked
    ) -> tuple[list[_Count | None], bool, AssetFilter]:
        """The stored count of each term of this question that one count answers, whether those
        terms are the whole question, and the filter with them first, fewest files first: the
        planner reads the first one's members and tests the rest."""
        wanted: list[tuple[str, str]] = []
        if asked.tag_id is not None:
            wanted.append(("tag", asked.tag_id))
        # A collection's wall arrives as a `collections` term (`visible_assets`), counted below.
        rows: list[_Count | None] = [
            await self._db.fetch_one(_ENTITY_COUNT, (viewer.id, kind, object_id))
            for kind, object_id in wanted
        ]
        counted: list[tuple[int, Node]] = []
        rest: list[Node] = []
        for term in _terms(asset_filter.where):
            split = _partition_of(term)
            row: _Count | None
            if split is not None:
                kind, values = split
                row = _summed(
                    [
                        await self._db.fetch_one(_ENTITY_COUNT, (viewer.id, kind, value))
                        for value in values
                    ]
                )
            else:
                stored_kind = await self._stored_kind(viewer, term)
                if stored_kind is None or not isinstance(term, Where):
                    rest.append(term)
                    continue
                row = await self._db.fetch_one(
                    _ENTITY_COUNT, (viewer.id, stored_kind, str(term.values[0]))
                )
            rows.append(row)
            counted.append((0 if row is None else int(row["permitted"]), term))
        if counted and len(counted) + len(rest) > 1:
            first = [term for _files, term in sorted(counted, key=lambda one: one[0])]
            asset_filter = replace(asset_filter, where=AllOf((*first, *rest)))
        return rows, not rest, asset_filter

    async def _stored_kind(self, viewer: Viewer, term: Node) -> str | None:
        """The kind a stored count of this one condition is kept under, or None for none."""
        if not isinstance(term, Where) or len(term.values) != 1:
            return None
        kind = _STORED_KINDS.get(term.key)
        # A tag takes in its branch. Asked for an admin only, so what is filed under a tag a guest
        # is shown nothing of never changes how long their read takes.
        if kind == "tag" and (
            not viewer.is_admin
            or await self._db.fetch_one(_TAG_BRANCHES, (term.values[0],)) is not None
        ):
            return None
        # The stored count of a collection is kept for everybody who may see a file in it, and a
        # guest's own is nobody else's to count: anybody but an admin is counted from the files
        # the filter keeps, whichever collection it names, so no answer and no timing tells them.
        if kind == "collection" and not viewer.is_admin:
            return None
        return kind

    async def _sees_every_file(
        self, viewer: Viewer, stats: Row | None, asked: _Asked, asset_filter: AssetFilter
    ) -> bool:
        """Whether a wall is every file the library holds, the vault's aside: nothing narrows it,
        and this viewer holds a verdict on each file, as many as the library has."""
        if (
            stats is None
            or asset_filter.leaving
            or _constrains(asset_filter.where)
            or asked.tag_id is not None
            or asked.collection_id is not None
            or asked.hidden_only
        ):
            return False
        library = await self._db.fetch_one(LIBRARY_FILES)
        return library is not None and int(library["files"]) == int(stats["permitted"])
