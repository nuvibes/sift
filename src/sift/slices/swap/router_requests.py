# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's requests for a swap, and an admin's answers to them.

A guest asks, reads their own and withdraws one still waiting; every route reads only the asker's
own, so an id that is somebody else's answers exactly as one that never was. An admin reads every
request and approves or declines it. Each request names its files and things as its reader may see
them, a page at a time, and to an admin which of its files the guest was sent before. Approve
opens the swap through the one way a swap is opened, and is refused in the same words as Start
when the tunnel cannot host it.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response, status
from pydantic import Field

from sift.kernel import wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.front_door import Pace, pace_of, too_fast
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.tunnels import TunnelStore
from sift.kernel.wire import Wire
from sift.kernel.wiring import Part, part_of
from sift.slices.auth import csrf_protect, current_viewer, master_key, require_admin
from sift.slices.swap.handshake import SwapRefused
from sift.slices.swap.requests import (
    LISTED,
    MOST_FILES,
    MOST_THINGS,
    NO_REQUEST,
    AskedFile,
    RequestMissing,
    RequestRefused,
    SentFile,
    ShownRequest,
    SwapRequests,
    phase_of,
)
from sift.slices.swap.sent_to_guests import GUESTS_A_PAGE

router = APIRouter(tags=["swap"])

REQUESTS: Part[SwapRequests] = Part("swap_requests")

#: Said where Approve has no tunnel to open the swap through, as the Start screen says it.
NO_TUNNELS = (
    "A swap goes through a tunnel, so the other person never sees your home's address. You don't "
    "have a tunnel yet, so import one in Settings > Sites and Tunnels."
)

#: Requests one guest may send: one every ten seconds without pause, with a burst of thirty. Each is
#: a row kept and a message to every admin, so nobody asking by hand meets it.
REQUESTS_PER_SECOND, REQUESTS_BURST = 0.1, 30
_REQUESTS_PACE: Part[Pace] = Part("swap_requests_pace")

Limit = Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)]
Offset = Annotated[int, Query(ge=0)]
RequestId = Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[0-9A-Za-z]+$")]
FileId = Annotated[str, Field(min_length=1, max_length=64)]
UserId = Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[0-9A-Za-z]+$")]
ThingKind = Literal["person", "site", "tag", "folder", "collection", "photo_set", "song"]

#: `emptied` is a request an older Sift ended with nothing left to send; none is ended so now.
State = Literal[
    "waiting", "expired", "withdrawn", "declined", "emptied", "open", "moving", "done", "ended"
]


class AskedThing(Wire):
    """One thing a guest asks for: every file of it they may see when an admin approves."""

    kind: ThingKind
    id: FileId


class AskForSwap(Wire):
    """The files and things a guest asks for; any they may not see is left out, as a missing one
    is."""

    asset_ids: list[FileId] = Field(default=[], max_length=MOST_FILES)
    things: list[AskedThing] = Field(default=[], max_length=MOST_THINGS)


class ApproveRequest(Wire):
    """The tunnel the swap is opened through, chosen beside Approve as it is beside Start, and
    whether the files the guest was already sent go again."""

    tunnel_id: str = Field(min_length=1, max_length=64)
    send_again: bool = False


class RequestedFile(Wire):
    """One file or thing of a request: its kind (`asset` for a file), its name now, null where it
    has none, a file's kind of media and the token of its picture, whether the guest who asked
    may still see it, and for a thing how many files of it that guest may see now."""

    id: str
    kind: str = "asset"
    media_type: str | None = None
    name: str | None = None
    art: str | None = None
    shared: bool = True
    files: int | None = None


class RequestedFiles(Wire):
    """A page of what a request asks for that its reader may see, and how much there is in all."""

    items: list[RequestedFile]
    total: int


class SentBefore(RequestedFile):
    """A file a guest was sent in an earlier swap, and when."""

    sent_at: int


class SentFiles(Wire):
    """A page of files a guest was sent, newest first, and how many there are."""

    items: list[SentBefore]
    total: int


class GuestSent(Wire):
    """A guest who was sent files in swaps their requests opened: how many of those files the
    reader may see, when the last of them was sent, and how many requests of theirs are kept."""

    guest_id: str
    guest_name: str
    files: int
    newest: int
    requests: int


class GuestsSent(Wire):
    """A page of the guests who were sent files, and how many guests that is."""

    items: list[GuestSent]
    total: int


class MySwapRequest(Wire):
    """One of the asker's own requests: its state, the first page of its files they may see now and
    how many there are, and while the swap waits for their Sift, its token; once their Sift has
    joined, the code."""

    id: str
    asked_at: int
    expires_at: int
    state: State
    files: RequestedFiles
    token: str | None = None
    token_expires: int | None = None
    code: str | None = None
    #: On the answer to asking alone: how much of what was chosen already waited in another
    #: request of the asker, and so is not in this one.
    already_waiting: int = 0


class SwapRequestRow(Wire):
    """A request as an admin reads it: who asked, the first page of what they asked for, how much
    of that is no longer shared with them, which comes last, how many of the files it stands for
    they were sent before, and how many things they asked for have been deleted since. A declined
    one says by whom, where History does, and whether that was the reader."""

    id: str
    guest_id: str
    guest_name: str
    asked_at: int
    expires_at: int
    state: State
    files: RequestedFiles
    no_longer_shared: int
    already_sent: int = 0
    deleted_things: int = 0
    session_id: str | None
    declined_by: str | None = None
    declined_by_you: bool = False


class MySwapRequests(Wire):
    """A page of the asker's own requests, and how many they have."""

    items: list[MySwapRequest]
    total: int


class SwapRequestRows(Wire):
    """A page of every guest's requests, and how many there are."""

    items: list[SwapRequestRow]
    total: int


def the_requests(request: Request) -> SwapRequests:
    """The requests' service, as a route is handed it."""
    return part_of(request, REQUESTS)


def refusal(error: Exception) -> HTTPException:
    """A request's refusal as the answer a screen shows."""
    if isinstance(error, RequestMissing):
        return HTTPException(status.HTTP_404_NOT_FOUND, NO_REQUEST)
    return HTTPException(status.HTTP_409_CONFLICT, str(error))


def _file(one: AskedFile) -> dict[str, object]:
    return {
        "id": one.id,
        "kind": one.kind,
        "media_type": one.media_type,
        "name": one.name,
        "art": one.art,
        "shared": one.shared,
        "files": one.files,
    }


def _files(shown: ShownRequest) -> RequestedFiles:
    return RequestedFiles(
        items=[RequestedFile(**_file(one)) for one in shown.files],  # type: ignore[arg-type]
        total=shown.total,
    )


def _sent(found: tuple[list[SentFile], int]) -> SentFiles:
    files, total = found
    return SentFiles(
        items=[
            SentBefore(**_file(one.file), sent_at=one.sent_at)  # type: ignore[arg-type]
            for one in files
        ],
        total=total,
    )


def _mine(requests: SwapRequests, shown: ShownRequest) -> MySwapRequest:
    one = shown.request
    token, code, expires = requests.handed(one)
    return MySwapRequest(
        id=one.id,
        asked_at=one.asked_at,
        expires_at=one.expires_at,
        state=phase_of(one, requests.now()),  # type: ignore[arg-type]
        files=_files(shown),
        token=token,
        token_expires=expires,
        code=code,
    )


def _row(requests: SwapRequests, admin: Viewer, shown: ShownRequest) -> SwapRequestRow:
    one, by = shown.request, shown.declined_by
    return SwapRequestRow(
        id=one.id,
        guest_id=one.user_id,
        guest_name=one.username,
        asked_at=one.asked_at,
        expires_at=one.expires_at,
        state=phase_of(one, requests.now()),  # type: ignore[arg-type]
        files=_files(shown),
        no_longer_shared=shown.unshared,
        already_sent=shown.sent,
        deleted_things=shown.deleted,
        session_id=one.session_id,
        declined_by=None if by is None else by.name,
        declined_by_you=by is not None and by.id == admin.id,
    )


@router.post("/swap/requests", dependencies=[Depends(csrf_protect)])
async def ask_for_swap(
    body: AskForSwap,
    request: Request,
    requests: Annotated[SwapRequests, Depends(the_requests)],
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> MySwapRequest:
    """A guest asks for these files and things to be swapped into their own Sift; an admin must
    approve, and each thing is sent as it is then."""
    pace = pace_of(request, _REQUESTS_PACE, per_second=REQUESTS_PER_SECOND, burst=REQUESTS_BURST)
    refused = too_fast(pace, viewer.id)
    if refused is not None:
        raise refused
    try:
        things = [(one.kind, one.id) for one in body.things]
        asked, waiting = await requests.ask(viewer, body.asset_ids, things)
    except RequestRefused as error:
        raise refusal(error) from None
    ((shown,), _total) = await requests.mine(access, viewer, only=asked)
    return _mine(requests, shown).model_copy(update={"already_waiting": waiting})


@router.get("/swap/requests/mine")
async def my_swap_requests(
    requests: Annotated[SwapRequests, Depends(the_requests)],
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
    limit: Limit = LISTED,
    offset: Offset = 0,
) -> MySwapRequests:
    """The asker's own requests, newest first, a page at a time."""
    found, total = await requests.mine(access, viewer, limit=limit, offset=offset)
    return MySwapRequests(items=[_mine(requests, one) for one in found], total=total)


@router.get("/swap/requests/{request_id}/files")
async def files_of_a_swap_request(
    request_id: RequestId,
    requests: Annotated[SwapRequests, Depends(the_requests)],
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
    offset: Offset = 0,
) -> RequestedFiles:
    """The next page of a request's files: any request's for an admin, the asker's own otherwise."""
    try:
        return _files(await requests.files(access, viewer, request_id, offset))
    except RequestMissing as error:
        raise refusal(error) from None


@router.get("/swap/requests/{request_id}/sent")
async def sent_before_of_a_swap_request(
    request_id: RequestId,
    requests: Annotated[SwapRequests, Depends(the_requests)],
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    offset: Offset = 0,
) -> SentFiles:
    """The files of a request its guest was sent in an earlier swap, a page at a time."""
    try:
        return _sent(await requests.sent_before(access, viewer, request_id, offset))
    except RequestMissing as error:
        raise refusal(error) from None


@router.get("/swap/sent")
async def guests_sent_files(
    requests: Annotated[SwapRequests, Depends(the_requests)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    limit: Limit = GUESTS_A_PAGE,
    offset: Offset = 0,
) -> GuestsSent:
    """The guests who were sent files in swaps their requests opened, the newest sending first."""
    found, total = await requests.guests_sent(viewer, limit=limit, offset=offset)
    return GuestsSent(
        items=[
            GuestSent(
                guest_id=one.id,
                guest_name=one.username,
                files=one.files,
                newest=one.newest,
                requests=one.requests,
            )
            for one in found
        ],
        total=total,
    )


@router.get("/swap/sent/{guest_id}")
async def files_sent_to_a_guest(
    guest_id: UserId,
    requests: Annotated[SwapRequests, Depends(the_requests)],
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    offset: Offset = 0,
) -> SentFiles:
    """Every file one guest was sent, newest first, a page at a time."""
    return _sent(await requests.sent_to_guest(access, viewer, guest_id, offset))


@router.post(
    "/swap/requests/{request_id}/withdraw",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def withdraw_swap_request(
    request_id: RequestId,
    requests: Annotated[SwapRequests, Depends(the_requests)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> Response:
    """Withdraw one of the asker's own requests while it waits."""
    try:
        await requests.withdraw(viewer, request_id)
    except (RequestMissing, RequestRefused) as error:
        raise refusal(error) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/swap/requests")
async def swap_requests(
    requests: Annotated[SwapRequests, Depends(the_requests)],
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    limit: Limit = LISTED,
    offset: Offset = 0,
) -> SwapRequestRows:
    """Every guest's requests, waiting first, a page at a time."""
    found, total = await requests.every(access, viewer, limit=limit, offset=offset)
    return SwapRequestRows(items=[_row(requests, viewer, one) for one in found], total=total)


@router.post("/swap/requests/{request_id}/approve", dependencies=[Depends(csrf_protect)])
async def approve_swap_request(
    request_id: RequestId,
    body: ApproveRequest,
    requests: Annotated[SwapRequests, Depends(the_requests)],
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    key: Annotated[bytes | None, Depends(master_key)],
) -> SwapRequestRow:
    """Open a swap holding the files the guest may still see, through the chosen tunnel. The
    files the guest was already sent are left out unless `send_again`."""
    await _approve(requests, viewer, request_id, body.tunnel_id, key, send_again=body.send_again)
    ((shown,), _total) = await requests.every(access, viewer, only=request_id)
    return _row(requests, viewer, shown)


@router.post(
    "/swap/requests/{request_id}/decline",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def decline_swap_request(
    request_id: RequestId,
    requests: Annotated[SwapRequests, Depends(the_requests)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Response:
    """Decline a waiting request; the guest is told it was declined and nothing more."""
    try:
        await requests.decline(viewer, request_id)
    except (RequestMissing, RequestRefused) as error:
        raise refusal(error) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/swap/requests/{request_id}/decline/undo",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def undo_declining_swap_request(
    request_id: RequestId,
    requests: Annotated[SwapRequests, Depends(the_requests)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Response:
    """Put a declined request back to waiting, with the files and the last day it had."""
    try:
        await requests.put_back(viewer, request_id)
    except (RequestMissing, RequestRefused) as error:
        raise refusal(error) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _approve(
    requests: SwapRequests,
    viewer: Viewer,
    request_id: str,
    tunnel_id: str,
    key: bytes | None,
    *,
    send_again: bool = False,
) -> None:
    try:
        await requests.approve(
            viewer, request_id, tunnel_id=tunnel_id, master_key=key, send_again=send_again
        )
    except (RequestMissing, RequestRefused, SwapRefused) as error:
        raise refusal(error) from None


def default_cannot_host(name: str) -> str:
    """Said where Approve has no chooser and the default tunnel cannot start a swap."""
    return (
        f"Your default tunnel, {name}, can't start a swap. Approve this request on the Swaps "
        "screen, where you can choose another tunnel."
    )


async def host_tunnel(tunnels: TunnelStore, default: str | None = None) -> str | None:
    """The tunnel a swap starts on where nobody chooses one: the default for swaps, else the
    first that can host, else the first there is. A default that cannot host is refused by
    name: another tunnel is never taken in its place unseen."""
    every = await tunnels.list()
    mine = next((one for one in every if one.id == default), None) if default else None
    if mine is not None:
        if mine.can_host is False:
            raise HTTPException(status.HTTP_409_CONFLICT, default_cannot_host(mine.name))
        return mine.id
    chosen = next((one for one in every if one.can_host is True), every[0] if every else None)
    return None if chosen is None else chosen.id


Answer = Callable[[Viewer, str], Awaitable[None]]


def answers(
    requests: Callable[[], SwapRequests],
    tunnels: Callable[[], TunnelStore],
    key_of: Callable[[str], bytes | None],
    default: Callable[[], Awaitable[str | None]],
) -> tuple[Answer, Answer]:
    """Approve and Decline as a message's row presses them, by the request the message is about.
    Approve has no chooser there, so it opens through the tunnel Start would offer first, and
    leaves out the files the guest was already sent."""

    async def approve(viewer: Viewer, request_id: str) -> None:
        tunnel_id = await host_tunnel(tunnels(), await default())
        if tunnel_id is None:
            raise HTTPException(status.HTTP_409_CONFLICT, NO_TUNNELS)
        await _approve(requests(), viewer, request_id, tunnel_id, key_of(viewer.id))

    async def decline(viewer: Viewer, request_id: str) -> None:
        try:
            await requests().decline(viewer, request_id)
        except (RequestMissing, RequestRefused) as error:
            raise refusal(error) from None

    return approve, decline
