# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from sift.kernel.countries import country_name


class Subject(StrEnum):
    """What a field belongs to. One per kind of thing that has a record."""

    PERSON = "person"
    SITE = "site"
    TAG = "tag"
    ASSET = "asset"
    PHOTO_SET = "photo_set"
    SONG = "song"
    USERNAME = "username"

    @classmethod
    def _missing_(cls, value: object) -> Subject | None:
        return cls.USERNAME if value == "account" else None


class Kind(StrEnum):
    TEXT = "text"
    PARAGRAPH = "paragraph"
    NAMES = "names"
    LINKS = "links"
    LINK = "link"
    TAGS = "tags"
    ACCOUNTS = "accounts"
    DATE = "date"
    TIMESTAMP = "timestamp"
    BYTES = "bytes"
    DURATION = "duration"
    DIMENSIONS = "dimensions"
    RATE = "rate"
    COUNT = "count"
    FILENAME = "filename"
    PATH = "path"
    WORD = "word"
    CODEC = "codec"
    DEPTH = "depth"
    SOURCES = "sources"
    YEAR = "year"
    COUNTRY = "country"
    LENGTH = "length"
    FLAG = "flag"


class Group(StrEnum):
    RECORD = "record"
    MEDIA = "media"


class Shown(StrEnum):
    RECORD = "record"
    MORE = "more"
    EVERY = "every"
    ELSEWHERE = "elsewhere"


class FieldError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Field:
    key: str
    subject: Subject
    label: str
    kind: Kind
    shown: Shown = Shown.RECORD
    group: Group = Group.RECORD
    editable: bool = False
    imported: bool = False
    help: str | None = None
    suggests: str | None = None
    faceted: bool = False
    links_to: str | None = None
    entry: str | None = None
    ordered: bool = False
    admins_only: bool = False


LIST_KINDS = frozenset({Kind.NAMES, Kind.LINKS})

_REGISTRY: dict[tuple[Subject, str], Field] = {}

_ORDER: list[tuple[Subject, str]] = []


def register_field(
    *,
    key: str,
    subject: Subject,
    label: str,
    kind: Kind,
    shown: Shown = Shown.RECORD,
    group: Group = Group.RECORD,
    editable: bool = False,
    imported: bool | None = None,
    help: str | None = None,
    suggests: str | None = None,
    links_to: str | None = None,
    faceted: bool = False,
    entry: str | None = None,
    ordered: bool = False,
    admins_only: bool = False,
) -> None:
    if not label.strip():
        raise FieldError(f"field {subject.value}.{key} needs a label")
    if help is not None and not help.strip():
        raise FieldError(f"field {subject.value}.{key} has empty help; leave it out instead")

    if kind in LIST_KINDS:
        if editable and not (entry or "").strip():
            raise FieldError(
                f"field {subject.value}.{key} is a list somebody types into; say its entry"
            )
    elif entry is not None:
        raise FieldError(f"field {subject.value}.{key} is not a list; leave entry out")
    elif ordered:
        raise FieldError(f"field {subject.value}.{key} is not a list; it has no order to keep")

    at = (subject, key)
    if at in _REGISTRY:
        raise FieldError(f"field {subject.value}.{key} is registered twice")

    _REGISTRY[at] = Field(
        key=key,
        subject=subject,
        label=label,
        kind=kind,
        shown=shown,
        group=group,
        editable=editable,
        imported=editable if imported is None else imported,
        help=help,
        suggests=suggests,
        links_to=links_to,
        faceted=faceted,
        entry=entry,
        ordered=ordered,
        admins_only=admins_only,
    )
    _ORDER.append(at)


def admins_only_keys() -> frozenset[str]:
    return frozenset(one.key for one in _REGISTRY.values() if one.admins_only)


def field(subject: Subject, key: str) -> Field | None:
    return _REGISTRY.get((subject, key))


CONSTANT = re.compile(r"[A-Z][A-Z0-9_]*")

SPELLED: Mapping[str, str] = {"NA": "Not applicable"}


def value_said(subject: Subject | str, key: str, stored: object) -> str | None:
    value = stored
    if isinstance(stored, str):
        try:
            value = json.loads(stored)
        except ValueError:
            value = stored
    if value is None or value == "" or isinstance(value, dict | list | tuple | bool):
        return None
    try:
        declared = field(Subject(subject), key)
    except ValueError:
        declared = None
    kind = declared.kind if declared is not None else None
    if isinstance(value, str) and kind is Kind.WORD and value in SPELLED:
        text = SPELLED[value]
    elif isinstance(value, str) and kind is Kind.WORD and CONSTANT.fullmatch(value):
        text = value.replace("_", " ").capitalize()
    elif isinstance(value, str) and kind is Kind.COUNTRY:
        text = country_name(value)
    else:
        text = str(value)
    if kind is Kind.LENGTH and isinstance(value, int | float):
        text = f"{text} cm"
    return text


def fields_of(subject: Subject) -> tuple[Field, ...]:
    return tuple(_REGISTRY[at] for at in _ORDER if at[0] is subject)


def every_field() -> tuple[Field, ...]:
    return tuple(_REGISTRY[at] for at in _ORDER)


def said_plainly(
    subject: Subject, keys: Iterable[str], counts: Mapping[str, int] | None = None
) -> tuple[str, ...]:
    wanted = list(keys)
    known = {one.key for one in fields_of(subject)}

    def _said(key: str, label: str) -> str:
        many = (counts or {}).get(key, 1)
        return f"{many} {label}" if many > 1 else label

    said = [
        _said(one.key, _plainly(_REGISTRY[(subject, one.key)].label))
        for one in fields_of(subject)
        if one.key in wanted
    ]
    said.extend(_said(one, one.replace("_", " ")) for one in wanted if one not in known)
    return tuple(said)


def fields_filled(
    subject: Subject, stored: object, omitting: Collection[str] = ()
) -> tuple[str, ...] | None:
    if not isinstance(stored, str) or not stored:
        return None
    try:
        held = json.loads(stored)
    except ValueError:
        return None
    if isinstance(held, dict):
        counts = {
            str(key): value for key, value in held.items() if isinstance(value, int) and value > 0
        }
        return said_plainly(subject, (key for key in counts if key not in omitting), counts=counts)
    if not isinstance(held, list):
        return None
    return said_plainly(subject, (str(one) for one in held if str(one) not in omitting))


def _plainly(label: str) -> str:
    return label[:1].lower() + label[1:] if label[1:] == label[1:].lower() else label
