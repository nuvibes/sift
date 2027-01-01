# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from sift.kernel.access.sentences_gone import WAS_ON, files_named
from sift.kernel.access.sentences_ledger import A_GONE, A_THING, Group
from sift.kernel.access.sentences_pieces import GUEST_GROUP, Line, Piece, listed, many, plural, said

Kinded = tuple[str, Piece]

KIND_WORDS: Mapping[str, tuple[str, str]] = {
    "asset": ("file", "files"),
    "person": ("Person", "People"),
    "tag": ("Tag", "Tags"),
    "site": ("Site", "Sites"),
    "collection": ("Collection", "Collections"),
    "photo_set": ("Photo Set", "Photo Sets"),
    "song": ("Song", "Songs"),
    "folder": ("folder", "folders"),
    "username": ("username", "usernames"),
    "pile": ("group of faces", "groups of faces"),
    "download": ("download", "downloads"),
    "swap": ("Swap", "Swaps"),
    "saved_filter": ("saved filter", "saved filters"),
    "backup": ("backup", "backups"),
    "shoot": ("shoot", "shoots"),
    "box": ("stash-box", "stash-boxes"),
    "grant": ("part of the library", "parts of the library"),
    "setting": ("setting", "settings"),
    "login": ("guest", "guests"),
    GUEST_GROUP: ("group of guests", "groups of guests"),
    "run": ("task", "tasks"),
    "database_file": ("database file", "database files"),
    "recap": ("recap", "recaps"),
}

ONLY_ONE: frozenset[str] = frozenset({"computer"})

KIND_BEFORE: Mapping[str, str] = {
    "asset": "the file ",
    "person": "the Person ",
    "tag": "the Tag ",
    "site": "the Site ",
    "collection": "the Collection ",
    "photo_set": "the Photo Set ",
    "song": "the Song ",
    "saved_filter": "the saved filter ",
    "username": "the username ",
    "folder": "the folder ",
    "login": "guest ",
    GUEST_GROUP: "the group ",
}

_NAME_ALONE = frozenset({"asset", "person"})


def has_no_name(kind: str | None, one: Piece) -> bool:
    return kind is not None and one.text in (A_THING.get(kind), A_GONE.get(kind))


def with_its_kind(kind: str | None, one: Piece, *, always: bool = False) -> Line:
    if kind is None or has_no_name(kind, one) or (kind in _NAME_ALONE and not always):
        return said(one)
    return said(KIND_BEFORE.get(kind, ""), one)


def things_named(
    things: Sequence[Kinded], *, kind_said: bool = False, always: bool = False
) -> Line:
    if not (kind_said or always):
        return listed([(one,) for _kind, one in things])
    kinds = {kind for kind, _one in things}
    before = KIND_BEFORE.get(next(iter(kinds), ""), "")
    if len(things) < 2 or len(kinds) > 1 or not before or (kinds <= _NAME_ALONE and not always):
        return listed([with_its_kind(kind, one, always=always) for kind, one in things])
    if any(has_no_name(kind, one) for kind, one in things):
        return listed([with_its_kind(kind, one, always=always) for kind, one in things])
    several = KIND_WORDS[next(iter(kinds))][1]
    article = "the " if before.startswith("the ") else ""
    return said(f"{article}{several} ", listed([(one,) for _kind, one in things]))


def counted(kind: str, count: int) -> str:
    return plural(count, *KIND_WORDS.get(kind, ("thing", "things")))


def things_said(
    kind: str,
    things: Sequence[Piece],
    total: int | None = None,
    *,
    kind_said: bool = False,
    always: bool = False,
) -> Line:
    several = max(len(things), total or 0)
    if several == 1 and things:
        return with_its_kind(kind, things[0], always=always)
    return said(counted(kind, max(several, 1)))


def slot(name: str, words: Callable[[bool], Line]) -> dict[str, Line]:
    return {name: words(False), f"the {name}": words(True)}


def same_slot(name: str, line: Line) -> dict[str, Line]:
    return {name: line, f"the {name}": line}


def heading(kind: str, shown: int, total: int, *, newest: bool = True) -> str:
    words = counted(kind, max(total, shown))
    return f"{'The newest ' if newest else ''}{many(shown)} of {words}" if shown < total else words


def group_of(kind: str, things: Sequence[Piece], total: int, *, newest: bool = True) -> Group:
    words = heading(kind, len(things), total, newest=newest)
    return Group(kind=things[0].kind or kind if things else kind, words=words, things=tuple(things))


def files_were_on(payload: Mapping[str, object]) -> tuple[Group, ...]:
    named, total = files_named(payload), payload.get(WAS_ON)
    if not named or not isinstance(total, int) or total < 2:
        return ()
    return (group_of("asset", named, total, newest=False),)


def files_listed(shown: int, total: int) -> str:
    return heading("asset", shown, total, newest=False)


def grouped(subjects: Sequence[Kinded]) -> tuple[Group, ...]:
    by_kind: dict[str, list[Piece]] = {}
    for kind, one in subjects:
        if one.kind is not None:
            by_kind.setdefault(kind, []).append(one)
    return tuple(group_of(kind, things, len(things)) for kind, things in by_kind.items())
