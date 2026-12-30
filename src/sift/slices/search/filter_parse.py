# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading what somebody typed into a query, and writing a query back out as the words it came from."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from sift.kernel.access import (
    MEDIA_TYPES,
    FolderDepth,
)
from sift.kernel.access.filing_address import FILING_PARAMETERS, Filing
from sift.kernel.wire import PastThe
from sift.slices.search.filter_fields import (
    ALIASES,
    IMPOSSIBLE,
    MAX_DEPTH,
    MAX_TERMS,
    MAX_VALUE,
    PRESENCE_FIELDS,
    Field,
    Group,
    Negated,
    Node,
    Op,
    Presence,
    Problem,
    Query,
    Term,
    _leaves,
    group,
)


class _TooMany(Exception):
    """More filters than one search may carry. Never escapes this module."""


def _bounded(op: Op, parts: tuple[Node, ...], *, own: int = 0) -> Node:
    """A group, unless it has more parts than a request may carry beside the page's own."""
    if len(parts) > MAX_TERMS + own:
        raise _TooMany
    return group(op, parts)


def _depth(node: Node) -> int:
    if isinstance(node, Term | Presence):
        return 1
    if isinstance(node, Negated):
        return 1 + _depth(node.part)
    return 1 + max((_depth(part) for part in node.parts), default=0)


def filters_in(query: Query) -> int:
    """How many filters a query carries, as `MAX_TERMS` counts them; one past it when cut off."""
    if query.cut_off:
        return MAX_TERMS + 1
    return len(query.leaves()) - query.own + len(query.filings)


def past_the_most(query: Query) -> tuple[PastThe, int] | None:
    """Which most of a search somebody can write a query is past, and that most; None within them."""
    if filters_in(query) > MAX_TERMS:
        return "filters", MAX_TERMS
    if any(len(leaf.value) > MAX_VALUE for leaf in query.leaves() if isinstance(leaf, Term)):
        return "value", MAX_VALUE
    return None


def over_budget(query: Query) -> bool:
    """Whether a query asks for more than one request may cost."""
    return past_the_most(query) is not None or _depth(query.where) > MAX_DEPTH


# --- the front-ends -------------------------------------------------------------------------


def _scan(text: str) -> list[tuple[int, str]]:
    """Split on whitespace keeping quoted runs together, and say where each piece began."""
    pieces: list[tuple[int, str]] = []
    current: list[str] = []
    quoted = False
    started = False
    begin = 0

    for index, character in enumerate(text):
        if character == '"':
            if not started:
                begin = index
            quoted = not quoted
            started = True
            # The quote is KEPT. A piece has to reach the value splitter with its quoting intact or
            # a quoted comma cannot be told from a bare one: `tags:"a,b"` is one tag and
            # `tags:a,b` is two, and stripping here would make them the same thing. `_unquote` takes
            # them off once the splitting is done.
            current.append(character)
            continue
        if character.isspace() and not quoted:
            if started:
                pieces.append((begin, "".join(current)))
            current = []
            started = False
            continue
        if not started:
            begin = index
        current.append(character)
        started = True

    if started:
        pieces.append((begin, "".join(current)))
    return pieces


def _unquote(piece: str) -> str:
    """A piece with its quoting removed, which is what everything downstream reads."""
    return "".join(_unquoted(piece, split=None))


def _unquoted(raw: str, *, split: str | None) -> list[str]:
    """The pieces of `raw` between unquoted `split` characters, quotes removed.

    Inside quotes a doubled quote is one literal quote, the escape `quoted` writes. Between the two
    quotes of a pair there is nothing, so every splitter that only toggles on quotes still splits
    exactly where this does.
    """
    pieces: list[str] = []
    current: list[str] = []
    inside = False
    index = 0
    while index < len(raw):
        character = raw[index]
        if character == '"' and inside and raw[index + 1 : index + 2] == '"':
            current.append('"')
            index += 2
            continue
        if character == '"':
            inside = not inside
        elif character == split and not inside:
            pieces.append("".join(current))
            current = []
        else:
            current.append(character)
        index += 1
    pieces.append("".join(current))
    return pieces


def _as_field(name: str) -> Field | None:
    """The field this name refers to, or None if it refers to none."""
    wanted = name.strip().lower()
    try:
        return Field(wanted)
    except ValueError:
        return ALIASES.get(wanted)


#: The word that joins two filters into "either one". Recognized whatever its case, but ONLY
#: between two filters (see `_connectives`, and the module docstring for why).
_OR = "or"


def _as_filter(piece: str) -> Node | None:
    """The filter this piece writes, or None if it is not one and should be searched for as text."""
    negated = piece.startswith("-")
    body = piece[1:] if negated else piece

    name, colon, value = body.partition(":")
    if not colon:
        # A bare word is a filter only when it is negated and names a dimension that can be asked
        # whether it is there at all. `-tags` is "nothing tagged"; a plain `tags` is a word.
        if not negated:
            return None
        found = _as_field(_unquote(body))
        if found is None or found not in PRESENCE_FIELDS:
            return None
        return Presence(found, False)

    found = _as_field(_unquote(name))
    if found is None:
        return None
    if value.startswith("-") and len(value) > 1:
        # A minus before the value refuses as one before the field does, which is what the named
        # parameter's minus means. In quotes it is part of the value: `in:"-raw"`.
        negated, value = True, value[1:]

    if (
        len(_alternatives(value)) > 1
        and (joined := _listed(found, f"-{value}" if negated else value)) is not None
    ):
        # Either of these, built by the SAME function the named parameters use, with the minus
        # handed to it rather than read off separately. That is what makes `-media:video|gif` and
        # `?media=-video|gif` one query: excluded, both mean "neither of these".
        return joined

    pieces = _values(value)
    if not pieces:
        # A token with nothing after the colon. Kept as a constraint naming nothing, which matches
        # nothing: the compiler refuses it explicitly rather than letting it filter by accident.
        return Negated(Term(found, "")) if negated else Term(found, "")

    parts = tuple(_leaf(found, one) for one in pieces)
    if negated:
        # `-tags:a,b` excludes both, which is "not either of them" rather than "not both of them".
        # The second reading would keep anything carrying only one of the two, which is not what a
        # minus in front of a list looks like it does.
        return group(Op.ALL, tuple(Negated(part) for part in parts))
    # Written side by side, values in a list all apply: `tags:a,b` wants both tags, which is what
    # the modal's comma-separated boxes have always meant.
    return group(Op.ALL, parts)


def _alternatives(raw: str) -> list[str]:
    """One value string, split on pipes, respecting quotes."""
    pieces: list[str] = []
    current: list[str] = []
    quoted = False

    for char in raw:
        if char == '"':
            quoted = not quoted
            current.append(char)
        elif char == "|" and not quoted:
            pieces.append("".join(current))
            current = []
        else:
            current.append(char)
    pieces.append("".join(current))
    return [piece for piece in (one.strip() for one in pieces) if piece]


def _listed(found: Field, value: str) -> Node | None:
    """A parameter's whole value as one node: pipes are choices, commas inside them are demands."""
    if value.startswith("-") and len(value) > 1:
        # The minus belongs to the WHOLE parameter, not to its first piece. `?media=-video|gif` means
        # "neither of these", which is what pressing exclude on a chip carrying two values means; read
        # per-piece it would have said "not video, or gif", which is nearly everything.
        leaves = _flattened(found, value[1:])
        if not leaves:
            return None
        return _bounded(Op.ALL, tuple(Negated(leaf) for leaf in leaves))

    choices = _alternatives(value)
    if len(choices) > 1:
        return _bounded(Op.ANY, tuple(_listed_all(found, one) for one in choices))
    pieces = _values(value)
    if not pieces:
        return None
    # `_bounded` rather than `group`, and it matters: the cap sees every value of every parameter
    # in one flat list, and folding a parameter's values into a node of their own would hide a
    # twenty-thousand-comma value from it: the exact work the cap exists to refuse.
    return _bounded(Op.ALL, tuple(_leaf(found, one) for one in pieces))


def _flattened(found: Field, value: str) -> tuple[Node, ...]:
    """Every value in a parameter as one flat run of leaves, pipes and commas alike."""
    return tuple(
        _leaf(found, piece) for one in _alternatives(value) for piece in (_values(one) or [one])
    )


def _listed_all(found: Field, value: str) -> Node:
    """One alternative: still a comma list, still all of them."""
    pieces = _values(value) or [value]
    return _bounded(Op.ALL, tuple(_leaf(found, one) for one in pieces))


def _leaf(found: Field, value: str) -> Node:
    """One value as a filter: the presence question if it asks one, otherwise the value itself."""
    present = _presence(found, value)
    if present is None:
        return Term(found, value)
    return Presence(found, present)


def parse_tokens(text: str) -> Query:
    """The typed front-end: free text with `field:value` tokens mixed in."""
    try:
        return _tokens(text)
    except _TooMany:
        # The words stand as they were typed, so a screen can show them and take them off.
        return Query(text=text.strip(), where=IMPOSSIBLE, cut_off=True)


def _tokens(text: str) -> Query:
    pieces = _scan(text)
    kinds = _connectives(pieces)

    buckets: list[list[Node]] = []
    words: list[str] = []
    join = False

    for (_, raw), kind in zip(pieces, kinds, strict=True):
        if kind is None:
            words.append(_unquote(raw))
            join = False
            continue
        if kind is _JOIN:
            join = True
            continue
        if join and buckets:
            buckets[-1].append(kind)
        else:
            buckets.append([kind])
        join = False

    clauses = tuple(group(Op.ANY, tuple(bucket)) for bucket in buckets)
    return Query(text=" ".join(words) or None, where=_bounded(Op.ALL, clauses))


#: Marks the piece that joins two filters. A sentinel rather than a string, so it can never be
#: confused with a filter or with a word.
_JOIN = Negated(Term(Field.TAGS, "\x00join"))


def _connectives(pieces: list[tuple[int, str]]) -> list[Node | None]:
    """What each piece is: a filter, the joining word, or free text."""
    read: list[Node | None] = []
    maybe: list[int] = []
    for index, (_, raw) in enumerate(pieces):
        # Read with its quoting intact, both here and in `_as_filter`. A quoted `"or"` is the word
        # somebody meant literally, not the connective, and a value has to reach the comma
        # splitter still quoted or `tags:"a,b"` (one tag) cannot be told from `tags:a,b` (two).
        if raw.strip().lower() == _OR:
            read.append(None)
            maybe.append(index)
            continue
        read.append(_as_filter(raw))

    for index in maybe:
        before = read[index - 1] if index > 0 else None
        after = read[index + 1] if index + 1 < len(read) else None
        # Not `is not None` on the neighbours alone: another `or` reads as None here too, and
        # `tags:a or or tags:b` is a query with a stray word in it rather than two connectives.
        if before is not None and after is not None and index + 1 not in maybe:
            read[index] = _JOIN

    return read


def quoted(value: str) -> str:
    """A value written so the parser reads it back as the same value."""
    if value.startswith("-") or any(
        character.isspace() or character in ',"|' for character in value
    ):
        return '"' + value.replace('"', '""') + '"'
    return value


def write(node: Node) -> str:
    """A filter written the way it would have been typed."""
    if isinstance(node, Term):
        return f"{node.field.value}:{quoted(node.value)}"
    if isinstance(node, Presence):
        return f"{node.field.value}:any" if node.present else f"-{node.field.value}"
    if isinstance(node, Negated):
        return _write_negated(node.part)
    parts = tuple(write(part) for part in node.parts)
    if node.op is Op.ANY:
        # An empty choice is the query nothing satisfies. There is no way to type that on purpose,
        # so it is written as a filter naming nothing, which is what the parser turns into it.
        return " OR ".join(parts) if parts else f"{Field.TAGS.value}:"
    if _same_field(node.parts):
        field_name = next(iter(node.parts))
        assert isinstance(field_name, Term)  # noqa: S101 (`_same_field` has just checked it)
        values = ",".join(quoted(part.value) for part in node.parts if isinstance(part, Term))
        return f"{field_name.field.value}:{values}"
    return " ".join(parts)


def _write_negated(part: Node) -> str:
    """The opposite of a filter, written."""
    if isinstance(part, Term):
        return f"-{part.field.value}:{quoted(part.value)}"
    if isinstance(part, Presence):
        return write(Presence(part.field, not part.present))
    if isinstance(part, Negated):
        return write(part.part)
    joiner = " " if part.op is Op.ANY else " OR "
    return joiner.join(_write_negated(inner) for inner in part.parts)


def _same_field(parts: tuple[Node, ...]) -> bool:
    """Whether every part is a plain value of one field, which is what a comma list spells."""
    fields = {part.field for part in parts if isinstance(part, Term)}
    return len(fields) == 1 and len(parts) == sum(1 for part in parts if isinstance(part, Term))


@dataclass(frozen=True, slots=True)
class Clause:
    """One of the things a query asks for, described rather than parsed."""

    query: str
    field: Field | None
    values: tuple[str, ...]
    negated: bool
    present: bool | None
    match: Op


def clauses(query: Query) -> tuple[Clause, ...]:
    """A query as the rows it is made of. Every one of them has to hold."""
    root = query.where
    if isinstance(root, Group) and root.op is Op.ALL:
        return tuple(_describe(part) for part in root.parts)
    return (_describe(root),)


def _describe(node: Node) -> Clause:
    if isinstance(node, Term):
        return Clause(write(node), node.field, (node.value,), False, None, Op.ALL)
    if isinstance(node, Presence):
        return Clause(write(node), node.field, (), not node.present, node.present, Op.ALL)
    if isinstance(node, Negated):
        inside = _describe(node.part)
        return Clause(
            write(node), inside.field, inside.values, not inside.negated, None, inside.match
        )

    # Through any negations, not just the plain parts: `-tags:a OR -tags:b` is about tags, and a
    # clause that could not name its own field is one a rule builder has to leave alone.
    fields = {leaf.field for part in node.parts for leaf in _leaves(part)}
    inner = tuple(_describe(part) for part in node.parts)
    negated = bool(inner) and all(part.negated for part in inner)
    # Every part excluded is the whole clause excluded, and the way the rest of them combine turns
    # over with it: "not a and not b" is "not either of a, b", which is the row somebody built.
    match = node.op
    if negated:
        match = Op.ANY if node.op is Op.ALL else Op.ALL
    return Clause(
        write(node),
        next(iter(fields)) if len(fields) == 1 else None,
        tuple(value for part in inner for value in part.values),
        negated,
        None,
        match,
    )


def _values(raw: str) -> list[str]:
    """One value string, split on commas, respecting quotes."""
    return [piece for piece in (one.strip() for one in _unquoted(raw, split=",")) if piece]


def _given(raw: Mapping[str, str], name: str) -> list[str]:
    """Every value a parameter was given, not just the last one."""
    everything = getattr(raw, "getlist", None)
    if callable(everything):
        return [value for value in everything(name) if value is not None]
    value = raw.get(name)
    return [] if value is None else [value]


#: The named parameter a CONTROL sends to say how far below a named folder it means.
DEPTH = "depth"


def _folder_depth(raw: Mapping[str, str]) -> FolderDepth | None:
    """How far below a named folder this request means. None means it asked for something unreadable."""
    given = _given(raw, DEPTH)
    if not given:
        return FolderDepth.SUBTREE
    asked: list[FolderDepth] = []
    for value in given:
        try:
            asked.append(FolderDepth(value.strip().lower()))
        except ValueError:
            return None
    # The narrowest of them, rather than the last one. A parameter written twice is a link
    # somebody edited or a form that serialised the same control twice; answering with whichever
    # came last could hand back MORE than one of the two asked for, and widening is the one
    # direction this module may not fail in.
    return FolderDepth.DIRECT if FolderDepth.DIRECT in asked else FolderDepth.SUBTREE


def _unread_depth(raw: Mapping[str, str]) -> tuple[Problem, ...]:
    ways = {one.value for one in FolderDepth}
    return tuple(
        Problem(field=DEPTH, value=value, reason=f"use {' or '.join(sorted(ways))}")
        for value in dict.fromkeys(_given(raw, DEPTH))
        if value.strip().lower() not in ways
    )


#: The named parameter a SCREEN sends for the kinds of file it plays. It is not a filter a person
#: chose, so it takes none of the `MAX_TERMS`, and it is one condition whatever it names.
SCREEN_MEDIA = "screen_media"


def _screen_media(raw: Mapping[str, str]) -> tuple[str, ...] | None:
    """The kinds of file the screen holds itself to. None means it named something unreadable."""
    given = [value for value in _given(raw, SCREEN_MEDIA) if value.strip()]
    if not given:
        return ()
    kinds = {kind.strip() for kind in given[0].split("|")}
    # Two of them could only be answered by guessing which was meant.
    return tuple(sorted(kinds)) if len(given) == 1 and kinds <= MEDIA_TYPES else None


#: The parameter naming the filter that is the page itself: `people=<them>&own=people`.
OWN = "own"


def _own(raw: Mapping[str, str], listed: list[tuple[Field, Node]]) -> int:
    """How many of these filters are the page's own: one at the most, whatever it names."""
    found = _as_field(raw.get(OWN) or "")
    return int(any(name is found and isinstance(one, Term | Presence) for name, one in listed))


#: What the reads that take filters take beside them: which page, in what order, of which wall. A
#: gate holds this to what those routes declare; a route with others of its own takes them out first.
BESIDE_FILTERS: Final = frozenset(
    {
        "after",
        "among",
        "avoiding",
        "counted",
        "facet",
        "from",
        "hidden",
        "limit",
        "match",
        "meaning",
        "near",
        "offset",
        "photo_set",
        "pinned_first",
        "seed",
        "shuffle_width",
        "sort",
        "username",
    }
)

#: Every name that is a filter or belongs to one.
FILTER_NAMES: Final = frozenset(
    {"q", DEPTH, OWN, SCREEN_MEDIA, *FILING_PARAMETERS, *ALIASES, *(field.value for field in Field)}
)


def _no_filters(raw: Mapping[str, str]) -> tuple[Problem, ...]:
    """The parameters nothing reads. One of them was meant as a filter, `folders` for `in`, and
    left out in silence it would answer with the whole library."""
    return tuple(
        Problem(field=name, value=value, reason="Sift has no filter with that name")
        for name in dict.fromkeys(raw)
        if name not in FILTER_NAMES and name not in BESIDE_FILTERS
        # An empty one is a control somebody cleared, as everywhere here.
        for value in dict.fromkeys(_given(raw, name))
        if value.strip()
    )


def parse_modal(raw: Mapping[str, str]) -> Query:
    """The point-and-click front-end: named parameters using the token field names."""
    try:
        return _parameters(raw)
    except _TooMany:
        return Query(where=IMPOSSIBLE, cut_off=True)


def _parameters(raw: Mapping[str, str]) -> Query:
    if unknown := _no_filters(raw):
        return Query(where=IMPOSSIBLE, unread=unknown)
    parts: list[tuple[Field, Node]] = []
    for name in Field:
        spellings = [name.value, *(old for old, field in ALIASES.items() if field is name)]
        for value in [given for spelling in spellings for given in _given(raw, spelling)]:
            # An empty parameter is a control the person cleared, not a filter that matches
            # nothing. This is the one place the two front-ends legitimately differ, and it is a
            # property of the medium: a browser sends `tags=` for an emptied box, whereas typing a
            # bare `tags:` into the search bar is a deliberate act.
            listed = _listed(name, value)
            if listed is not None:
                parts.append((name, listed))
    depth = _folder_depth(raw)
    if depth is None:
        # A depth nobody could read is the condition nothing satisfies, exactly as a query over
        # the term cap is. Falling back to the default would answer a request that asked for LESS
        # with the whole subtree: more than was asked for, silently, on the one screen that
        # cannot tell the difference by looking.
        return Query(text=None, where=IMPOSSIBLE, unread=_unread_depth(raw))
    filings = _filings(raw)
    if filings is None:
        # The same rule for a filing: one that could not be read filters to nothing. Dropping it
        # would open the whole Site from a line that counted four files, which is the fault the
        # parameter exists to end.
        return Query(where=IMPOSSIBLE, unread=_unread_filings(raw))
    kinds = _screen_media(raw)
    if kinds is None:
        return Query(where=IMPOSSIBLE)
    own = _own(raw, parts)
    # The modal carries no free text. The box owns that, and `parse` below joins the two.
    return Query(
        text=None,
        where=_bounded(Op.ALL, tuple(one for _, one in parts), own=own),
        folder_depth=depth,
        filings=filings,
        screen_media=kinds,
        own=own,
    )


def _filings(raw: Mapping[str, str]) -> tuple[Filing, ...] | None:
    """Every History line this request names, in one order. None where any could not be read."""
    found: dict[Filing, None] = {}
    for parameter in FILING_PARAMETERS:
        for value in _given(raw, parameter):
            # An empty one is a control somebody cleared, which every modal parameter reads as
            # nothing asked, the rule `parse_modal` states above.
            if not value.strip():
                continue
            filing = Filing.read(parameter, value.strip())
            if filing is None:
                return None
            found[filing] = None
            if len(found) > MAX_TERMS:
                raise _TooMany
    return tuple(sorted(found, key=lambda one: (one.parameter, one.value)))


def _unread_filings(raw: Mapping[str, str]) -> tuple[Problem, ...]:
    return tuple(
        Problem(
            field=parameter,
            value=value,
            reason="the address of this History line is cut or changed, so open the files from "
            "History again",
        )
        for parameter in FILING_PARAMETERS
        for value in dict.fromkeys(_given(raw, parameter))
        if value.strip() and Filing.read(parameter, value.strip()) is None
    )


def parse(raw: Mapping[str, str]) -> Query:
    """Both front-ends, combined, which is what a real request carries."""
    typed = parse_tokens(raw.get("q") or "")
    clicked = parse_modal(raw)
    # The depth comes from the clicked half and only from there: nothing anybody types can produce
    # one, so the box's answer is always the default and taking it from both would be a merge with
    # one side that can never disagree.
    return Query(
        text=typed.text,
        where=group(Op.ALL, (typed.where, clicked.where)),
        folder_depth=clicked.folder_depth,
        # Clicked only, like the depth: nothing typed can produce one.
        filings=clicked.filings,
        screen_media=clicked.screen_media,
        own=clicked.own,
        unread=clicked.unread,
        cut_off=typed.cut_off or clicked.cut_off,
    )


#: What `rating:` accepts instead of a number, and what every dimension that can be asked about its
#: presence accepts. `none` is the one people want (a library is mostly unrated and mostly
#: untagged, so "what have I not got to yet" is a real question), and `any` is its opposite.
_UNRATED = frozenset({"none", "unrated", "no"})


_RATED = frozenset({"any", "rated", "yes"})


_ABSENT = frozenset({"none"})


_PRESENT = frozenset({"any"})


def _presence(found: Field, value: str) -> bool | None:
    """Whether this value asks about the PRESENCE of something. None means it does not."""
    if found not in PRESENCE_FIELDS:
        return None
    text = value.strip().lower()
    absent, present = (_UNRATED, _RATED) if found is Field.RATING else (_ABSENT, _PRESENT)
    if text in absent:
        return False
    if text in present:
        return True
    return None
