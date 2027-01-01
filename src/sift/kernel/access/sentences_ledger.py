# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sift.kernel.access.sentences_downloads import A_FILE
from sift.kernel.access.sentences_pieces import (
    FEED_MOST,
    NOT_NAMED,
    USERS_PANE,
    Line,
    Part,
    Piece,
    and_then,
    counted_faces,
    files,
    listed,
    many,
    said,
    text_of,
    thing,
    things_in,
    usernames,
)
from sift.kernel.vocabulary import Subject


@dataclass(frozen=True, slots=True)
class FilledField:
    label: str
    count: int = 1
    values: tuple[Line, ...] = ()
    changed: bool = False


def since_removed(count: int) -> str:
    return f"{many(count)} since removed"


def filled_field(one: FilledField, most: int | None = FEED_MOST) -> Line:
    head = f"{many(one.count)} {one.label}" if one.count > 1 else one.label
    items = list(one.values)
    gone = one.count - len(items) if one.count > 1 else 0
    if gone > 0 and items:
        items.append(said(since_removed(gone)))
    if not items:
        return said(head)
    changed = ", since changed" if one.changed else ""
    return said(head, " (", listed(items, most), changed, ")")


def filled_fields(fields: Sequence[FilledField]) -> Line:
    return listed([filled_field(one) for one in fields], most=None)


A_THING: Mapping[str, str] = {
    "asset": A_FILE,
    "person": "a Person",
    "folder": "a folder",
    "pile": "a group of faces",
    "username": "a username",
    "login": "a user",
    "guest_group": "a group",
    "tag": "a Tag",
    "site": "a Site",
    "collection": "a Collection",
    "photo_set": "a Photo Set",
    "song": "a Song",
    "shoot": "a shoot",
    "box": "a stash-box",
    "grant": "part of the library",
    "setting": "a setting",
    "download": "a download",
    "run": "a task",
    "swap": "a Swap",
    "database_file": "a database file",
    "computer": "the computer running Sift",
    "saved_filter": "a saved filter",
    "recap": "a recap",
}

A_GONE: Mapping[str, str] = {kind: f"{words} that was deleted" for kind, words in A_THING.items()}

LINKED_KINDS: Mapping[str, str] = {
    "asset": "asset",
    "person": "person",
    "site": "site",
    "tag": "tag",
    "collection": "collection",
    "photo_set": "photo_set",
    "song": "song",
    "folder": "folder",
    "pile": "face_pile",
    "username": "username",
    "download": "download",
    "login": "login",
    "guest_group": "guest_group",
}


def name_of(kind: str, name: str | None) -> str:
    return name or A_THING.get(kind, NOT_NAMED)


ENDS_ITS_THING: frozenset[str] = frozenset({"deleted", "merged", "forgot"})

DELETED_KINDS: frozenset[str] = frozenset(
    {"asset", "person", "site", "tag", "collection", "photo_set", "song", "login", "guest_group"}
)


def ends_its_thing(verb: str | None, kind: str | None, object_kind: str | None) -> bool:
    if verb == "removed" and kind == "guest_group" and object_kind is None:
        return True
    return verb in ENDS_ITS_THING


def since_deleted(name: str) -> str:
    return f"{name} (since deleted)"


def mention(one: Subject, *, gone: bool = False) -> Piece:
    words = name_of(one.kind, one.name)
    drawn = LINKED_KINDS.get(one.kind)
    if drawn is None:
        return Piece(words)
    return thing(drawn, one.id, words, href=USERS_PANE.get(one.kind), gone=gone)


@dataclass(frozen=True, slots=True)
class Group:
    kind: str
    words: str
    things: tuple[Piece, ...]


@dataclass(frozen=True, slots=True)
class Said:
    pieces: Line
    folded: tuple[str, tuple[str, ...]] | None = None
    groups: tuple[Group, ...] = ()

    @property
    def what(self) -> str:
        return text_of(self.pieces)

    @property
    def names(self) -> tuple[Piece, ...]:
        return things_in(self.pieces)


FIELD_WORDS: Mapping[str, str] = {
    "title": "the title",
    "details": "the details",
    "release_date": "the release date",
    "production_date": "the production date",
    "site_code": "the Site code",
    "music": "the music",
    "download_url": "the download address",
    "links": "the links",
    "notes": "the notes",
    "artists": "the artists",
}

MOST_FIELDS = 3

_REGISTRY_KINDS = frozenset({"person", "site", "tag"})

_SAID_INSTEAD: Mapping[tuple[str, str], str] = {
    ("site", "parent"): "the parent Site",
    ("tag", "parent"): "the parent tag",
    ("site", "aliases"): "the other names",
    ("person", "aliases"): "the other names",
    ("tag", "aliases"): "the other names",
}


def _entity_field_words(kind: str, fields: Sequence[str]) -> list[str]:
    from sift.kernel.records import Subject as RecordSubject
    from sift.kernel.records import said_plainly

    subject = RecordSubject(kind)
    word = {one: said_plainly(subject, [one])[0] for one in fields}
    order = {spoken: at for at, spoken in enumerate(said_plainly(subject, fields))}
    return [
        _SAID_INSTEAD.get((kind, one), f"the {word[one]}")
        for one in sorted(fields, key=lambda key: order.get(word[key], len(order)))
    ]


def _edited_words(fields: Sequence[str], kind: str | None) -> list[str] | None:
    if kind in _REGISTRY_KINDS and fields:
        named = _entity_field_words(kind, fields)
    else:
        named = [FIELD_WORDS[one] for one in fields if one in FIELD_WORDS]
    return named if named and len(named) == len(fields) else None


def edited_folded(
    fields: Sequence[str], kind: str | None = None
) -> tuple[str, tuple[str, ...]] | None:
    named = _edited_words(fields, kind)
    if named is None or len(named) <= MOST_FIELDS:
        return None
    return f"{many(len(named))} details", tuple(one.removeprefix("the ") for one in named)


def edited_fields(fields: Sequence[str], kind: str | None = None) -> str:
    if not fields:
        return ""
    named = _edited_words(fields, kind)
    if named is None:
        return "1 detail" if len(fields) == 1 else f"{many(len(fields))} details"
    folded = edited_folded(fields, kind)
    if folded is not None:
        return folded[0]
    return and_then(named)


COVER_WITHOUT_OBJECT: Mapping[str, str] = {
    "picture": "chose a new picture as the cover",
    "none": "removed the cover",
    "reframed": "reframed the cover",
}

COVER_OBJECTS = frozenset({"asset", "pile"})


def cover_changed(word: str, box: str | None = None) -> str:
    if word == "picture" and box:
        return f"chose {box}'s picture as the cover"
    return COVER_WITHOUT_OBJECT.get(word, "changed the cover")


BROUGHT_OVER = "Brought over"

MERGE_NAMES_KEPT = FEED_MOST + 1


def brought_named(names: Sequence[str], count: int) -> str:
    shown = list(names)
    if count <= len(shown) and len(shown) <= MERGE_NAMES_KEPT:
        return and_then(shown)
    shown = shown[:FEED_MOST]
    return f"{', '.join(shown)} and {many(count - len(shown))} more"


def brought_over(brought: Mapping[str, object], kind: str | None, survivor: str) -> tuple[str, ...]:

    kept = brought.get("named")
    named_by_kind = kept if isinstance(kept, Mapping) else {}
    listed_now: list[str] = []
    if count := _counted(brought, "files"):
        listed_now.append(files(count))
    if count := _counted(brought, "usernames"):
        listed_now.append(_with_names(named_by_kind, usernames(count), "usernames", count))
    if count := _counted(brought, "aliases"):
        phrase = "1 other name" if count == 1 else f"{many(count)} other names"
        listed_now.append(_with_names(named_by_kind, phrase, "aliases", count))
    if count := _counted(brought, "links"):
        listed_now.append(_with_names(named_by_kind, _links(kind, count), "links", count))
    if count := _counted(brought, "tags"):
        listed_now.append(
            _with_names(
                named_by_kind, "1 Tag" if count == 1 else f"{many(count)} Tags", "tags", count
            )
        )
    if count := _counted(brought, "faces"):
        listed_now.append(counted_faces(count))
    if count := _counted(brought, "children"):
        listed_now.append(
            f"{'1 Site' if count == 1 else f'{many(count)} Sites'} published under {survivor}"
        )
    filled = brought.get("filled")
    keys = [one for one in filled if isinstance(one, str)] if isinstance(filled, list) else []
    if keys:
        listed_now.append(f"{and_then(_filled_words(kind, keys))} filled in")
    return tuple(listed_now)


def _counted(brought: Mapping[str, object], key: str) -> int:
    value = brought.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _with_names(named_by_kind: Mapping[str, object], phrase: str, key: str, count: int) -> str:
    rows = named_by_kind.get(key)
    names: list[str] = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, Mapping) or not isinstance(row.get("name"), str):
            continue
        where = row.get("where")
        names.append(f"{row['name']} on {where}" if isinstance(where, str) else row["name"])
    return f"{phrase} ({brought_named(names, count)})" if names else phrase


def _links(kind: str | None, count: int) -> str:
    if kind == "site":
        return "1 address" if count == 1 else f"{many(count)} addresses"
    return "1 link" if count == 1 else f"{many(count)} links"


def _filled_in(
    by: str,
    subject: Piece,
    kind: str,
    box: Piece,
    payload: Mapping[str, object],
    named: Sequence[FilledField] | None = None,
) -> Line:
    keys = [str(key) for key in payload]
    words = _filled_words(kind, keys) if keys else []
    if not words:
        if by == box.text:
            return said(by, " recognized ", subject)
        return said(by, " linked ", subject, " to ", box)
    if len(words) > MOST_FIELDS:
        what: str | None = f"{many(len(words))} of"
        after = "'s details"
    else:
        what, after = None, f"'s {and_then(words)}"
    from_box: Part = None if by == box.text else said(" from ", box)
    if what is None and named:
        return said(by, " filled in ", subject, "'s ", filled_fields(named), from_box)
    if what is not None:
        return said(by, f" filled in {what} ", subject, after, from_box)
    return said(by, " filled in ", subject, after, from_box)


def filled_in_fold(named: Sequence[FilledField] | None) -> tuple[str, tuple[str, ...]] | None:
    if not named or len(named) <= MOST_FIELDS:
        return None
    return (
        f"{many(len(named))} details",
        tuple(text_of(filled_field(one, most=None)) for one in named),
    )


def _filled_words(kind: str | None, keys: Sequence[str]) -> list[str]:
    from sift.kernel.records import Subject as RecordSubject
    from sift.kernel.records import said_plainly

    fields = [one for one in keys if one != "cover"]
    words = (
        list(said_plainly(RecordSubject(kind), fields))
        if kind in _REGISTRY_KINDS and fields
        else [one.replace("_", " ") for one in fields]
    )
    if "cover" in keys:
        words.append("cover picture")
    return words
