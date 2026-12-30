# SPDX-License-Identifier: AGPL-3.0-or-later
"""A User's own messages: the list, the unread count, and marking, removing and answering one.

Every route reads the asker's own list through the one statement that leaves out what they may not
be shown now, so an id that is somebody else's, gone, or about a thing taken back answers exactly
as an id that never was.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response, status

from sift.kernel import messages
from sift.kernel.access import Viewer
from sift.kernel.db import Database
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.wire import HistoryPiece, Wire, pieces_of
from sift.kernel.wiring import DATABASE, part_of
from sift.slices.auth import csrf_protect, current_viewer
from sift.slices.messages.sentences import (
    ACTIONS,
    held_by,
    listed_of,
    members_named,
    names_of,
    placed,
    sentence_of,
    things_of,
)

router = APIRouter(prefix="/messages", tags=["messages"])

NO_MESSAGE = "Sift couldn't find that message."

MessageId = Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[0-9A-Za-z]+$")]
ActionId = Annotated[str, Path(min_length=1, max_length=32, pattern=r"^[a-z_]+$")]

#: What answers a press on a message's row, by its kind and the press: bound where it is wired.
Answer = Callable[[Viewer, messages.Stored], Awaitable[None]]
ANSWERS: dict[tuple[str, str], Answer] = {}


class MessageAction(Wire):
    """A press a message offers on its row."""

    id: str
    label: str


class MessageOut(Wire):
    """One message as the reader may see it now, in words built for them."""

    id: str
    kind: str
    at: int
    read: bool
    pieces: list[HistoryPiece]
    #: The sentence as plain words, for a reader that draws no pieces.
    what: str
    #: Each thing the sentence counts, where it stands for several that came together.
    things: list[HistoryPiece]
    #: The heading over `things` where it lists only some of what the sentence counts.
    listed: str
    actions: list[MessageAction]


class MessagesPage(Wire):
    """A page of the reader's messages, newest first, with how many there are and are unread."""

    messages: list[MessageOut]
    total: int
    unread: int
    offset: int


class UnreadCount(Wire):
    """How many of the reader's messages are unread, counted over what they may be shown now."""

    unread: int


def _database(request: Request) -> Database:
    return part_of(request, DATABASE)


def _reader(viewer: Viewer) -> messages.Reader:
    return messages.Reader(
        user_id=viewer.id, is_admin=viewer.is_admin, hidden_open=viewer.show_hidden
    )


def _missing() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, NO_MESSAGE)


@router.get("")
async def list_messages(
    viewer: Annotated[Viewer, Depends(current_viewer)],
    database: Annotated[Database, Depends(_database)],
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 10,
) -> MessagesPage:
    """A page of the asker's own messages, newest first."""
    reader = _reader(viewer)
    found = await messages.shown(database, reader, limit=limit, offset=offset)
    page = await placed(database, reader, found.messages)
    page = await messages.with_members(database, reader, page)
    names = await names_of(database, page)
    held = await held_by(viewer, page)
    members = await members_named(database, page)
    out = []
    for one in page:
        line = sentence_of(one, names.get(one.id), held.get(one.id, ()))
        things = things_of(one, names, members)
        out.append(
            MessageOut(
                id=one.id,
                kind=one.kind,
                at=one.at,
                read=one.read_at is not None,
                pieces=pieces_of(line),
                what="".join(piece.text for piece in line),
                things=pieces_of(things),
                listed=listed_of(one, things),
                actions=[
                    MessageAction(id=act.id, label=act.label) for act in ACTIONS.get(one.kind, ())
                ],
            )
        )
    return MessagesPage(messages=out, total=found.total, unread=found.unread, offset=offset)


@router.get("/unread")
async def unread_count(
    viewer: Annotated[Viewer, Depends(current_viewer)],
    database: Annotated[Database, Depends(_database)],
) -> UnreadCount:
    """How many of the asker's messages are unread: the envelope's number."""
    return UnreadCount(unread=(await messages.shown(database, _reader(viewer), limit=1)).unread)


@router.post("/read", status_code=status.HTTP_204_NO_CONTENT)
async def read_every_message(
    viewer: Annotated[Viewer, Depends(current_viewer)],
    database: Annotated[Database, Depends(_database)],
    _: Annotated[None, Depends(csrf_protect)] = None,
) -> Response:
    """Mark all of the asker's messages read."""
    await messages.mark_all_read(database, _reader(viewer))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{message_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def read_message(
    message_id: MessageId,
    viewer: Annotated[Viewer, Depends(current_viewer)],
    database: Annotated[Database, Depends(_database)],
    _: Annotated[None, Depends(csrf_protect)] = None,
) -> Response:
    """Mark one of the asker's messages read."""
    if await messages.mark_read(database, _reader(viewer), message_id) is None:
        raise _missing()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{message_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_message(
    message_id: MessageId,
    viewer: Annotated[Viewer, Depends(current_viewer)],
    database: Annotated[Database, Depends(_database)],
    _: Annotated[None, Depends(csrf_protect)] = None,
) -> Response:
    """Remove one of the asker's messages."""
    if not await messages.remove(database, _reader(viewer), message_id):
        raise _missing()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{message_id}/answers/{action}", status_code=status.HTTP_204_NO_CONTENT)
async def answer_message(
    message_id: MessageId,
    action: ActionId,
    viewer: Annotated[Viewer, Depends(current_viewer)],
    database: Annotated[Database, Depends(_database)],
    _: Annotated[None, Depends(csrf_protect)] = None,
) -> Response:
    """Answer one of the asker's messages by a press its kind offers; it is read once answered."""
    reader = _reader(viewer)
    one = await messages.shown(database, reader, limit=1, only=message_id)
    found = one.messages[0] if one.messages else None
    answer = None if found is None else ANSWERS.get((found.kind, action))
    if found is None or answer is None:
        raise _missing()
    await answer(viewer, found)
    await messages.mark_read(database, reader, found.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
