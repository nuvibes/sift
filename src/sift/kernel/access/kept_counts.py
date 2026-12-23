# SPDX-License-Identifier: AGPL-3.0-or-later
"""The counts kept for each reader, as a statement reads from them.

Every read takes its table from `kept_counts`, never by name: a count read past it could say how
much is in Hidden. Only the modules keeping the counts name the tables."""

from __future__ import annotations

from enum import Enum, auto
from typing import Final, NamedTuple

#: How many files, how large they are and how long they run, each beside its share in Hidden.
FILES: Final = ("permitted", "concealed")
BYTES: Final = ("permitted_bytes", "concealed_bytes")
LENGTHS: Final = ("permitted_ms", "concealed_ms")


class CountsOf(Enum):
    """What is counted for a reader: all their files, the files of one thing, the things of one
    kind, the files two things share, and the things of one kind sharing a file with a thing."""

    LIBRARY = auto()
    THING = auto()
    WALL = auto()
    PAIR = auto()
    PARTNERS = auto()


class _Table(NamedTuple):
    name: str
    #: What names a row beside its `user_id`: always readable.
    key: frozenset[str]
    measures: frozenset[str]


_TABLES: Final = {
    CountsOf.LIBRARY: _Table("viewer_stats", frozenset(), frozenset({*FILES, *BYTES})),
    CountsOf.THING: _Table(
        "viewer_entity_counts",
        frozenset({"kind", "object_id"}),
        frozenset({*FILES, *BYTES, *LENGTHS, "newest", "newest_shown"}),
    ),
    CountsOf.WALL: _Table(
        "viewer_wall_totals", frozenset({"kind"}), frozenset({"permitted", "shown"})
    ),
    CountsOf.PAIR: _Table(
        "viewer_pair_counts", frozenset({"kind_a", "id_a", "kind_b", "id_b"}), frozenset(FILES)
    ),
    CountsOf.PARTNERS: _Table(
        "viewer_partner_counts",
        frozenset({"kind", "object_id", "partner_kind"}),
        frozenset({"permitted", "shown"}),
    ),
}


def kept_counts(of: CountsOf, *measures: str, reader: str | None, **key: str) -> str:
    """What a statement writes after FROM or JOIN to read these counts; its alias follows.

    `measures` are the numbers it reads. `reader` and `key` are the SQL its own conditions hold
    `user_id` and the row's key to, as a subquery standing there could read it. A `?` or a column of
    a table joined beside this one is not: it is left out, and `reader` is then None."""
    table = _TABLES[of]
    unknown = {*measures} - table.measures | {*key} - table.key
    if unknown:
        raise RuntimeError(f"{of.name} keeps no {', '.join(sorted(unknown))}")
    if "?" in (reader, *key.values()):
        raise RuntimeError("a `?` is bound where the statement writes it, once")
    return table.name
