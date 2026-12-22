# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each kind of message in words, built as it is read, from its thing as the reader sees it now.

Nothing here reads who may see what: the list statement already left out every message whose thing
the reader may not be shown. A thing with no name is said in History's stranger's words.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from sift.kernel.access.history_events import names_now
from sift.kernel.access.sentences import A_THING, Line, Piece, said
from sift.kernel.access.sentences_ledger import NOT_NAMED
from sift.kernel.db import Database
from sift.kernel.messages import WHOLE_LIBRARY, Kind, Stored

#: Where a thing that is not a page of its own is opened.
EVERYTHING = "/browse"
USERS = "/settings/users"
PROFILE = "/settings/profile"
#: A guest's requests for a swap and the Swaps page's list of them: one page, by who reads it.
REQUESTS = "/swap/requests"


@dataclass(frozen=True, slots=True)
class Action:
    """A press a kind of message offers on its row: its id on the wire and its words."""

    id: str
    label: str


#: A message and the name of its thing now, or None where it has none.
Builder = Callable[[Stored, str | None], Line]


def _thing(message: Stored, name: str | None) -> Piece:
    """The message's thing as a way to it, in a stranger's words when it has no name."""
    about = message.about
    if about is None:
        return Piece("something")
    if about.kind == "library":
        words = "the whole library" if about.id == WHOLE_LIBRARY else "a library folder"
        return Piece(words, href=EVERYTHING)
    return Piece(name or A_THING.get(about.kind, NOT_NAMED), kind=about.kind, id=about.id)


def _shared(message: Stored, name: str | None) -> Line:
    return said("You were given access to ", _thing(message, name))


def _invite_used(message: Stored, name: str | None) -> Line:
    return said(Piece(name or "A guest", href=USERS), " used their invite link and signed in")


def _outside_sign_in(message: Stored, name: str | None) -> Line:
    return said(Piece("You signed in", href=PROFILE), " from outside your network")


def _request(message: Stored, words: str) -> Piece:
    """A request as a way to the page of requests; a kind keeps the run its own link."""
    about = message.about
    return Piece(words, kind="swap_request", id=None if about is None else about.id, href=REQUESTS)


def _swap_asked(message: Stored, name: str | None) -> Line:
    return said(_request(message, name or "A guest"), " asked for a swap")


def _swap_approved(message: Stored, name: str | None) -> Line:
    return said(_request(message, "Your request for a swap"), " was approved")


def _swap_declined(message: Stored, name: str | None) -> Line:
    return said(_request(message, "Your request for a swap"), " was declined")


#: Every kind's sentence; a kind without one is refused by the feature's own test.
SENTENCES: dict[str, Builder] = {
    Kind.SHARED: _shared,
    Kind.INVITE_USED: _invite_used,
    Kind.OUTSIDE_SIGN_IN: _outside_sign_in,
    Kind.SWAP_ASKED: _swap_asked,
    Kind.SWAP_APPROVED: _swap_approved,
    Kind.SWAP_DECLINED: _swap_declined,
}

#: The presses a kind offers on its row: a request's Approve and Decline.
ACTIONS: dict[str, tuple[Action, ...]] = {
    Kind.SWAP_ASKED: (Action("approve", "Approve"), Action("decline", "Decline")),
}


async def names_of(database: Database, messages: tuple[Stored, ...]) -> Mapping[str, str]:
    """The name of each message's thing now, by message id, read once per kind."""
    wanted: dict[str, list[str]] = {}
    for one in messages:
        if one.about is not None and one.about.kind != "library":
            wanted.setdefault(one.about.kind, []).append(one.about.id)
    now = await names_now(database, wanted) if wanted else {}
    return {
        one.id: now[(one.about.kind, one.about.id)]
        for one in messages
        if one.about is not None and (one.about.kind, one.about.id) in now
    }


def sentence_of(message: Stored, name: str | None) -> Line:
    """The message in words; a kind this build has no words for says so plainly."""
    build = SENTENCES.get(message.kind)
    return (
        said("This version of Sift can't show what happened here")
        if build is None
        else build(message, name)
    )
