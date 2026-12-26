# SPDX-License-Identifier: AGPL-3.0-or-later
"""A kept filter names each thing by its id, and reads back with the name it has today."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode

from starlette.datastructures import QueryParams

from sift.kernel.access import ENTITY_FACETS, Viewer
from sift.kernel.ids import is_id
from sift.slices.search.filter_parse import _as_field, _scan, _unquote, quoted
from sift.slices.search.filters import (
    ALIASES,
    ENTITY_FIELDS,
    Field,
    FilterCompiler,
    Group,
    Negated,
    Node,
    Presence,
    Term,
    parse,
    parse_tokens,
    presence_word,
    write,
)

#: The older spellings too: `platforms=` is a filter over Sites exactly as `sites=` is.
ENTITY_PARAMETERS: dict[str, Field] = {one.value: one for one in ENTITY_FIELDS} | {
    old: one for old, one in ALIASES.items() if one in ENTITY_FIELDS
}

TYPED = "q"

Swaps = Mapping[Field, Mapping[str, str]]


@dataclass(frozen=True, slots=True)
class Noted:
    """One value a chip cannot read from the address alone, and what it goes by now."""

    spelled: str
    value: str
    name: str | None


_WALL_IDS: Mapping[str, Mapping[str, Field]] = {
    "person": {"tags": Field.TAGS},
    "site": {"tags": Field.TAGS, "parent": Field.SITES},
    "tag": {"parent": Field.TAGS},
    "collection": {"tags": Field.TAGS},
    "photo_set": {"tags": Field.TAGS},
}


def _split(raw: str) -> list[str]:
    """A parameter's value cut at its separators, quote-aware, the separators kept as pieces."""
    pieces: list[str] = []
    current: list[str] = []
    quoted = False
    for character in raw:
        if character == '"':
            quoted = not quoted
        if character in "|," and not quoted:
            pieces.append("".join(current))
            pieces.append(character)
            current = []
            continue
        current.append(character)
    pieces.append("".join(current))
    return pieces


def _plain(piece: str) -> str:
    return _unquote(piece).strip()


def _spelled_value(value: str) -> str:
    """A value as a parameter holds it: quoted where a separator, quote or minus would misread it."""
    if value.startswith("-") or any(character in value for character in ',|"'):
        return '"' + value.replace('"', '""') + '"'
    return value


def _is_a_value(found: Field, value: str) -> bool:
    """Whether this piece names a thing, rather than asking whether the dimension is there."""
    return bool(value) and presence_word(found, value) is None


def _parameter_values(found: Field, raw: str) -> list[str]:
    body = raw[1:] if raw.startswith("-") else raw
    return [
        _plain(piece)
        for piece in _split(body)
        if piece not in ("|", ",") and _is_a_value(found, _plain(piece))
    ]


def _typed_leaves(node: Node) -> list[Term]:
    if isinstance(node, Term):
        return [node] if node.field in ENTITY_FIELDS else []
    if isinstance(node, Presence):
        return []
    if isinstance(node, Negated):
        return _typed_leaves(node.part)
    return [leaf for part in node.parts for leaf in _typed_leaves(part)]


def entity_values(query: str) -> dict[Field, dict[str, set[str]]]:
    """Every value of an entity field in a kept filter, with the spellings it is written under."""
    found: dict[Field, dict[str, set[str]]] = {}
    for name, raw in parse_qsl(query, keep_blank_values=True):
        if name == TYPED:
            for leaf in _typed_leaves(parse_tokens(raw).where):
                value = leaf.value.strip()
                if _is_a_value(leaf.field, value):
                    found.setdefault(leaf.field, {}).setdefault(value, set()).add(leaf.field.value)
            continue
        field_of = ENTITY_PARAMETERS.get(name)
        if field_of is None:
            continue
        for value in _parameter_values(field_of, raw):
            found.setdefault(field_of, {}).setdefault(value, set()).add(name)
    return found


def _swapped_parameter(found: Field, raw: str, swaps: Swaps) -> str:
    table = swaps.get(found, {})
    sign = "-" if raw.startswith("-") else ""
    body = raw[len(sign) :]
    out: list[str] = []
    for piece in _split(body):
        value = _plain(piece)
        if piece in ("|", ",") or value not in table:
            out.append(piece)
        else:
            out.append(_spelled_value(table[value]))
    return sign + "".join(out)


def _swapped_node(node: Node, swaps: Swaps) -> Node:
    if isinstance(node, Term):
        replacement = swaps.get(node.field, {}).get(node.value.strip())
        return node if replacement is None else Term(node.field, replacement)
    if isinstance(node, Presence):
        return node
    if isinstance(node, Negated):
        return Negated(_swapped_node(node.part, swaps))
    return Group(node.op, tuple(_swapped_node(part, swaps) for part in node.parts))


def _swapped_typed(raw: str, swaps: Swaps) -> str:
    """Typed text with its entity values swapped through the parser's writer, or untouched."""
    parsed = parse_tokens(raw)
    swapped = _swapped_node(parsed.where, swaps)
    if swapped == parsed.where:
        return raw
    return " ".join(part for part in (write(swapped), parsed.text or "") if part)


def swapped(query: str, swaps: Swaps) -> str:
    """A kept filter with these values put in place of those, and nothing else changed."""
    if not any(swaps.values()):
        return query
    pairs: list[tuple[str, str]] = []
    for name, raw in parse_qsl(query, keep_blank_values=True):
        field_of = ENTITY_PARAMETERS.get(name)
        if name == TYPED:
            pairs.append((name, _swapped_typed(raw, swaps)))
        elif field_of is not None:
            pairs.append((name, _swapped_parameter(field_of, raw, swaps)))
        else:
            pairs.append((name, raw))
    return urlencode(pairs)


def old_refusals(text: str) -> list[tuple[int, str, Field, str]]:
    """Each `field:"-X"` piece: where it starts, the piece, its field, and X."""
    out: list[tuple[int, str, Field, str]] = []
    for begin, piece in _scan(text):
        name, colon, value = piece.partition(":")
        found = _as_field(name) if colon and not piece.startswith("-") else None
        quoted_minus = value.startswith('"-') and value.endswith('"') and value.count('"') == 2
        if found is not None and found in ENTITY_FIELDS and quoted_minus and len(value) > 3:
            out.append((begin, piece, found, value[2:-1]))
    return out


def _refused_names(body: str) -> list[str]:
    return [one.strip() for one in re.split(r"[|,]", body)]


def respelled(text: str, named: Callable[[Field, str], bool]) -> tuple[str, list[str]]:
    """Typed text with each old refusal written `-field:X`, where `-X` names nothing and X does."""
    fields: list[str] = []
    for begin, piece, found, body in reversed(old_refusals(text)):
        names = _refused_names(body)
        if named(found, f"-{body}") or not all(one and named(found, one) for one in names):
            continue
        parts = re.split(r"([|,])", body)
        parts[0::2] = [quoted(one) for one in names]
        written = f"-{piece.partition(':')[0]}:{''.join(parts)}"
        text = text[:begin] + written + text[begin + len(piece) :]
        fields.append(found.value)
    return text, fields


async def _refusals_on_the_token(compiler: FilterCompiler, viewer: Viewer, query: str) -> str:
    """The filter with each old refusal respelled: a page opened before an update still sends it."""
    pairs = parse_qsl(query, keep_blank_values=True)
    old = [one for name, raw in pairs if name == TYPED for one in old_refusals(raw)]
    if not old:
        return query
    asked: dict[Field, set[str]] = {}
    for _, _, found, body in old:
        asked.setdefault(found, set()).update((f"-{body}", *filter(None, _refused_names(body))))
    answers = {
        found: await compiler.resolve(viewer, found, sorted(values))
        for found, values in asked.items()
    }

    def named(found: Field, value: str) -> bool:
        return bool(answers[found].get(value))

    return urlencode(
        [(name, respelled(raw, named)[0] if name == TYPED else raw) for name, raw in pairs]
    )


async def as_kept(compiler: FilterCompiler, viewer: Viewer, query: str) -> str:
    """The filter as it is stored: each name that names exactly one thing as that thing's id."""
    query = await _refusals_on_the_token(compiler, viewer, query)
    swaps: dict[Field, dict[str, str]] = {}
    for found, values in entity_values(query).items():
        names = sorted(value for value in values if not is_id(value))
        if not names:
            continue
        answered = await compiler.resolve(viewer, found, names)
        swaps[found] = {value: ids[0] for value, ids in answered.items() if len(ids) == 1}
    return swapped(query, swaps)


async def as_shown(
    compiler: FilterCompiler, viewer: Viewer, query: str
) -> tuple[str, tuple[Noted, ...]]:
    """The filter as it reads today, and the notes a chip needs for what the address cannot say."""
    swaps: dict[Field, dict[str, str]] = {}
    notes: list[Noted] = []
    for found, values in entity_values(query).items():
        ids = sorted(value for value in values if is_id(value))
        named = await compiler.names_of(viewer, found, ids)
        back = await compiler.resolve(viewer, found, sorted(set(named.values())))
        for key in ids:
            name = named.get(key)
            if name is not None and back.get(name) == (key,):
                swaps.setdefault(found, {})[key] = name
                continue
            notes.extend(Noted(spelled, key, name) for spelled in sorted(values[key]))
        names = sorted(value for value in values if not is_id(value))
        answered = await compiler.resolve(viewer, found, names) if names else {}
        for value in names:
            if not answered.get(value):
                notes.extend(Noted(spelled, value, None) for spelled in sorted(values[value]))
    return swapped(query, swaps), tuple(notes)


def _typed_query(texts: Sequence[str]) -> str:
    """Several pieces of typed filter text as one kept filter, resolved in one lookup per field."""
    return urlencode([(TYPED, text) for text in texts])


def _typed_texts(query: str, count: int) -> list[str]:
    texts = [value for name, value in parse_qsl(query, keep_blank_values=True) if name == TYPED]
    if len(texts) != count:  # pragma: no cover - every `q` written above is read back
        raise ValueError("a typed filter came back with a different number of pieces")
    return texts


async def typed_as_kept(
    compiler: FilterCompiler, viewer: Viewer, texts: Sequence[str]
) -> list[str]:
    """Typed filter text as it is stored, by id, for a filter kept as typed words."""
    if not texts:
        return []
    return _typed_texts(await as_kept(compiler, viewer, _typed_query(texts)), len(texts))


async def typed_as_shown(
    compiler: FilterCompiler, viewer: Viewer, texts: Sequence[str]
) -> list[str]:
    """Typed filter text kept by id, as it reads today: each id as the name it goes by now."""
    if not texts:
        return []
    shown, _ = await as_shown(compiler, viewer, _typed_query(texts))
    return _typed_texts(shown, len(texts))


async def names_only_gone(compiler: FilterCompiler, viewer: Viewer, query: str) -> bool:
    """Whether a kept filter over files filters by named things alone, and every one is gone."""
    asked = parse(QueryParams(query))
    if asked.text or asked.filings or asked.cut_off:
        return False
    if not all(isinstance(one, Term) and one.field in ENTITY_FIELDS for one in asked.leaves()):
        return False
    named = {value for values in entity_values(query).values() for value in values}
    _, notes = await as_shown(compiler, viewer, query)
    return bool(named) and named <= {one.value for one in notes if one.name is None}


async def wall_names_only_gone(
    compiler: FilterCompiler, viewer: Viewer, wall: str, query: str
) -> bool:
    """The same for a kept filter on a wall of things, whose facets keep ids."""
    held = _WALL_IDS.get(wall, {})
    named: dict[Field, set[str]] = {}
    for key, value in parse_qsl(query):
        if key in held:
            named.setdefault(held[key], set()).add(value.removeprefix("-"))
        elif key == TYPED or key in ENTITY_FACETS.get(wall, {}):
            return False
    for found, ids in named.items():
        if await compiler.names_of(viewer, found, sorted(ids)):
            return False
    return bool(named)
