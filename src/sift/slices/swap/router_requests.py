# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's requests for a swap, and an admin's answers to them.

A guest asks, reads their own and withdraws one still waiting; every route reads only the asker's
own, so an id that is somebody else's answers exactly as one that never was. An admin reads every
request and approves or declines it. Each request names its files as its reader may see them, a page
at a time. Approve opens the swap through the one way a swap is opened,
and is refused in the same words as Start when the tunnel cannot host it.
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
from sift.slices.swap.device import DeviceLocked
from sift.slices.swap.handshake import LOCKED, SwapRefused
from sift.slices.swap.requests import (
    LISTED,
    MOST_FILES,
    NO_REQUEST,
    RequestMissing,
    RequestRefused,
    ShownRequest,
    SwapRequests,
    guest_phase,
    phase_of,
)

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

GuestState = Literal[
    "waiting", "expired", "withdrawn", "declined", "open", "moving", "done", "ended"
]
AdminState = Literal[
    "waiting", "expired", "withdrawn", "declined", "emptied", "open", "moving", "done", "ended"
]


class AskForSwap(Wire):
    """The files a guest asks for; any they may not see is left out, as a missing one is."""

    asset_ids: list[FileId] = Field(min_length=1, max_length=MOST_FILES)


class ApproveRequest(Wire):
    """The tunnel the swap is opened through, chosen beside Approve as it is beside Start."""

    tunnel_id: str = Field(min_length=1, max_length=64)


class RequestedFile(Wire):
    """One file of a request: its name now, null where it has none, the token of its picture, and
    whether the guest who asked may still see it."""

    id: str
    media_type: str
    name: str | None = None
    art: str | None = None
    shared: bool = True


class RequestedFiles(Wire):
    """A page of a request's files its reader may see, and how many there are in all."""

    items: list[RequestedFile]
    total: int


class MySwapRequest(Wire):
    """One of the asker's own requests: its state, the first page of its files they may see now and
    how many there are, and while the swap waits for their Sift, its token; once their Sift has
    joined, the code."""

    id: str
    asked_at: int
    expires_at: int
    state: GuestState
    files: RequestedFiles
    token: str | None = None
    token_expires: int | None = None
    code: str | None = None


class SwapRequestRow(Wire):
    """A request as an admin reads it: who asked, the first page of the files they asked for, and
    how many of those are no longer shared with them, which come last. A declined one says by
    whom, where History does, and whether that was the reader."""

    id: str
    guest_id: str
    guest_name: str
    asked_at: int
    expires_at: int
    state: AdminState
    files: RequestedFiles
    no_longer_shared: int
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
    if isinstance(error, DeviceLocked):
        return HTTPException(status.HTTP_409_CONFLICT, LOCKED)
    return HTTPException(status.HTTP_409_CONFLICT, str(error))


def _files(shown: ShownRequest) -> RequestedFiles:
    return RequestedFiles(
        items=[
            RequestedFile(
                id=one.id, media_type=one.media_type, name=one.name, art=one.art, shared=one.shared
            )
            for one in shown.files
        ],
        total=shown.total,
    )


def _mine(requests: SwapRequests, shown: ShownRequest) -> MySwapRequest:
    one = shown.request
    token, code, expires = requests.handed(one)
    return MySwapRequest(
        id=one.id,
        asked_at=one.asked_at,
        expires_at=one.expires_at,
        state=guest_phase(phase_of(one, requests.now())),  # type: ignore[arg-type]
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
    """A guest asks for these files to be swapped into their own Sift; an admin must approve."""
    pace = pace_of(request, _REQUESTS_PACE, per_second=REQUESTS_PER_SECOND, burst=REQUESTS_BURST)
    refused = too_fast(pace, viewer.id)
    if refused is not None:
        raise refused
    try:
        asked = await requests.ask(viewer, body.asset_ids)
    except RequestRefused as error:
        raise refusal(error) from None
    ((shown,), _total) = await requests.mine(access, viewer, only=asked)
    return _mine(requests, shown)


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
    """Open a swap holding the files the guest may still see, through the chosen tunnel."""
    await _approve(requests, viewer, request_id, body.tunnel_id, key)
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
    requests: SwapRequests, viewer: Viewer, request_id: str, tunnel_id: str, key: bytes | None
) -> None:
    try:
        await requests.approve(viewer, request_id, tunnel_id=tunnel_id, master_key=key)
    except (RequestMissing, RequestRefused, SwapRefused, DeviceLocked) as error:
        raise refusal(error) from None


async def host_tunnel(tunnels: TunnelStore) -> str | None:
    """The tunnel Start offers first: the first that can host, else the first there is."""
    every = await tunnels.list()
    chosen = next((one for one in every if one.can_host is True), every[0] if every else None)
    return None if chosen is None else chosen.id


Answer = Callable[[Viewer, str], Awaitable[None]]


def answers(
    requests: Callable[[], SwapRequests],
    tunnels: Callable[[], TunnelStore],
    key_of: Callable[[str], bytes | None],
) -> tuple[Answer, Answer]:
    """Approve and Decline as a message's row presses them, by the request the message is about.
    Approve has no chooser there, so it opens through the tunnel Start would offer first."""

    async def approve(viewer: Viewer, request_id: str) -> None:
        tunnel_id = await host_tunnel(tunnels())
        if tunnel_id is None:
            raise HTTPException(status.HTTP_409_CONFLICT, NO_TUNNELS)
        await _approve(requests(), viewer, request_id, tunnel_id, key_of(viewer.id))

    async def decline(viewer: Viewer, request_id: str) -> None:
        try:
            await requests().decline(viewer, request_id)
        except (RequestMissing, RequestRefused) as error:
            raise refusal(error) from None

    return approve, decline
