# SPDX-License-Identifier: AGPL-3.0-or-later
"""How a History line says a set of things: ONE is named and linked, MANY are counted.

Every builder says its things through this module, so no line writes a count where a name belongs
("1 folder"), and none puts a kind before a count ("the group 2 groups of guests"). A template
asks for the kind before a name with `{the subjects}`, and never writes the word itself.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from sift.kernel.access.sentences_gone import WAS_ON, files_named
from sift.kernel.access.sentences_ledger import A_GONE, A_THING, Group
from sift.kernel.access.sentences_pieces import GUEST_GROUP, Line, Piece, listed, many, plural, said

#: One thing a line is about: the ledger's kind, and the piece that names it.
Kinded = tuple[str, Piece]

#: What things of one kind are called where they are counted, one and many.
KIND_WORDS: Mapping[str, tuple[str, str]] = {
    "asset": ("file", "files"),
    "person": ("person", "people"),
    "tag": ("tag", "tags"),
    "site": ("Site", "Sites"),
    "collection": ("Collection", "Collections"),
    "photo_set": ("Photo Set", "Photo Sets"),
    "song": ("song", "songs"),
    "folder": ("folder", "folders"),
    "username": ("username", "usernames"),
    "pile": ("group of faces", "groups of faces"),
    "download": ("download", "downloads"),
    "swap": ("swap", "swaps"),
    "saved_filter": ("saved filter", "saved filters"),
    "backup": ("backup", "backups"),
    "shoot": ("shoot", "shoots"),
    "box": ("stash-box", "stash-boxes"),
    "grant": ("part of the library", "parts of the library"),
    "setting": ("setting", "settings"),
    # Only a guest is ever added, renamed, deleted or shared with.
    "login": ("guest", "guests"),
    GUEST_GROUP: ("group of guests", "groups of guests"),
    "run": ("task", "tasks"),
    "database_file": ("database file", "database files"),
    "recap": ("recap", "recaps"),
}

#: The kinds there is only ever one of, so no line counts them.
ONLY_ONE: frozenset[str] = frozenset({"computer"})

#: The kind said before a thing's name, because a name alone can be read as another kind.
KIND_BEFORE: Mapping[str, str] = {
    "asset": "the file ",
    "person": "the person ",
    "tag": "the tag ",
    "site": "the Site ",
    "collection": "the Collection ",
    "photo_set": "the Photo Set ",
    "song": "the song ",
    "saved_filter": "the saved filter ",
    "username": "the username ",
    "folder": "the folder ",
    "login": "guest ",
    GUEST_GROUP: "the group ",
}

#: The kinds whose name reads as itself, so only a delete says their kind.
_NAME_ALONE = frozenset({"asset", "person"})


def has_no_name(kind: str | None, one: Piece) -> bool:
    """Whether this is a thing said by its kind ("a tag"), which never takes its kind again."""
    return kind is not None and one.text in (A_THING.get(kind), A_GONE.get(kind))


def with_its_kind(kind: str | None, one: Piece, *, always: bool = False) -> Line:
    """ "the tag poolside", "guest wren", or "a tag" where no name was kept. A file's and a
    person's name stand alone unless `always`."""
    if kind is None or has_no_name(kind, one) or (kind in _NAME_ALONE and not always):
        return said(one)
    return said(KIND_BEFORE.get(kind, ""), one)


def things_named(
    things: Sequence[Kinded], *, kind_said: bool = False, always: bool = False
) -> Line:
    """Things a single act names, each by its name: "the tags dunes and poolside" where they are
    all of one kind, folded past `FEED_MOST`."""
    if not (kind_said or always):
        return listed([(one,) for _kind, one in things])
    kinds = {kind for kind, _one in things}
    before = KIND_BEFORE.get(next(iter(kinds), ""), "")
    if len(things) < 2 or len(kinds) > 1 or not before or (kinds <= _NAME_ALONE and not always):
        return listed([with_its_kind(kind, one, always=always) for kind, one in things])
    if any(has_no_name(kind, one) for kind, one in things):
        return listed([with_its_kind(kind, one, always=always) for kind, one in things])
    several = KIND_WORDS[next(iter(kinds))][1]
    if GUEST_GROUP in kinds:
        several = "groups"
    article = "the " if before.startswith("the ") else ""
    return said(f"{article}{several} ", listed([(one,) for _kind, one in things]))


def counted(kind: str, count: int) -> str:
    """ "4,200 files", "23 usernames": things nobody can name on the line, by their count."""
    return plural(count, *KIND_WORDS.get(kind, ("thing", "things")))


def things_said(
    kind: str,
    things: Sequence[Piece],
    total: int | None = None,
    *,
    kind_said: bool = False,
    always: bool = False,
) -> Line:
    """THE RULE for a press of many acts: the one thing it was about by name, or how many there
    were, which "Show each" opens to (`groups_of`)."""
    several = max(len(things), total or 0)
    if several > 1:
        return said(counted(kind, several))
    if things:
        return with_its_kind(kind, things[0], always=always)
    return said(A_THING.get(kind, counted(kind, 1)))


def slot(name: str, words: Callable[[bool], Line]) -> dict[str, Line]:
    """A template's two ways to one slot: `{subjects}`, and `{the subjects}` with the kind said."""
    return {name: words(False), f"the {name}": words(True)}


def same_slot(name: str, line: Line) -> dict[str, Line]:
    """A slot said one way: a count, or nothing."""
    return {name: line, f"the {name}": line}


def heading(kind: str, shown: int, total: int, *, newest: bool = True) -> str:
    """What a "Show each" is headed by: its count, or how much of it is listed ("The newest 100 of
    4,200 files", or "100 of 3,600 usernames" where they are not in time order)."""
    words = counted(kind, max(total, shown))
    return f"{'The newest ' if newest else ''}{many(shown)} of {words}" if shown < total else words


def group_of(kind: str, things: Sequence[Piece], total: int, *, newest: bool = True) -> Group:
    """One "Show each" group under its `heading`."""
    words = heading(kind, len(things), total, newest=newest)
    return Group(kind=things[0].kind or kind if things else kind, words=words, things=tuple(things))


def files_were_on(payload: Mapping[str, object]) -> tuple[Group, ...]:
    """The files a deleted person was on, under "Show each"; one is named on the line."""
    named, total = files_named(payload), payload.get(WAS_ON)
    if not named or not isinstance(total, int) or total < 2:
        return ()
    return (group_of("asset", named, total, newest=False),)


def files_listed(shown: int, total: int) -> str:
    """A press's "Show each" heading where `shown` of its `total` files are listed: "100 of 149
    files", or "149 files" where every one is."""
    return heading("asset", shown, total, newest=False)


def grouped(subjects: Sequence[Kinded]) -> tuple[Group, ...]:
    """What a decision was about, as one "Show each" group per kind of thing, in first-seen order."""
    by_kind: dict[str, list[Piece]] = {}
    for kind, one in subjects:
        if one.kind is not None:
            by_kind.setdefault(kind, []).append(one)
    return tuple(group_of(kind, things, len(things)) for kind, things in by_kind.items())
