# SPDX-License-Identifier: AGPL-3.0-or-later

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

_PROBE_COST = 5


def walks_positions(total: int, need: int, bits: int) -> bool:
    return need * _PROBE_COST << bits < total * total


_ROWS_A_PROBE = 40


def starts_in_memory(total: int, need: int, bits: int) -> bool:
    return need * _ROWS_A_PROBE << bits > total * total


_AFTER_POSITION = "(" + _shuffle_key(":after_key") + ") + 1"

SHUFFLED_AT = "shuffled_at"


def _shown_at(position: str, where: str) -> str:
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


_STARTED_AT = ":shuffle_start"


def shuffled_query(where: str, *, continued: bool = False, started: bool = False) -> str:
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
    return sorted(rows, key=lambda row: int(row[SHUFFLED_AT]))


_MEMBER_WHERE_AT = "\n WHERE a.id = :position_of"


def member_count_query(where: str) -> str:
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
    sides = seek_sides(sort if theirs is None else theirs[1])
    after, before = (where + _SEEK_OPEN + side + _SEEK_CLOSE for side in sides)
    drive = DRIVE_LIBRARY if sort in _INDEX_ORDERED or sort in _ID_ORDERED else None
    if theirs is not None:
        drive = theirs[0]
    return (
        member_count_query(where),
        _capped_count_query(after, drive),
        _capped_count_query(before, drive),
    )


def library_before_query(sort: str, *, before: bool = True) -> str:
    if sort in _ID_ORDERED:
        at = "\n  FROM assets a"
    elif sort in _INDEX_ORDERED:
        at = "\n  FROM assets a INDEXED BY " + ORDER_INDEXES[sort]
    else:
        raise ValueError(f"{sort!r} is not walked on an index")
    side = seek_sides(sort)[1 if before else 0]
    return (
        "SELECT COUNT(*) AS total_count FROM (SELECT 1"  # noqa: S608
        + at
        + "\n WHERE "
        + side
        + " LIMIT :cap)"
    )


LIBRARY_FILES = "SELECT COUNT(*) AS files FROM assets"

_ROWS = "group_concat(a.rowid) AS row_numbers"

LIBRARY_ROWS = "SELECT " + _ROWS + " FROM assets a"  # noqa: S608

CONCEALED_ROWS = (
    "SELECT " + _ROWS + " FROM viewer_assets v"  # noqa: S608
    " CROSS JOIN assets a ON a.id = v.asset_id WHERE v.user_id = :viewer AND v.concealed = 1"
)


def rows_query(where: str, drive: str) -> str:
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


THEIR_IDS = (
    "SELECT group_concat(v.asset_id) AS ids FROM viewer_assets v"
    " WHERE v.user_id = :viewer AND (:reveal = 1 OR v.concealed = 0)"
)


def their_ids_query(where: str, *, theirs: bool) -> str:
    return (
        _CTES
        + "\nSELECT group_concat(a.id) AS ids,"
        + " COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0"
        + " THEN a.size_bytes END), 0) AS total_bytes"
        + _counted_rows(where, None, theirs=theirs)
    )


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
    return DRIVE_VERDICT if permitted * 4 < library else DRIVE_LIBRARY


def concealed_side_query(sort: str, *, before: bool) -> str:
    return (
        "SELECT COUNT(*) AS total_count FROM viewer_assets v"  # noqa: S608
        "\n  CROSS JOIN assets a ON a.id = v.asset_id"
        "\n WHERE v.user_id = :viewer AND v.concealed = 1 AND ("
        + seek_sides(sort)[1 if before else 0]
        + ")"
    )


_EDITED_BEFORE = (
    "(e.edited_at, a.added_at, a.id) > (:edited_key, :after_key, :after_id)"
    " AND e.edited_at >= :edited_key"
)


EDITED_LIBRARY_BEFORE = (
    "SELECT (SELECT COUNT(*) FROM asset_edits e WHERE e.edited_at > :edited_key)"
    " + (SELECT COUNT(*) FROM asset_edits e CROSS JOIN assets a ON a.id = e.asset_id"
    " WHERE e.edited_at = :edited_key AND (a.added_at, a.id) > (:after_key, :after_id))"
    " AS total_count"
)

EDITED_CONCEALED_BEFORE = (
    "SELECT COUNT(*) AS total_count FROM viewer_assets v"  # noqa: S608
    " CROSS JOIN asset_edits e ON e.asset_id = v.asset_id"
    " CROSS JOIN assets a ON a.id = v.asset_id"
    " WHERE v.user_id = :viewer AND v.concealed = 1 AND " + _EDITED_BEFORE
)


def edited_before_query(where: str, theirs: str | None = None) -> str:
    if theirs is not None:
        return assets_count_query(where + _SEEK_OPEN + _kept(_EDITED_BEFORE) + _SEEK_CLOSE, theirs)
    return assets_count_query(where + _SEEK_OPEN + _EDITED_BEFORE + _SEEK_CLOSE, "edits:edited")
