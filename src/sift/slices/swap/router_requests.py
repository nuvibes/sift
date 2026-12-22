# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's requests for a swap, and an admin's answers to them.

A guest asks, reads their own and withdraws one still waiting; every route reads only the asker's
own, so an id that is somebody else's answers exactly as one that never was. An admin reads every
request and approves or declines it. Approve opens the swap through the one way a swap is opened,
and is refused in the same words as Start when the tunnel cannot host it.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response, status
from pydantic import Field

from sift.kernel.access import Viewer
from sift.kernel.tunnels import TunnelStore
from sift.kernel.wire import Wire
from sift.kernel.wiring import Part, part_of
from sift.slices.auth import csrf_protect, current_viewer, master_key, require_admin
from sift.slices.swap.device import DeviceLocked
from sift.slices.swap.handshake import LOCKED, SwapRefused
from sift.slices.swap.requests import (
    MOST_FILES,
    NO_REQUEST,
    RequestMissing,
    RequestRefused,
    SwapRequest,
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


class MySwapRequest(Wire):
    """One of the asker's own requests: its state, how many of its files they may see now, and
    while the swap waits for their Sift, its token; once their Sift has joined, the code."""

    id: str
    asked_at: int
    expires_at: int
    state: GuestState
    files: int
    token: str | None = None
    token_expires: int | None = None
    code: str | None = None


class SwapRequestRow(Wire):
    """A request as the Swaps page lists it: who asked, the files they may still see, and how many
    they asked for that are no longer shared with them."""

    id: str
    guest_id: str
    guest_name: str
    asked_at: int
    expires_at: int
    state: AdminState
    files: list[str]
    no_longer_shared: int
    session_id: str | None


def _requests(request: Request) -> SwapRequests:
    return part_of(request, REQUESTS)


def refusal(error: Exception) -> HTTPException:
    """A request's refusal as the answer a screen shows."""
    if isinstance(error, RequestMissing):
        return HTTPException(status.HTTP_404_NOT_FOUND, NO_REQUEST)
    if isinstance(error, DeviceLocked):
        return HTTPException(status.HTTP_409_CONFLICT, LOCKED)
    return HTTPException(status.HTTP_409_CONFLICT, str(error))


def _mine(requests: SwapRequests, one: SwapRequest, files: int) -> MySwapRequest:
    token, code, expires = requests.handed(one)
    return MySwapRequest(
        id=one.id,
        asked_at=one.asked_at,
        expires_at=one.expires_at,
        state=guest_phase(phase_of(one, requests.now())),  # type: ignore[arg-type]
        files=files,
        token=token,
        token_expires=expires,
        code=code,
    )


def _row(
    requests: SwapRequests, one: SwapRequest, files: tuple[str, ...], gone: int
) -> SwapRequestRow:
    return SwapRequestRow(
        id=one.id,
        guest_id=one.user_id,
        guest_name=one.username,
        asked_at=one.asked_at,
        expires_at=one.expires_at,
        state=phase_of(one, requests.now()),  # type: ignore[arg-type]
        files=list(files),
        no_longer_shared=gone,
        session_id=one.session_id,
    )


@router.post("/swap/requests", dependencies=[Depends(csrf_protect)])
async def ask_for_swap(
    body: AskForSwap,
    requests: Annotated[SwapRequests, Depends(_requests)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> MySwapRequest:
    """A guest asks for these files to be swapped into their own Sift; an admin must approve."""
    try:
        asked = await requests.ask(viewer, body.asset_ids)
    except RequestRefused as error:
        raise refusal(error) from None
    ((one, files),) = await requests.mine(viewer, only=asked)
    return _mine(requests, one, files)


@router.get("/swap/requests/mine")
async def my_swap_requests(
    requests: Annotated[SwapRequests, Depends(_requests)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> list[MySwapRequest]:
    """The asker's own requests, newest first."""
    return [_mine(requests, one, files) for one, files in await requests.mine(viewer)]


@router.post(
    "/swap/requests/{request_id}/withdraw",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def withdraw_swap_request(
    request_id: RequestId,
    requests: Annotated[SwapRequests, Depends(_requests)],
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
    requests: Annotated[SwapRequests, Depends(_requests)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> list[SwapRequestRow]:
    """Every guest's requests, waiting first."""
    return [_row(requests, one, files, gone) for one, files, gone in await requests.every()]


@router.post("/swap/requests/{request_id}/approve", dependencies=[Depends(csrf_protect)])
async def approve_swap_request(
    request_id: RequestId,
    body: ApproveRequest,
    requests: Annotated[SwapRequests, Depends(_requests)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    key: Annotated[bytes | None, Depends(master_key)],
) -> SwapRequestRow:
    """Open a swap holding the files the guest may still see, through the chosen tunnel."""
    await _approve(requests, viewer, request_id, body.tunnel_id, key)
    ((one, files, gone),) = await requests.every(only=request_id)
    return _row(requests, one, files, gone)


@router.post(
    "/swap/requests/{request_id}/decline",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def decline_swap_request(
    request_id: RequestId,
    requests: Annotated[SwapRequests, Depends(_requests)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Response:
    """Decline a waiting request; the guest is told it was declined and nothing more."""
    try:
        await requests.decline(request_id)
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
            await requests().decline(request_id)
        except (RequestMissing, RequestRefused) as error:
            raise refusal(error) from None

    return approve, decline
