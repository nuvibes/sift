# SPDX-License-Identifier: AGPL-3.0-or-later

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
    pass


def _bounded(op: Op, parts: tuple[Node, ...], *, own: int = 0) -> Node:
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
    if query.cut_off:
        return MAX_TERMS + 1
    return len(query.leaves()) - query.own + len(query.filings)


def past_the_most(query: Query) -> tuple[PastThe, int] | None:
    if filters_in(query) > MAX_TERMS:
        return "filters", MAX_TERMS
    if any(len(leaf.value) > MAX_VALUE for leaf in query.leaves() if isinstance(leaf, Term)):
        return "value", MAX_VALUE
    return None


def over_budget(query: Query) -> bool:
    return past_the_most(query) is not None or _depth(query.where) > MAX_DEPTH


def _scan(text: str) -> list[tuple[int, str]]:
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
    return "".join(_unquoted(piece, split=None))


def _unquoted(raw: str, *, split: str | None) -> list[str]:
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
    wanted = name.strip().lower()
    try:
        return Field(wanted)
    except ValueError:
        return ALIASES.get(wanted)


_OR = "or"


def _as_filter(piece: str) -> Node | None:
    negated = piece.startswith("-")
    body = piece[1:] if negated else piece

    name, colon, value = body.partition(":")
    if not colon:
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
        negated, value = True, value[1:]

    if (
        len(_alternatives(value)) > 1
        and (joined := _listed(found, f"-{value}" if negated else value)) is not None
    ):
        return joined

    pieces = _values(value)
    if not pieces:
        return Negated(Term(found, "")) if negated else Term(found, "")

    parts = tuple(_leaf(found, one) for one in pieces)
    if negated:
        return group(Op.ALL, tuple(Negated(part) for part in parts))
    return group(Op.ALL, parts)


def _alternatives(raw: str) -> list[str]:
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
    if value.startswith("-") and len(value) > 1:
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
    return _bounded(Op.ALL, tuple(_leaf(found, one) for one in pieces))


def _flattened(found: Field, value: str) -> tuple[Node, ...]:
    return tuple(
        _leaf(found, piece) for one in _alternatives(value) for piece in (_values(one) or [one])
    )


def _listed_all(found: Field, value: str) -> Node:
    pieces = _values(value) or [value]
    return _bounded(Op.ALL, tuple(_leaf(found, one) for one in pieces))


def _leaf(found: Field, value: str) -> Node:
    present = _presence(found, value)
    if present is None:
        return Term(found, value)
    return Presence(found, present)


def parse_tokens(text: str) -> Query:
    try:
        return _tokens(text)
    except _TooMany:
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


_JOIN = Negated(Term(Field.TAGS, "\x00join"))


def _connectives(pieces: list[tuple[int, str]]) -> list[Node | None]:
    read: list[Node | None] = []
    maybe: list[int] = []
    for index, (_, raw) in enumerate(pieces):
        if raw.strip().lower() == _OR:
            read.append(None)
            maybe.append(index)
            continue
        read.append(_as_filter(raw))

    for index in maybe:
        before = read[index - 1] if index > 0 else None
        after = read[index + 1] if index + 1 < len(read) else None
        if before is not None and after is not None and index + 1 not in maybe:
            read[index] = _JOIN

    return read


def quoted(value: str) -> str:
    if value.startswith("-") or any(
        character.isspace() or character in ',"|' for character in value
    ):
        return '"' + value.replace('"', '""') + '"'
    return value


def write(node: Node) -> str:
    if isinstance(node, Term):
        return f"{node.field.value}:{quoted(node.value)}"
    if isinstance(node, Presence):
        return f"{node.field.value}:any" if node.present else f"-{node.field.value}"
    if isinstance(node, Negated):
        return _write_negated(node.part)
    parts = tuple(write(part) for part in node.parts)
    if node.op is Op.ANY:
        return " OR ".join(parts) if parts else f"{Field.TAGS.value}:"
    if _same_field(node.parts):
        field_name = next(iter(node.parts))
        assert isinstance(field_name, Term)  # noqa: S101
        values = ",".join(quoted(part.value) for part in node.parts if isinstance(part, Term))
        return f"{field_name.field.value}:{values}"
    return " ".join(parts)


def _write_negated(part: Node) -> str:
    if isinstance(part, Term):
        return f"-{part.field.value}:{quoted(part.value)}"
    if isinstance(part, Presence):
        return write(Presence(part.field, not part.present))
    if isinstance(part, Negated):
        return write(part.part)
    joiner = " " if part.op is Op.ANY else " OR "
    return joiner.join(_write_negated(inner) for inner in part.parts)


def _same_field(parts: tuple[Node, ...]) -> bool:
    fields = {part.field for part in parts if isinstance(part, Term)}
    return len(fields) == 1 and len(parts) == sum(1 for part in parts if isinstance(part, Term))


@dataclass(frozen=True, slots=True)
class Clause:
    query: str
    field: Field | None
    values: tuple[str, ...]
    negated: bool
    present: bool | None
    match: Op


def clauses(query: Query) -> tuple[Clause, ...]:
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

    fields = {leaf.field for part in node.parts for leaf in _leaves(part)}
    inner = tuple(_describe(part) for part in node.parts)
    negated = bool(inner) and all(part.negated for part in inner)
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
    return [piece for piece in (one.strip() for one in _unquoted(raw, split=",")) if piece]


def _given(raw: Mapping[str, str], name: str) -> list[str]:
    everything = getattr(raw, "getlist", None)
    if callable(everything):
        return [value for value in everything(name) if value is not None]
    value = raw.get(name)
    return [] if value is None else [value]


DEPTH = "depth"


def _folder_depth(raw: Mapping[str, str]) -> FolderDepth | None:
    given = _given(raw, DEPTH)
    if not given:
        return FolderDepth.SUBTREE
    asked: list[FolderDepth] = []
    for value in given:
        try:
            asked.append(FolderDepth(value.strip().lower()))
        except ValueError:
            return None
    return FolderDepth.DIRECT if FolderDepth.DIRECT in asked else FolderDepth.SUBTREE


def _unread_depth(raw: Mapping[str, str]) -> tuple[Problem, ...]:
    ways = {one.value for one in FolderDepth}
    return tuple(
        Problem(field=DEPTH, value=value, reason=f"use {' or '.join(sorted(ways))}")
        for value in dict.fromkeys(_given(raw, DEPTH))
        if value.strip().lower() not in ways
    )


SCREEN_MEDIA = "screen_media"


def _screen_media(raw: Mapping[str, str]) -> tuple[str, ...] | None:
    given = [value for value in _given(raw, SCREEN_MEDIA) if value.strip()]
    if not given:
        return ()
    kinds = {kind.strip() for kind in given[0].split("|")}
    return tuple(sorted(kinds)) if len(given) == 1 and kinds <= MEDIA_TYPES else None


OWN = "own"


def _own(raw: Mapping[str, str], listed: list[tuple[Field, Node]]) -> int:
    found = _as_field(raw.get(OWN) or "")
    return int(any(name is found and isinstance(one, Term | Presence) for name, one in listed))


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

FILTER_NAMES: Final = frozenset(
    {"q", DEPTH, OWN, SCREEN_MEDIA, *FILING_PARAMETERS, *ALIASES, *(field.value for field in Field)}
)


def _no_filters(raw: Mapping[str, str]) -> tuple[Problem, ...]:
    return tuple(
        Problem(field=name, value=value, reason="Sift has no filter with that name")
        for name in dict.fromkeys(raw)
        if name not in FILTER_NAMES and name not in BESIDE_FILTERS
        for value in dict.fromkeys(_given(raw, name))
        if value.strip()
    )


def parse_modal(raw: Mapping[str, str]) -> Query:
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
            listed = _listed(name, value)
            if listed is not None:
                parts.append((name, listed))
    depth = _folder_depth(raw)
    if depth is None:
        return Query(text=None, where=IMPOSSIBLE, unread=_unread_depth(raw))
    filings = _filings(raw)
    if filings is None:
        return Query(where=IMPOSSIBLE, unread=_unread_filings(raw))
    kinds = _screen_media(raw)
    if kinds is None:
        return Query(where=IMPOSSIBLE)
    own = _own(raw, parts)
    return Query(
        text=None,
        where=_bounded(Op.ALL, tuple(one for _, one in parts), own=own),
        folder_depth=depth,
        filings=filings,
        screen_media=kinds,
        own=own,
    )


def _filings(raw: Mapping[str, str]) -> tuple[Filing, ...] | None:
    found: dict[Filing, None] = {}
    for parameter in FILING_PARAMETERS:
        for value in _given(raw, parameter):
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
    typed = parse_tokens(raw.get("q") or "")
    clicked = parse_modal(raw)
    return Query(
        text=typed.text,
        where=group(Op.ALL, (typed.where, clicked.where)),
        folder_depth=clicked.folder_depth,
        filings=clicked.filings,
        screen_media=clicked.screen_media,
        own=clicked.own,
        unread=clicked.unread,
        cut_off=typed.cut_off or clicked.cut_off,
    )


_UNRATED = frozenset({"none", "unrated", "no"})


_RATED = frozenset({"any", "rated", "yes"})


_ABSENT = frozenset({"none"})


_PRESENT = frozenset({"any"})


def _presence(found: Field, value: str) -> bool | None:
    if found not in PRESENCE_FIELDS:
        return None
    text = value.strip().lower()
    absent, present = (_UNRATED, _RATED) if found is Field.RATING else (_ABSENT, _PRESENT)
    if text in absent:
        return False
    if text in present:
        return True
    return None
