# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each kind of message in words, built as it is read, from its thing as the reader sees it now.

Nothing here reads who may see what: the list statement already left out every message whose thing
the reader may not be shown. A thing with no name is said in History's stranger's words. What a
thing holds (a request's files and things) is said by the feature that owns it, for the reader.
"""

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

#: Where a thing that is not a page of its own is opened.
EVERYTHING = "/browse"
USERS = "/settings/users"
PROFILE = "/settings/profile"
SIGN_IN_ROW = "/settings/profile#profile.password"
#: A guest's requests for a swap and the Swaps page's list of them: one page, by who reads it.
REQUESTS = "/swap/requests"
#: The Swaps page; `?session=` opens one swap.
SWAPS = "/swap"


@dataclass(frozen=True, slots=True)
class Action:
    """A press a kind of message offers on its row: its id on the wire and its words."""

    id: str
    label: str


#: The page each kind that can be added is listed on.
WALLS: dict[str, str] = {
    "person": "/people",
    "tag": "/tags",
    "collection": "/collections",
    "photo_set": "/photo-sets",
    "site": "/sites",
    "song": "/songs",
}

#: A message, the name of its thing now, or None where it has none, and what its thing holds.
Builder = Callable[[Stored, str | None, Line], Line]

#: What things of one kind hold, in words for one reader, by id: bound where it is wired.
Holds = Callable[[Viewer, Sequence[str]], Awaitable[Mapping[str, Line]]]
HOLDS: dict[str, Holds] = {}

#: What things of one kind are called where no table of names has them, by id: bound where it
#: is wired.
Names = Callable[[Sequence[str]], Awaitable[Mapping[str, str]]]
NAMES: dict[str, Names] = {}


def _thing(message: Stored, name: str | None) -> Piece:
    """The message's thing as a way to it, in a stranger's words when it has no name."""
    about = message.about
    if about is None:
        return Piece("something")
    if about.kind == "library":
        words = "the whole library" if about.id == WHOLE_LIBRARY else "a library folder"
        return Piece(words, href=EVERYTHING)
    return Piece(name or A_THING.get(about.kind, NOT_NAMED), kind=about.kind, id=about.id)


def things_counted(message: Stored) -> int:
    """How many things a message stands for with those that came together with it. One about
    several is never of none: the last of them can go between the list's two reads."""
    if message.kind not in (Kind.SHARED, Kind.ADDED):
        return 1
    return sum(max(one.holds, len(one.members), 1) for one in (message, *message.others))


def _shared(message: Stored, name: str | None, _held: Line) -> Line:
    """The one thing by its name, or how many came together, each under the message."""
    count = things_counted(message)
    if count > 1 and message.about is not None:
        return said("You were given access to ", counted(message.about.kind, count))
    return said("You were given access to ", _thing(_named(message), name))


def _added(message: Stored, name: str | None, _held: Line) -> Line:
    """The one thing by its name, or how many there are now, as a way to their page."""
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
    """A request as a way to the page of requests; a kind keeps the run its own link."""
    about = message.about
    return Piece(words, kind="swap_request", id=None if about is None else about.id, href=REQUESTS)


def _swap_asked(message: Stored, name: str | None, held: Line) -> Line:
    """Who asked, and for what: the one thing by its kind and name, or how many of each."""
    return said(
        _request(message, name or "A guest"), " asked for a swap", " of " if held else None, held
    )


def _swap_approved(message: Stored, name: str | None, _held: Line) -> Line:
    return said(_request(message, "Your request for a swap"), " was approved")


def _swap_declined(message: Stored, name: str | None, _held: Line) -> Line:
    return said(_request(message, "Your request for a swap"), " was declined")


def _swap_waiting(message: Stored, name: str | None, _held: Line) -> Line:
    """The swap, by the other device as History says it, as a way to its page; a kind keeps the
    link."""
    about = message.about
    words = f"The swap with device {name}" if name else "A swap"
    swap = (
        Piece(words, kind="swap", href=SWAPS)
        if about is None
        else Piece(words, kind="swap", id=about.id, href=f"{SWAPS}?session={about.id}")
    )
    return said(swap, " lost the connection and is waiting for a new token")


#: Every kind's sentence; a kind without one is refused by the feature's own test.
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

#: The presses a kind offers on its row: a request's Approve and Decline.
ACTIONS: dict[str, tuple[Action, ...]] = {
    Kind.SWAP_ASKED: (Action("approve", "Approve"), Action("decline", "Decline")),
}


async def placed(
    database: Database, reader: Reader, messages: tuple[Stored, ...]
) -> tuple[Stored, ...]:
    """The messages with a library folder said as the folder it is, where the reader may see it."""
    every = [each for one in messages for each in (one, *one.others)]
    roots = [one.about.id for one in every if one.about and one.about.kind == "library"]
    folders = await library_folders(database, reader, roots)

    def at_its_folder(one: Stored) -> Stored:
        if one.about and one.about.kind == "library" and one.about.id in folders:
            one = replace(one, about=Thing("folder", folders[one.about.id]))
        return replace(one, others=tuple(at_its_folder(each) for each in one.others))

    return tuple(at_its_folder(one) for one in messages)


async def names_of(database: Database, messages: tuple[Stored, ...]) -> Mapping[str, str]:
    """The name of each message's thing now, by message id, read once per kind; the ones that came
    together with it are named too."""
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
    """The message as its name is looked up: one about several is named by the one it holds."""
    if not message.together or message.about is None:
        return message
    if len(message.members) != 1:
        return replace(message, about=None)
    return replace(message, about=Thing(message.about.kind, message.members[0]))


async def held_by(viewer: Viewer, messages: tuple[Stored, ...]) -> Mapping[str, Line]:
    """What each message's thing holds, in words for this reader, by message id."""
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
    """The name now of each thing the messages of several hold, by kind and id."""
    wanted: dict[str, list[str]] = {}
    for one in (each for message in messages for each in (message, *message.others)):
        if one.about is not None and one.members:
            wanted.setdefault(one.about.kind, []).extend(one.members)
    return dict(await names_now(database, wanted)) if wanted else {}


def things_of(
    message: Stored, names: Mapping[str, str], members: Mapping[tuple[str, str], str] | None = None
) -> Line:
    """Each thing a message of several stands for, as a way to it, `MOST_LISTED` at the most;
    nothing for a message of one."""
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
    """The heading over a list that holds some of what the message counts; none over a whole one."""
    count = things_counted(message)
    if message.about is None or not things or count == len(things):
        return ""
    return heading(message.about.kind, len(things), count, newest=False)


def sentence_of(message: Stored, name: str | None, held: Line = ()) -> Line:
    """The message in words; a kind this build has no words for says so plainly."""
    build = SENTENCES.get(message.kind)
    return (
        said("This version of Sift can't show what happened here")
        if build is None
        else build(message, name, held)
    )
