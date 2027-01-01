# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import NamedTuple

from sift.kernel.access import (
    FolderDepth,
)
from sift.kernel.access.filing_address import Filing
from sift.kernel.access.media_filters import Field
from sift.kernel.wire import ProblemKind

ENTITY_FIELDS = frozenset(
    {
        Field.PEOPLE,
        Field.SITES,
        Field.TAGS,
        Field.COLLECTIONS,
        Field.PHOTO_SETS,
        Field.SONGS,
        Field.IN,
    }
)


_DIMENSION: dict[Field, str] = {
    Field.TAGS: "tags",
    Field.PEOPLE: "people",
    Field.SITES: "sites",
    Field.COLLECTIONS: "collections",
    Field.PHOTO_SETS: "photo_sets",
    Field.SONGS: "songs",
}


PRESENCE_FIELDS = frozenset(
    {
        Field.TAGS,
        Field.PEOPLE,
        Field.SITES,
        Field.COLLECTIONS,
        Field.PHOTO_SETS,
        Field.SONGS,
        Field.LOOPS,
        Field.RATING,
        Field.VIEWED,
    }
)


_PRESENCE: dict[Field, str] = {
    Field.TAGS: "has_tags",
    Field.PEOPLE: "has_people",
    Field.SITES: "has_sites",
    Field.COLLECTIONS: "has_collections",
    Field.PHOTO_SETS: "has_photo_sets",
    Field.SONGS: "has_songs",
    Field.LOOPS: "has_loops",
    Field.RATING: "rated",
    Field.VIEWED: "opened",
}


_TRUE = frozenset({"yes", "true", "1", "y", "on"})


_FALSE = frozenset({"no", "false", "0", "n", "off"})


_AGO_UNITS = {"h": 3_600, "d": 86_400, "w": 604_800}


_LENGTH_UNITS = {"s": 1_000, "m": 60_000, "h": 3_600_000}


_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


_NUMBER = re.compile(r"^\d+$")


_AGO = re.compile(r"^(\d+)([hdw])$")


_LENGTH = re.compile(r"^(\d+)([smh])$")


MAX_TERMS = 32


MAX_VALUE = 200


MAX_DEPTH = 8


MAX_NUMBER = 9_999_999_999


_FIELD_ORDER = {found: position for position, found in enumerate(Field)}


class Unreadable(ValueError):
    pass


class Problem(NamedTuple):
    field: str
    value: str
    reason: str
    kind: ProblemKind = "value"


class Op(StrEnum):
    ALL = "all"
    ANY = "any"


@dataclass(frozen=True, slots=True)
class Term:
    field: Field
    value: str


@dataclass(frozen=True, slots=True)
class Presence:
    field: Field
    present: bool


@dataclass(frozen=True, slots=True)
class Group:
    op: Op
    parts: tuple[Node, ...] = ()


@dataclass(frozen=True, slots=True)
class Negated:
    part: Node


Node = Term | Presence | Group | Negated


def group(op: Op, parts: tuple[Node, ...]) -> Node:
    flattened: list[Node] = []
    for part in parts:
        if isinstance(part, Group) and part.op is op:
            flattened.extend(part.parts)
        else:
            flattened.append(part)
    if len(flattened) == 1:
        return flattened[0]
    return Group(op, tuple(sorted(flattened, key=_ordering)))


def _ordering(node: Node) -> tuple[object, ...]:
    if isinstance(node, Term):
        return (0, _FIELD_ORDER[node.field], node.value, 0)
    if isinstance(node, Presence):
        return (1, _FIELD_ORDER[node.field], int(node.present))
    if isinstance(node, Negated) and isinstance(node.part, Term):
        return (0, _FIELD_ORDER[node.part.field], node.part.value, 1)
    if isinstance(node, Negated):
        return (2, _ordering(node.part))
    return (3, node.op.value, tuple(_ordering(part) for part in node.parts))


IMPOSSIBLE = Group(Op.ANY, ())


EVERYTHING = Group(Op.ALL, ())


@dataclass(frozen=True, slots=True)
class Query:
    text: str | None = None
    where: Node = field(default=EVERYTHING)

    folder_depth: FolderDepth = FolderDepth.SUBTREE

    filings: tuple[Filing, ...] = ()

    screen_media: tuple[str, ...] = ()
    own: int = 0

    unread: tuple[Problem, ...] = ()

    cut_off: bool = False

    def leaves(self) -> tuple[Term | Presence, ...]:
        return tuple(_leaves(self.where))


def _leaves(node: Node) -> list[Term | Presence]:
    if isinstance(node, Term | Presence):
        return [node]
    if isinstance(node, Negated):
        return _leaves(node.part)
    return [leaf for part in node.parts for leaf in _leaves(part)]
