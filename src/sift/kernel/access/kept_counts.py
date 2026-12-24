# SPDX-License-Identifier: AGPL-3.0-or-later
"""The counts kept for each reader, as a statement reads from them.

Every read takes its table from `kept_counts`, never by name: a count read past it could say how
much is in Hidden. Only the modules keeping the counts name the tables."""

from __future__ import annotations

from enum import Enum, auto
from typing import Final, NamedTuple

from sift.kernel.access.sites import SITE_REACH
from sift.kernel.access.visibility_owed_places import PLACES_OWED
from sift.kernel.db_two_texts import read_before, two_texts
from sift.kernel.sql_splice import splice

#: How many files, how large they are and how long they run, each beside its share in Hidden.
FILES: Final = ("permitted", "concealed")
BYTES: Final = ("permitted_bytes", "concealed_bytes")
LENGTHS: Final = ("permitted_ms", "concealed_ms")


#: The table with a row for each reader still owed a loss.
_OWING: Final = "visibility_owing"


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


#: How far each table is from its rows for a reader still owed a loss (`visibility_due`), by what
#: names its row.
_OF_WALL: Final = (
    "(SELECT l.user_id AS user_id,"
    " SUM((c.permitted + l.permitted > 0) - (c.permitted > 0)) AS permitted,"
    " SUM((c.permitted + l.permitted > c.concealed + l.concealed)"
    " - (c.permitted > c.concealed)) AS shown"
    " FROM (<<DUE>>) l"
    " CROSS JOIN viewer_entity_counts c"
    " ON c.user_id = l.user_id AND c.kind = '<<KIND>>' AND c.object_id = l.object_id"
    " GROUP BY l.user_id)"
)
# How many partners each side of a pair gains or loses: the pairs that reach nothing, or leave it.
_OF_PARTNERS: Final = " UNION ALL ".join(
    f"SELECT l.user_id AS user_id, l.kind_{one} AS kind, l.id_{one} AS object_id,"  # noqa: S608
    f" l.kind_{other} AS partner_kind, (c.permitted + l.permitted > 0) - (c.permitted > 0)"
    " AS permitted, (c.permitted + l.permitted > c.concealed + l.concealed)"
    " - (c.permitted > c.concealed) AS shown FROM (SELECT user_id, kind_a, id_a, kind_b, id_b,"
    " SUM(permitted) AS permitted, SUM(concealed) AS concealed"
    f" FROM visibility_due_of_pairs<<ASKED_{one}>> GROUP BY user_id, kind_a, id_a, kind_b, id_b) l"
    " CROSS JOIN viewer_pair_counts c ON c.user_id = l.user_id"
    " AND c.kind_a = l.kind_a AND c.id_a = l.id_a AND c.kind_b = l.kind_b AND c.id_b = l.id_b"
    for one, other in ("ab", "ba")
)
# How many partners a card loses: its pairs that reach nothing, or leave it.
_OF_CARDS: Final = (
    "SELECT l.id AS id, l.kind AS kind, (c.permitted + l.permitted > 0) - (c.permitted > 0)"
    " AS permitted, (c.permitted + l.permitted > c.concealed + l.concealed)"
    " - (c.permitted > c.concealed) AS shown FROM owed_cards l CROSS JOIN viewer_pair_counts c"
    " ON c.user_id = :viewer AND c.kind_<<CARD>> = :kind AND c.id_<<CARD>> = l.id"
    " AND c.kind_<<OTHER>> = l.kind AND c.id_<<OTHER>> = l.partner"
)
#: The numbers no loss is subtracted from: a folder's newest file is walked for again.
_NOT_SUMMED: Final = frozenset({"newest", "newest_shown"})


#: A read of the counts, whatever it reads, as a statement holds it.
KEPT_READ: Final = r"@<(?:(?!@<).)*?@>"


def _due(of: CountsOf, reader: str | None, key: dict[str, str]) -> tuple[str, frozenset[str]]:
    """What is owed of these counts, and the key it is still joined on: a kind the statement names
    is read by itself."""
    named = _named(key.get("kind"))
    if of is CountsOf.WALL:
        if named is None:
            raise RuntimeError("a wall's total is read for the kind the statement names")
        due = _due_of_kind(named, reader)
        return _OF_WALL.replace("<<KIND>>", named).replace("<<DUE>>", due), frozenset()
    if of is CountsOf.PARTNERS:
        both = _OF_PARTNERS
        for side in "ab":
            held = _asked({"user_id": reader, f"kind_{side}": key.get("kind")})
            both = both.replace(f"<<ASKED_{side}>>", held)
        return f"({both})", _TABLES[of].key
    if of is CountsOf.THING and named is not None:
        return "visibility_due_" + named, frozenset({"object_id"})
    if of is CountsOf.THING:
        kind = key.get("kind")
        among = "named" if kind is None else "any" if _bound(kind) else "things"
        return "visibility_due_of_" + among, _TABLES[of].key
    if of is CountsOf.PAIR:
        with_kind = _named(key.get("kind_a")) or _named(key.get("kind_b"))
        if with_kind is None:
            raise RuntimeError("a pair is read for a kind the statement names")
        return "visibility_due_pairs_with_" + with_kind, _TABLES[of].key
    return "visibility_due_library", _TABLES[of].key


def _due_of_kind(kind: str, reader: str | None) -> str:
    """What is owed of each thing of a kind, a row each. For a reader the statement binds by name it
    is read before the statement, once however many counts of the kind that has."""
    numbers: tuple[str, ...] = (*FILES, *BYTES, *LENGTHS)
    summed = ", ".join(f"SUM({one}) AS {one}" for one in numbers)
    due = f"SELECT user_id, object_id, {summed} FROM visibility_due_{kind}"  # noqa: S608
    grouped = f"{due}{_asked({'user_id': reader})} GROUP BY user_id, object_id"
    if kind == "place" and reader == ":viewer":
        # No sizes are kept of a folder's name.
        numbers, grouped = FILES, PLACES_OWED
    if not _is_named(reader):
        return grouped
    read = read_before(
        f"owed_{kind}",
        f"SELECT json_group_array(json_array(object_id, {', '.join(numbers)})) FROM ({grouped})",  # noqa: S608
    )
    each = "".join(
        f", json_extract(value, '$[{at}]') AS {one}" for at, one in enumerate(numbers, 1)
    )
    # The LIMIT and the CAST are for the engine: a list of its own, and one it can index by the thing.
    # Without either it walks the whole list again for every row beside it.
    return (
        f"SELECT {reader} AS user_id, CAST(json_extract(value, '$[0]') AS TEXT) AS object_id{each}"  # noqa: S608
        f" FROM json_each({read}) LIMIT -1"
    )


def _is_named(reader: str | None) -> bool:
    return reader is not None and reader.startswith(":")


def _asked(held: dict[str, str | None]) -> str:
    """The conditions a subquery can hold itself to, where the engine takes none in for it."""
    asked = " AND ".join(f"{name} = {sql}" for name, sql in held.items() if _bound(sql))
    return f" WHERE {asked}" if asked else ""


def _named(kind: str | None) -> str | None:
    """The kind a statement names outright, or the mark standing for one."""
    return kind[1:-1] if kind is not None and kind[:1] == kind[-1:] == "'" else None


def _bound(sql: str | None) -> bool:
    """Whether the statement binds this, so that a subquery reads it once for every row."""
    return sql is not None and sql[:1] in {":", "?"}


def kept_counts(
    of: CountsOf,
    *measures: str,
    reader: str | None,
    card: str | None = None,
    **key: str,
) -> str:
    """What a statement writes after FROM or JOIN to read these counts; its alias follows.

    `measures` are the numbers it reads. `reader` and `key` are the SQL its own conditions hold
    `user_id` and the row's key to, as a subquery standing there could read it. A `?` or a column of
    a table joined beside this one is not: it is left out, and `reader` is then None.

    While nobody is owed a loss this is the table's name, and while anyone is, a subquery that takes
    it off, a row left with no file no row (`db_two_texts`). A thing whose `kind` is left out is any
    of those with a page but a folder.

    `card` is the side of a pair (`a` or `b`) that is one of the cards a page draws, or `""` for how
    many partners a card has, in a statement that opens with `owed_to_cards`: what is owed is then
    read from there."""
    if card is not None:
        return two_texts(_OWING, _TABLES[of].name, _less_owed_to_cards(of, card), reader)
    owed = _less_owed(of, *measures, reader=reader, **key)
    return two_texts(_OWING, _TABLES[of].name, owed, reader)


def _less_owed(of: CountsOf, *measures: str, reader: str | None, **key: str) -> str:
    """The counts with what the pages still owe taken off, as a subquery."""
    table = _TABLES[of]
    unknown = {*measures} - table.measures | {*key} - table.key
    if unknown:
        raise RuntimeError(f"{of.name} keeps no {', '.join(sorted(unknown))}")
    if "?" in (reader, *key.values()):
        raise RuntimeError("a `?` is bound where the statement writes it, once")
    due, joined = _due(of, reader, key)
    kind = _named(key.get("kind"))
    same = ["l.user_id = c.user_id"]
    if of is CountsOf.THING and kind is not None and not _bound(key.get("object_id")):
        due = f"({_due_of_kind(kind, reader)})"
        if _is_named(reader):
            # Held once, or the engine finds each row by its one reader.
            same = [f"c.user_id = {reader}"]
    else:
        held = {"user_id": reader} | {name: key[name] for name in sorted(joined & key.keys())}
        due += _asked(held)
        grouped = ", ".join(("user_id", *sorted(joined)))
        summed = ", ".join(
            f"SUM({one}) AS {one}" for one in sorted({"permitted", *measures} - _NOT_SUMMED)
        )
        due = f"(SELECT {grouped}, {summed} FROM {due} GROUP BY {grouped})"  # noqa: S608
    on = " AND ".join([*same, *(f"l.{name} = c.{name}" for name in sorted(joined))])
    numbers = [
        f"c.{one}" if one in _NOT_SUMMED else f"c.{one} + COALESCE(l.{one}, 0) AS {one}"
        for one in measures
    ]
    columns = ", ".join([f"c.{name}" for name in ("user_id", *sorted(table.key))] + numbers)
    there = " WHERE c.permitted + COALESCE(l.permitted, 0) > 0"
    owed = f"(SELECT {columns} FROM {table.name} c LEFT JOIN {due} l ON {on}"  # noqa: S608
    return owed + ")" if of in {CountsOf.LIBRARY, CountsOf.WALL} else owed + there + ")"


#: What the cards of a page (`:ids`, of `:kind`) are owed, by card, partner and its kind. Read
#: before the statement: it names this for every cell.
_OWED_CARDS: Final = "owed_cards"


def owed_to_cards(pairs: str) -> str:
    """What a statement counting the pairs of a page's cards writes first in its WITH;
    `pairs` reads what they are owed (`visibility_owed_cards`)."""
    each = ", ".join(
        [f"CAST(json_extract(value, '$[{at}]') AS TEXT)" for at in range(3)]
        + [f"json_extract(value, '$[{at}]')" for at in (3, 4)]
    )
    read = read_before(_OWED_CARDS, pairs)
    return two_texts(
        _OWING,
        "",
        f"\n{_OWED_CARDS}(id, kind, partner, permitted, concealed) AS MATERIALIZED"  # noqa: S608
        f" (SELECT {each} FROM json_each({read})),",
        ":viewer",
    )


def _less_owed_to_cards(of: CountsOf, card: str | None) -> str:
    """The pairs of a page's cards, or how many partners each has, with what is owed taken off."""
    if of is CountsOf.PAIR:
        other = "b" if card == "a" else "a"
        return (
            "(SELECT c.user_id, c.kind_a, c.id_a, c.kind_b, c.id_b,"  # noqa: S608
            " c.permitted + COALESCE(l.permitted, 0) AS permitted,"
            " c.concealed + COALESCE(l.concealed, 0) AS concealed"
            f" FROM viewer_pair_counts c LEFT JOIN {_OWED_CARDS} l"
            f" ON l.id = c.id_{card} AND l.kind = c.kind_{other} AND l.partner = c.id_{other}"
            " WHERE c.permitted + COALESCE(l.permitted, 0) > 0)"
        )
    gone = " UNION ALL ".join(
        _OF_CARDS.replace("<<CARD>>", one).replace("<<OTHER>>", other)
        for one, other in ("ab", "ba")
    )
    return (
        "(SELECT c.user_id, c.kind, c.object_id, c.partner_kind,"  # noqa: S608
        " c.permitted + COALESCE(l.permitted, 0) AS permitted,"
        " c.shown + COALESCE(l.shown, 0) AS shown FROM viewer_partner_counts c LEFT JOIN"
        " (SELECT id, kind, SUM(permitted) AS permitted, SUM(shown) AS shown"
        f" FROM ({gone}) GROUP BY id, kind) l ON l.id = c.object_id AND l.kind = c.partner_kind"
        " WHERE c.permitted + COALESCE(l.permitted, 0) > 0)"
    )


def kept_from_counts(table: str, made: str, *measures: str, reader: str, **key: str) -> str:
    """What a statement writes to read `table`, which triggers keep from the counts of things: while
    anyone is owed a loss, `made` from those counts as they are read (`{{KEPT}}`) in its place."""
    counts = _less_owed(CountsOf.THING, *measures, reader=reader, **key)
    return two_texts(_OWING, table, splice(made, KEPT=counts), reader)


#: Where the files of a thing with a page are listed: a table, and its column naming the thing.
FILED: Final = {
    "tag": ("asset_tags", "tag_id"),
    "person": ("asset_people", "person_id"),
    "collection": ("collection_items", "collection_id"),
    "photo_set": ("photo_set_items", "photo_set_id"),
    "song": ("song_files", "song_id"),
    "username": ("asset_usernames", "username_id"),
    "site": (
        "(" + SITE_REACH + ") reach CROSS JOIN usernames ac ON ac.site_id = reach.site_id"
        " CROSS JOIN asset_usernames aa ON aa.username_id = ac.id",
        "reach.ancestor_id",
    ),
    "folder": (
        "folder_ancestry an CROSS JOIN asset_locations al ON al.folder_id = an.folder_id",
        "an.ancestor_id",
    ),
}
#: The first of a thing's files that is the reader's at all, or that is outside their Hidden.
_ANY_FILE: Final = (
    "EXISTS (SELECT 1 FROM (SELECT asset_id FROM {{FILED}} WHERE {{COLUMN}} = c.object_id) m"
    " CROSS JOIN viewer_assets v ON v.user_id = c.user_id AND v.asset_id = m.asset_id{{SHOWN}})"
)


def only_in_hidden(*, reader: str, kind: str | None = None, object_id: str | None = None) -> str:
    """What a statement writes in place of `kept_counts` to ask only whether every file a thing has
    is in Hidden (`permitted <= concealed`), never how many it has.

    While anyone is owed a loss these are the things that hold, each with 1 for both numbers, read
    from the files themselves and stopping at the first one shown: what is owed is not summed. A
    kind named outright is read once, however many rows ask."""
    named = _named(kind)
    asked = [f"c.user_id = {reader}", "c.permitted > 0"]
    if named is not None:
        asked += [f"c.kind = '{named}'", f"NOT {_any_file(named, shown=True)}"]
        asked.append(_any_file(named))
    else:
        asked += [
            f"c.kind IN ({', '.join(f"'{one}'" for one in FILED)})",
            f"c.kind = {kind}" if kind is not None else "",
            f"c.object_id = {object_id}" if object_id is not None else "",
            f"NOT CASE c.kind {_each_kind(shown=True)} END",
            f"CASE c.kind {_each_kind()} END",
        ]
    held = " AND ".join(one for one in asked if one)
    columns = "c.user_id, c.kind, c.object_id, 1 AS permitted, 1 AS concealed"
    owed = f"SELECT {columns} FROM viewer_entity_counts c WHERE {held}"  # noqa: S608
    if named is not None:
        owed = f"WITH held AS MATERIALIZED ({owed}) SELECT * FROM held"  # noqa: S608
    return two_texts(_OWING, _TABLES[CountsOf.THING].name, f"({owed})", reader)


#: The kinds an act names that Hidden can hold whole; a folder is held by its own rule.
SAID: Final = ("person", "tag", "collection", "site", "photo_set", "song")
#: The same, as a statement lists them.
SAID_LISTED: Final = ", ".join(f"'{kind}'" for kind in SAID)


def said_in_hidden() -> str:
    """`only_in_hidden` for what acts name (`SAID`), by `:viewer` while `:reveal` is 0: read once before the
    statement, however many of its parts ask. While nobody is owed it holds the other kinds too."""
    held = " UNION ALL ".join(
        "SELECT c.kind, c.object_id FROM viewer_entity_counts c"  # noqa: S608
        f" WHERE :reveal = 0 AND c.user_id = :viewer AND c.permitted > 0 AND c.kind = '{one}'"
        f" AND NOT {_any_file(one, shown=True)} AND {_any_file(one)}"
        for one in SAID
    )
    listed = f"SELECT json_group_array(json_array(kind, object_id)) FROM ({held})"  # noqa: S608
    owed = (
        "(SELECT :viewer AS user_id, json_extract(value, '$[0]') AS kind,"  # noqa: S608
        " json_extract(value, '$[1]') AS object_id, 1 AS permitted, 1 AS concealed"
        f" FROM json_each({read_before('said_in_hidden', listed)}))"
    )
    return two_texts(_OWING, _TABLES[CountsOf.THING].name, owed, ":viewer")


def any_shown(kind: str, *, reader: str) -> str:
    """What a statement writes in place of `kept_counts` to ask of single things of one kind, each
    named by its `object_id`, only whether they have a file and one outside Hidden (`permitted > 0`,
    `permitted > concealed`): while the reader is owed a loss, two walks to the first such file."""
    owed = (
        "(SELECT c.user_id, c.kind, c.object_id, 1 AS permitted,"  # noqa: S608
        f" NOT {_any_file(kind, shown=True)} AS concealed FROM viewer_entity_counts c"
        f" WHERE c.kind = '{kind}' AND c.permitted > 0 AND {_any_file(kind)})"
    )
    return two_texts(_OWING, _TABLES[CountsOf.THING].name, owed, reader)


def with_a_file(reader: str | None = None) -> str:
    """What a statement writes in place of `kept_counts` to ask only which things with a page have a
    file for its reader (`permitted > 0`), never how many. It holds itself to `reader` and to the
    things it asks about: while anyone is owed a loss each is a walk to the first file still
    theirs."""
    kinds = ", ".join(f"'{kind}'" for kind in FILED)
    owed = (
        "(SELECT c.user_id, c.kind, c.object_id, 1 AS permitted"  # noqa: S608
        f" FROM viewer_entity_counts c WHERE c.permitted > 0 AND c.kind IN ({kinds})"
        f" AND CASE c.kind {_each_kind()} END)"
    )
    return two_texts(_OWING, _TABLES[CountsOf.THING].name, owed, reader)


def with_any_file_now(things: str, *, reader: str, kind: str) -> str:
    """What a statement writes in place of `kept_counts` to ask which `things`, a list it binds, all
    of one `kind` it binds, have a file for its reader (`permitted > 0`). While anyone is owed a
    loss, a reader who is has each thing walked to the first file still theirs, and any other their
    count read: what is owed is not summed."""
    walked = " ".join(f"WHEN '{one}' THEN {_any_file(one)}" for one in (*FILED, _ONE_FILE))
    counted = (
        "EXISTS (SELECT 1 FROM viewer_entity_counts k WHERE k.user_id = c.user_id"  # noqa: S608
        f" AND k.kind = {kind} AND k.object_id = c.object_id AND k.permitted > 0)"
    )
    owed = (
        f"(SELECT c.user_id, {kind} AS kind, c.object_id, 1 AS permitted"  # noqa: S608
        f" FROM (SELECT {reader} AS user_id, value AS object_id FROM json_each({things})) c"
        f" WHERE CASE WHEN EXISTS (SELECT 1 FROM {_OWING} g WHERE g.user_id = c.user_id)"
        f" THEN CASE {kind} {walked} ELSE {counted} END ELSE {counted} END)"
    )
    return two_texts(_OWING, _TABLES[CountsOf.THING].name, owed, reader)


#: The kind whose things are each a mark on one file, with no list of files to walk.
_ONE_FILE: Final = "loop"


def _any_file(kind: str, *, shown: bool = False) -> str:
    filed, column = ("loops", "id") if kind == _ONE_FILE else FILED[kind]
    only = " AND v.concealed = 0" if shown else ""
    return splice(_ANY_FILE, FILED=filed, COLUMN=column, SHOWN=only)


def _each_kind(*, shown: bool = False) -> str:
    return " ".join(f"WHEN '{kind}' THEN {_any_file(kind, shown=shown)}" for kind in FILED)
