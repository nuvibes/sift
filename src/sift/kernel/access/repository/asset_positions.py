# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where a file sits on a wall, and a shuffled wall read position by position: the page's own
seams (`assets`) asked a count, a rank or a row number instead of a page."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sift.kernel.access.repository.asset_orders import (
    _SEEK_CLOSE,
    _SEEK_OPEN,
    ORDER_INDEXES,
    _kept,
    _shuffle_key,
    _shuffled_row,
    seek_sides,
)
from sift.kernel.access.repository.assets import (
    _COLUMNS,
    _COLUMNS_AT,
    _CONDITIONS,
    _COUNTED_JOINS,
    _CTES,
    _DRIVES,
    _FROM_AT,
    _ID_ORDERED,
    _INDEX_ORDERED,
    _JOINS,
    _RANKED_JOINS,
    _TOTAL_COLUMN,
    _WHERE_AT,
    _WHERE_OPEN,
    DRIVE_LIBRARY,
    DRIVE_VERDICT,
    _counted_rows,
    _ordered_by,
    assets_count_query,
    ranked_by_its_list,
)

#: How many rows of a sort one probe of a shuffled position costs.
_PROBE_COST = 5


def walks_positions(total: int, need: int, bits: int) -> bool:
    """Whether a shuffled page is cheaper read position by position than sorted whole: about
    `need * 2**bits / total` positions are probed for `need` rows of `total`, against a sort of
    `total`. A narrow filter sorts; a wide one walks."""
    return need * _PROBE_COST << bits < total * total


#: How many row numbers are keyed in memory for the cost of one probe of a shuffled position.
_ROWS_A_PROBE = 40


def starts_in_memory(total: int, need: int, bits: int) -> bool:
    """Whether a shuffled page deep in a wall of `total` files finds where it begins by keying the
    wall's row numbers in memory rather than walking every position before it: about
    `need * 2**bits / total` probes against `total` row numbers keyed."""
    return need * _ROWS_A_PROBE << bits > total * total


#: The anchor's position, the walk's start for a page continued after a row.
_AFTER_POSITION = "(" + _shuffle_key(":after_key") + ") + 1"

#: The column a shuffled page's rows carry their position in, which `shuffled_rows` orders by.
SHUFFLED_AT = "shuffled_at"


def _shown_at(position: str, where: str) -> str:
    """Whether the row at a shuffle position is one the page shows: the same rules and filter as
    `assets_query`, read by key alone."""
    walked = _DRIVES[DRIVE_LIBRARY][1].replace(_RANKED_JOINS, "")
    return (
        "EXISTS (SELECT 1"
        + _FROM_AT
        + walked
        + _WHERE_AT
        + "\n   AND a.rowid = "
        + _shuffled_row(position)
        + _WHERE_OPEN
        + where
        + _CONDITIONS
        + "\n)"
    )


#: Where a shuffled page begins when its first position is known (`FileReads._shuffle_start`).
_STARTED_AT = ":shuffle_start"


def shuffled_query(where: str, *, continued: bool = False, started: bool = False) -> str:
    """A shuffled page read position by position, each naming one row (`_shuffled_row`): the walk
    counts the shown rows as it goes and stops at the page's last. Nothing is ordered by the
    statement, which an engine may answer by reading every position first: each row carries its
    position for `shuffled_rows`. It sets out on a row never shown, so the filter is written once."""
    start = _AFTER_POSITION if continued else _STARTED_AT if started else "0"
    columns = _COLUMNS.replace(_TOTAL_COLUMN, "")
    return (
        _CTES  # noqa: S608
        + ",\nshuffled(position, before, shown) AS (\nSELECT "
        + start
        + " - 1, 0, 0"
        + "\nUNION ALL SELECT position + 1, before + shown, "
        + _shown_at("position + 1", where)
        + "\n  FROM shuffled"
        + "\n WHERE position < :shuffle_mask AND before + shown < :limit + :offset)"
        + _COLUMNS_AT
        + columns
        + ",\n       s.position AS "
        + SHUFFLED_AT
        + "\n  FROM shuffled s"
        + "\n  CROSS JOIN assets a ON a.rowid = "
        + _shuffled_row("s.position")
        + _DRIVES[DRIVE_LIBRARY][1]
        + _WHERE_AT
        + _WHERE_OPEN
        + "s.shown = 1 AND s.before >= :offset"
        + _CONDITIONS
        + "\n"
    )


def shuffled_rows(rows: Sequence[Any]) -> list[Any]:
    """A shuffled page's rows in their shuffle's order (`shuffled_query`)."""
    return sorted(rows, key=lambda row: int(row[SHUFFLED_AT]))


#: Whether one file is in a wall: the file's key sought first, never the wall's members walked.
_MEMBER_WHERE_AT = "\n WHERE a.id = :position_of"


def member_count_query(where: str) -> str:
    """Whether `:position_of` is among the files this viewer may see through the filter: one when
    it is, as `assets_count_query` counts, from the file's own row."""
    return (
        _CTES
        + "\nSELECT COUNT(*) AS total_count"
        + _FROM_AT
        + _COUNTED_JOINS
        + _MEMBER_WHERE_AT
        + _WHERE_OPEN
        + where
        + _CONDITIONS
    )


@ranked_by_its_list
def position_query(sort: str, where: str, *, arranged: bool = True) -> str:
    """Where one file sits in the order this query puts its rows in, from one, or no row: the
    page's own statement ranked, so a file this viewer may not see has no position, as a file
    that does not exist has none. A subquery, since a window cannot appear in a WHERE."""
    return (
        _CTES
        + "\nSELECT position FROM ("
        + "\nSELECT a.id AS ranked_id,"
        + "\n       ROW_NUMBER() OVER ("
        + _ordered_by(sort, arranged=arranged)
        + "\n       ) AS position"
        + _FROM_AT
        + _JOINS
        + _WHERE_AT
        + _WHERE_OPEN
        + where
        + _CONDITIONS
        + "\n)\n WHERE ranked_id = :position_of\n"
    )


def _capped_count_query(where: str, drive: str | None) -> str:
    """How many files `where` keeps, counting no further than `:cap`: the page's seams again."""
    from_at, joins = (_FROM_AT, _COUNTED_JOINS) if drive is None else _DRIVES[drive]
    joins = joins.replace(_RANKED_JOINS, "")
    return (
        _CTES
        + "\nSELECT COUNT(*) AS total_count FROM (SELECT 1"
        + from_at
        + joins
        + _WHERE_AT
        + _WHERE_OPEN
        + where
        + _CONDITIONS
        + "\n LIMIT :cap)"
    )


def position_counts(
    sort: str, where: str, theirs: tuple[str, str] | None = None
) -> tuple[str, str, str]:
    """Where one file sits, counted rather than ranked: whether `:position_of` is in the set, and
    how many rows come after it and before it under the page's own continuation (`:after_key`,
    `:after_id`), each counted no further than `:cap`, so its place is read from the nearer end.
    Each a count off the page's seams: no window over every file, and the rows either side are
    read on the order's own index where it has one. `sort` may be a rest order (`seek_sides`).
    `theirs` is the drive and order of a viewer's own keys (`asset_orders.their_order`): both
    sides are then counted over their own files alone."""
    sides = seek_sides(sort if theirs is None else theirs[1])
    after, before = (where + _SEEK_OPEN + side + _SEEK_CLOSE for side in sides)
    # Off the order's own index, from the file on: the verdict walked first would be every file.
    drive = DRIVE_LIBRARY if sort in _INDEX_ORDERED or sort in _ID_ORDERED else None
    if theirs is not None:
        drive = theirs[0]
    return (
        member_count_query(where),
        _capped_count_query(after, drive),
        _capped_count_query(before, drive),
    )


def library_before_query(sort: str, *, before: bool = True) -> str:
    """How many of the library's files come before one under `sort` (after it, `before` False),
    every file, counting no further than `:cap` off the order's own index alone, which walks that
    side's files whatever the filter keeps, so this says which side is the shorter walk. An order
    no index walks, the shuffle, is refused: its place is counted in memory."""
    if sort in _ID_ORDERED:
        at = "\n  FROM assets a"
    elif sort in _INDEX_ORDERED:
        at = "\n  FROM assets a INDEXED BY " + ORDER_INDEXES[sort]
    else:
        raise ValueError(f"{sort!r} is not walked on an index")
    side = seek_sides(sort)[1 if before else 0]
    return (
        "SELECT COUNT(*) AS total_count FROM (SELECT 1"  # noqa: S608 (the module's own fragments)
        + at
        + "\n WHERE "
        + side
        + " LIMIT :cap)"
    )


#: How many files the library holds: a viewer with a verdict on each sees every one of them.
LIBRARY_FILES = "SELECT COUNT(*) AS files FROM assets"

#: Row numbers come back as one text, numbers parted by commas, so a wall of a million files is
#: one value and not a million rows (`row_numbers`).
_ROWS = "group_concat(a.rowid) AS row_numbers"

#: Every file's row number, for a wall of every file.
LIBRARY_ROWS = "SELECT " + _ROWS + " FROM assets a"  # noqa: S608 (the module's own fragments)

#: The row numbers of the files this viewer's vault holds, which a shut vault leaves off that wall.
CONCEALED_ROWS = (
    "SELECT " + _ROWS + " FROM viewer_assets v"  # noqa: S608 (the module's own fragments)
    " CROSS JOIN assets a ON a.id = v.asset_id WHERE v.user_id = :viewer AND v.concealed = 1"
)


def rows_query(where: str, drive: str) -> str:
    """The row numbers of every file this viewer may see through the filter, from the page's own
    seams (`assets_count_query`), walked from `drive`."""
    from_at, joins = _DRIVES[drive]
    return (
        _CTES
        + "\nSELECT "
        + _ROWS
        + from_at
        + joins
        + _WHERE_AT
        + _WHERE_OPEN
        + where
        + _CONDITIONS
    )


#: Every file a viewer is shown, their ids as one text (`_ROWS`), for a wall nothing narrows.
THEIR_IDS = (
    "SELECT group_concat(v.asset_id) AS ids FROM viewer_assets v"
    " WHERE v.user_id = :viewer AND (:reveal = 1 OR v.concealed = 0)"
)


def their_ids_query(where: str, *, theirs: bool) -> str:
    """The ids of every file a viewer may see through the filter, as one text, and their bytes as
    a total counts them, from the rows `assets_count_query` counts."""
    return (
        _CTES
        + "\nSELECT group_concat(a.id) AS ids,"
        + " COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0"
        + " THEN a.size_bytes END), 0) AS total_bytes"
        + _counted_rows(where, None, theirs=theirs)
    )


#: The rows of the files in `:listed_ids`, each read by its key under every rule of a page, in no
#: order.
LISTED_ROWS = (
    _CTES
    + _COLUMNS_AT
    + _COLUMNS.replace(_TOTAL_COLUMN, "")
    + "\n  FROM json_each(:listed_ids) listed\n  CROSS JOIN assets a ON a.id = listed.value"
    + _DRIVES[DRIVE_LIBRARY][1]
    + _WHERE_AT
    + _WHERE_OPEN
    + "1"
    + _CONDITIONS
    + "\n"
)


def sorted_drive(permitted: int, library: int) -> str:
    """Which side a read of every file a wall keeps walks first, where no index holds its order:
    each walk reads every row of the side it starts from, so the viewer's verdicts wherever they
    see under a quarter of the library; else the library, where a filter's members lead."""
    return DRIVE_VERDICT if permitted * 4 < library else DRIVE_LIBRARY


def concealed_side_query(sort: str, *, before: bool) -> str:
    """How many of the files this viewer's vault holds come before one under `sort` (after it,
    `before` False): the vault's own rows, each file's key read beside it."""
    return (
        "SELECT COUNT(*) AS total_count FROM viewer_assets v"  # noqa: S608 (the module's fragments)
        "\n  CROSS JOIN assets a ON a.id = v.asset_id"
        "\n WHERE v.user_id = :viewer AND v.concealed = 1 AND ("
        + seek_sides(sort)[1 if before else 0]
        + ")"
    )


#: The Edited sort's edited files before one, off their moments' index (`_DRIVES`): its key,
#: then the file's own order, as `_ORDER_TAILS` sorts them.
_EDITED_BEFORE = (
    "(e.edited_at, a.added_at, a.id) > (:edited_key, :after_key, :after_id)"
    " AND e.edited_at >= :edited_key"
)


#: Every edited file before one under the Edited sort, off the moments' index and no verdict: the
#: later moments counted on the index alone, then the file's own moment's ties in its order.
EDITED_LIBRARY_BEFORE = (
    "SELECT (SELECT COUNT(*) FROM asset_edits e WHERE e.edited_at > :edited_key)"
    " + (SELECT COUNT(*) FROM asset_edits e CROSS JOIN assets a ON a.id = e.asset_id"
    " WHERE e.edited_at = :edited_key AND (a.added_at, a.id) > (:after_key, :after_id))"
    " AS total_count"
)

#: The edited files before one that this viewer's vault holds (`EDITED_LIBRARY_BEFORE`).
EDITED_CONCEALED_BEFORE = (
    "SELECT COUNT(*) AS total_count FROM viewer_assets v"  # noqa: S608 (the module's fragments)
    " CROSS JOIN asset_edits e ON e.asset_id = v.asset_id"
    " CROSS JOIN assets a ON a.id = v.asset_id"
    " WHERE v.user_id = :viewer AND v.concealed = 1 AND " + _EDITED_BEFORE
)


def edited_before_query(where: str, theirs: str | None = None) -> str:
    """How many of the edited files `where` keeps come before one under the Edited sort: a count
    off their moments' index from the newest to the file's own, never the window it ranks with.
    `theirs` is the drive of a viewer's own keys, whose edited files alone are then counted."""
    if theirs is not None:
        return assets_count_query(where + _SEEK_OPEN + _kept(_EDITED_BEFORE) + _SEEK_CLOSE, theirs)
    return assets_count_query(where + _SEEK_OPEN + _EDITED_BEFORE + _SEEK_CLOSE, "edits:edited")
