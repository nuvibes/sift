# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace

from sift.kernel.access import Viewer
from sift.kernel.access.history_events import names_now
from sift.kernel.access.sentences import A_THING, Line, Piece, said
from sift.kernel.access.sentences_pieces import NOT_NAMED
from sift.kernel.access.sentences_things import counted, heading
from sift.kernel.db import Database
from sift.kernel.messages import (
    MOST_LISTED,
    SIGN_IN,
    WHOLE_LIBRARY,
    Kind,
    Reader,
    Stored,
    Thing,
    devices_of,
    library_folders,
)

EVERYTHING = "/browse"
USERS = "/settings/users"
PROFILE = "/settings/profile"
SIGN_IN_ROW = "/settings/profile#profile.password"
REQUESTS = "/swap/requests"
SWAPS = "/swap"


@dataclass(frozen=True, slots=True)
class Action:
    id: str
    label: str


WALLS: dict[str, str] = {
    "person": "/people",
    "tag": "/tags",
    "collection": "/collections",
    "photo_set": "/photo-sets",
    "site": "/sites",
    "song": "/songs",
}

Builder = Callable[[Stored, str | None, Line], Line]

Holds = Callable[[Viewer, Sequence[str]], Awaitable[Mapping[str, Line]]]
HOLDS: dict[str, Holds] = {}

Names = Callable[[Sequence[str]], Awaitable[Mapping[str, str]]]
NAMES: dict[str, Names] = {}


def _thing(message: Stored, name: str | None) -> Piece:
    about = message.about
    if about is None:
        return Piece("something")
    if about.kind == "library":
        words = "the whole library" if about.id == WHOLE_LIBRARY else "a library folder"
        return Piece(words, href=EVERYTHING)
    return Piece(name or A_THING.get(about.kind, NOT_NAMED), kind=about.kind, id=about.id)


def things_counted(message: Stored) -> int:
    if message.kind not in (Kind.SHARED, Kind.ADDED):
        return 1
    return sum(max(one.holds, len(one.members), 1) for one in (message, *message.others))


def _shared(message: Stored, name: str | None, _held: Line) -> Line:
    count = things_counted(message)
    if count > 1 and message.about is not None:
        return said("You were given access to ", counted(message.about.kind, count))
    return said("You were given access to ", _thing(_named(message), name))


def _added(message: Stored, name: str | None, _held: Line) -> Line:
    about = message.about
    kind = "" if about is None else about.kind
    if len(message.members) == 1:
        one = Piece(name or A_THING.get(kind, NOT_NAMED), kind=kind, id=message.members[0])
        return said(one, " was added to what's shared with you")
    several = Piece(counted(kind, things_counted(message)), href=WALLS.get(kind, EVERYTHING))
    return said(several, " were added to what's shared with you")


def _invite_used(message: Stored, name: str | None, _held: Line) -> Line:
    return said(Piece(name or "A guest", href=USERS), " used an invite link and signed in")


def _outside_sign_in(message: Stored, name: str | None, _held: Line) -> Line:
    device = f", from {name}" if name else ""
    return said(
        Piece("You signed in", href=PROFILE),
        f" from outside your network{device}. If that wasn't you, ",
        Piece("change your password", href=SIGN_IN_ROW),
        ".",
    )


def _request(message: Stored, words: str) -> Piece:
    about = message.about
    return Piece(words, kind="swap_request", id=None if about is None else about.id, href=REQUESTS)


def _swap_asked(message: Stored, name: str | None, held: Line) -> Line:
    return said(
        _request(message, name or "A guest"), " asked for a Swap", " of " if held else None, held
    )


def _swap_approved(message: Stored, name: str | None, _held: Line) -> Line:
    return said(_request(message, "Your request for a Swap"), " was approved")


def _swap_declined(message: Stored, name: str | None, _held: Line) -> Line:
    return said(_request(message, "Your request for a Swap"), " was declined")


def _swap_waiting(message: Stored, name: str | None, _held: Line) -> Line:
    about = message.about
    words = f"The Swap with device {name}" if name else "A Swap"
    swap = (
        Piece(words, kind="swap", href=SWAPS)
        if about is None
        else Piece(words, kind="swap", id=about.id, href=f"{SWAPS}?session={about.id}")
    )
    return said(swap, " lost the connection and needs a new token")


SENTENCES: dict[str, Builder] = {
    Kind.SHARED: _shared,
    Kind.ADDED: _added,
    Kind.INVITE_USED: _invite_used,
    Kind.OUTSIDE_SIGN_IN: _outside_sign_in,
    Kind.SWAP_ASKED: _swap_asked,
    Kind.SWAP_APPROVED: _swap_approved,
    Kind.SWAP_DECLINED: _swap_declined,
    Kind.SWAP_WAITING: _swap_waiting,
}

ACTIONS: dict[str, tuple[Action, ...]] = {
    Kind.SWAP_ASKED: (Action("approve", "Approve"), Action("decline", "Decline")),
}


async def placed(
    database: Database, reader: Reader, messages: tuple[Stored, ...]
) -> tuple[Stored, ...]:
    every = [each for one in messages for each in (one, *one.others)]
    roots = [one.about.id for one in every if one.about and one.about.kind == "library"]
    folders = await library_folders(database, reader, roots)

    def at_its_folder(one: Stored) -> Stored:
        if one.about and one.about.kind == "library" and one.about.id in folders:
            one = replace(one, about=Thing("folder", folders[one.about.id]))
        return replace(one, others=tuple(at_its_folder(each) for each in one.others))

    return tuple(at_its_folder(one) for one in messages)


async def names_of(database: Database, messages: tuple[Stored, ...]) -> Mapping[str, str]:
    messages = tuple(_named(each) for one in messages for each in (one, *one.others))
    wanted: dict[str, list[str]] = {}
    for one in messages:
        if one.about is not None and one.about.kind != "library":
            wanted.setdefault(one.about.kind, []).append(one.about.id)
    devices = await devices_of(database, wanted.pop(SIGN_IN, []))
    bound = {
        (kind, one): name
        for kind in [kind for kind in wanted if kind in NAMES]
        for one, name in (await NAMES[kind](wanted.pop(kind))).items()
    }
    now = dict(await names_now(database, wanted)) if wanted else {}
    now.update({(SIGN_IN, one): device for one, device in devices.items()})
    now.update(bound)
    return {
        one.id: now[(one.about.kind, one.about.id)]
        for one in messages
        if one.about is not None and (one.about.kind, one.about.id) in now
    }


def _named(message: Stored) -> Stored:
    if not message.together or message.about is None:
        return message
    if len(message.members) != 1:
        return replace(message, about=None)
    return replace(message, about=Thing(message.about.kind, message.members[0]))


async def held_by(viewer: Viewer, messages: tuple[Stored, ...]) -> Mapping[str, Line]:
    wanted: dict[str, list[str]] = {}
    for one in messages:
        if one.about is not None and one.about.kind in HOLDS:
            wanted.setdefault(one.about.kind, []).append(one.about.id)
    held: dict[tuple[str, str], Line] = {}
    for kind, ids in wanted.items():
        found = await HOLDS[kind](viewer, ids)
        held.update({(kind, key): line for key, line in found.items()})
    return {
        one.id: held[(one.about.kind, one.about.id)]
        for one in messages
        if one.about is not None and (one.about.kind, one.about.id) in held
    }


async def members_named(
    database: Database, messages: tuple[Stored, ...]
) -> Mapping[tuple[str, str], str]:
    wanted: dict[str, list[str]] = {}
    for one in (each for message in messages for each in (message, *message.others)):
        if one.about is not None and one.members:
            wanted.setdefault(one.about.kind, []).extend(one.members)
    return dict(await names_now(database, wanted)) if wanted else {}


def things_of(
    message: Stored, names: Mapping[str, str], members: Mapping[tuple[str, str], str] | None = None
) -> Line:
    if things_counted(message) == 1:
        return ()
    pieces: list[Piece] = []
    for one in (message, *message.others):
        if not one.together or one.about is None:
            pieces.append(_thing(one, names.get(one.id)))
            continue
        kind = one.about.kind
        pieces += [
            Piece(
                (members or {}).get((kind, each)) or A_THING.get(kind, NOT_NAMED),
                kind=kind,
                id=each,
            )
            for each in one.members
        ]
    return tuple(pieces[:MOST_LISTED])


def listed_of(message: Stored, things: Line) -> str:
    count = things_counted(message)
    if message.about is None or not things or count == len(things):
        return ""
    return heading(message.about.kind, len(things), count, newest=False)


def sentence_of(message: Stored, name: str | None, held: Line = ()) -> Line:
    build = SENTENCES.get(message.kind)
    return (
        said("This version of Sift can't show this message")
        if build is None
        else build(message, name, held)
    )
