# SPDX-License-Identifier: AGPL-3.0-or-later
"""The swap's routes.

## The session's routes (at the top)

Start, Join, the session read, the code answered, End the swap, and the device id with its
reset.

## The screens' routes (at the foot)

The guest's answer to the offer screen (Take / Skip per person, and the files it unticked), without
which a guest waits at the offer until the session ends; the tunnels a swap can go through,
each with whether it can host one. Every one is admin-only: a swap decides what of the library leaves this device, and a
guest session holds no master key to seal a device key with anyway. Every write is CSRF-checked.

## The manifest's and the receipt's routes (at the very foot)

A page of one group's files, a token read before Join (who it is from, until when; nothing is
dialled), Try now for a guest a tunnel cut off, the receipt of a swap that has ended, and its Undo.

A refusal a person can act on (a tunnel that cannot host, a token that has run out, no tunnel on
the guest's side, keys locked since a restart) answers 409 with the sentence to show, as it is.
"""

from __future__ import annotations

from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from sift.kernel import wiring
from sift.kernel.access import Viewer
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Row
from sift.kernel.jobs import JobQueue
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.tunnels import TUNNELS, TunnelStore
from sift.kernel.wiring import part_of
from sift.slices.auth import csrf_protect, master_key, require_admin
from sift.slices.swap import (
    device,
    receipt,
    receipt_lists,
    router_held_faces,
    router_keep_out,
    router_probe,
    router_requests,
    session_view,
    undo_plan,
    undo_task,
)
from sift.slices.swap.handshake import PASTED_FIELD, rejoin_until
from sift.slices.swap.models import (
    AddedFiles,
    CodeAnswer,
    GroupFiles,
    JoinSwap,
    KeptOutFiles,
    LeftOut,
    LiveState,
    PartnerName,
    PastSwap,
    PastSwaps,
    ReadToken,
    ReceiptFolder,
    ReceiptThings,
    ReceiptWhich,
    RefusedFiles,
    RunningSwap,
    RunningSwaps,
    SessionState,
    SharedFiles,
    StartSwap,
    SwapAgain,
    SwapDevice,
    SwapDirection,
    SwapJoined,
    SwapPartner,
    SwapReceipt,
    SwapSession,
    SwapStarted,
    SwapTunnel,
    SwapWeight,
    TakeOffer,
    TokenRead,
    WeighSwap,
    chosen_list,
)
from sift.slices.swap.requests import SwapRequests
from sift.slices.swap.session import (
    FOLDER_FIELD,
    NO_FOLDER,
    NO_TUNNEL,
    SESSIONS,
    TUNNEL_FIELD,
    LiveFacts,
    SwapRefused,
    SwapSessions,
    Taken,
)
from sift.slices.swap.store import SessionRow
from sift.slices.swap.token import SENTENCE, TokenRefused, parse

router = APIRouter(tags=["swap"])
router.include_router(router_probe.router)
router.include_router(router_requests.router)

# ================================================================================================
# THE SESSION'S ROUTES
# ================================================================================================


def _sessions(request: Request) -> SwapSessions:
    return part_of(request, SESSIONS)


def _refused(error: SwapRefused) -> HTTPException:
    # The part of the form it is about, so the form says it there (the `Sift-Field` header).
    return HTTPException(
        status.HTTP_409_CONFLICT,
        str(error),
        headers={"Sift-Field": error.field} if error.field else None,
    )


def _directions(
    row: SessionRow, facts: LiveFacts | None
) -> tuple[SwapDirection | None, SwapDirection | None]:
    """A swap that sends and receives, as this side's sending and receiving: the row's first
    figures are the host's to the guest, its `back_` figures the guest's to the host."""
    if not row.two_way:
        return None, None
    first = SwapDirection(
        offered_files=row.offered_files,
        wanted_files=row.wanted_files,
        files=row.sent_files,
        bytes=max(row.sent_bytes, 0 if facts is None else facts.moved_bytes),
        wanted_bytes=None if facts is None else facts.wanted_bytes,
        rate_bps=None if facts is None else facts.rate_bps,
        moving=facts is not None and facts.moving,
        received_files=None if facts is None or row.role == "host" else facts.received_files,
        streams=None if facts is None else facts.streams,
        added_files=None if facts is None else facts.added_files,
        done=row.state == "done" if facts is None else facts.finished,
    )
    back = SwapDirection(
        offered_files=row.back_offered,
        wanted_files=row.back_wanted,
        files=row.back_files,
        bytes=max(row.back_bytes, 0 if facts is None else facts.back_moved_bytes),
        wanted_bytes=None if facts is None else facts.back_wanted_bytes,
        rate_bps=None if facts is None else facts.back_rate_bps,
        moving=facts is not None and facts.back_moving,
        received_files=None if facts is None or row.role != "host" else facts.back_received_files,
        streams=None if facts is None else facts.back_streams,
        added_files=None if facts is None else facts.back_added_files,
        # Done once the side receiving has added every file it wanted, never at the last file
        # sent: the adding comes after (`LiveFacts.finished`).
        done=row.state == "done" if facts is None else facts.back_finished,
    )
    if row.only == "receive":
        return None, back
    if row.only == "send":
        return back, None
    return (first, back) if row.role == "host" else (back, first)


def _rate(
    row: SessionRow,
    facts: LiveFacts | None,
    ways: tuple[SwapDirection | None, SwapDirection | None],
) -> int | None:
    """The session's rate: one way's, or in an exchange the sum of the directions still moving."""
    if not row.two_way:
        return row.rate_bps if facts is None or facts.rate_bps is None else facts.rate_bps
    moving = [one.rate_bps for one in ways if one is not None and one.moving and not one.done]
    return sum(rate for rate in moving if rate) or None


def _rejoin_until(
    state: str, started_at: int, cut_off_at: int | None, token_expires: int | None
) -> int | None:
    """Until when a row cut off can be joined again, as its session waits (`waits_until`)."""
    if cut_off_at is None or token_expires is None:
        return None
    return rejoin_until(
        joined=state != "waiting",
        started_at=started_at,
        cut_at=cut_off_at,
        token_expires=token_expires,
    )


async def _tunnel_name(request: Request | None, tunnel_id: str | None) -> str | None:
    """A tunnel's name as Sites and Tunnels says it, or None for one that is gone."""
    if tunnel_id is None or request is None:
        return None
    return next(
        (view.name for view in await _tunnels(request).list() if view.id == tunnel_id), None
    )


async def _name_of(sessions: SwapSessions, device: str | None) -> str | None:
    """The name this side gave a met device. Read every time, never kept with the session: a
    rename shows on the next read."""
    if device is None:
        return None
    return (await sessions.store.partner_names([device])).get(device)


async def _said_of_peer(
    request: Request | None, sessions: SwapSessions, row: SessionRow
) -> tuple[int | None, str | None]:
    """Earlier swaps with this device and the tunnel's name, read once a session and kept: they do
    not change while it runs, and the screen reads the session every second."""
    known = sessions.said.get(row.id)
    if known is not None:
        return known
    before = None
    if row.peer_device is not None:
        before = await sessions.store.swapped_before(row.peer_device, row.id)
    said = (before, await _tunnel_name(request, row.tunnel_id))
    if row.peer_device is not None and row.live:
        sessions.said[row.id] = said
    return said


async def _session_view(
    sessions: SwapSessions, session_id: str, request: Request | None = None
) -> SwapSession:
    row = await sessions.row(session_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sift couldn't find that Swap.")
    facts = sessions.facts(session_id)
    extras = sessions.extras(session_id)
    before, tunnel_name = await _said_of_peer(request, sessions, row)
    peer_name = await _name_of(sessions, row.peer_device)
    for_device = getattr(sessions.live(session_id), "for_device", None)
    sending, receiving = _directions(row, facts)
    # What this side sent is never what it kept.
    landed_here = row.sent_files if row.role == "guest" else row.back_files
    return SwapSession(
        id=row.id,
        short_id=row.short_id,
        role="host" if row.role == "host" else "guest",
        # The table's CHECK is the same list, so a row cannot hold another state. A live row a
        # tunnel cut off is drawn as that, its step kept for when it is joined again.
        state="cut_off"
        if row.live and row.cut_off_at is not None
        else cast(SessionState, row.state),
        code=None if facts is None else facts.code,
        token=None if facts is None else facts.token,
        sentence=SENTENCE if facts is not None and facts.token else None,
        peer_device=row.peer_device,
        offered_files=row.offered_files,
        wanted_files=row.wanted_files,
        sent_files=row.sent_files,
        sent_bytes=max(row.sent_bytes, 0 if facts is None else facts.moved_bytes),
        wanted_bytes=None if facts is None else facts.wanted_bytes,
        rate_bps=_rate(row, facts, (sending, receiving)),
        unwanted_files=0 if facts is None else facts.unwanted,
        received_files=None if facts is None or row.role == "host" else facts.received_files,
        started_at=row.started_at,
        ended_at=row.ended_at,
        end_reason=row.end_reason,
        offer=None if facts is None else facts.screen,
        rejoin_until=_rejoin_until(row.state, row.started_at, row.cut_off_at, row.token_expires)
        if row.live
        else None,
        two_way=row.two_way,
        only="send" if row.only == "send" else "receive" if row.only == "receive" else None,
        answered=facts is not None and facts.answered,
        sending=sending,
        receiving=receiving,
        manifest=None if extras is None else extras.manifest,
        now=None if extras is None else extras.now,
        streams=None if extras is None else extras.streams,
        moving_since=None if extras is None else extras.moving_since,
        token_expires=None if extras is None else extras.token_expires,
        swapped_before=before,
        peer_name=peer_name,
        for_device=for_device,
        for_name=await _name_of(sessions, for_device),
        tunnel_name=tunnel_name,
        refused=[] if extras is None else list(extras.refused),
        refused_count=0 if extras is None else extras.refused_count,
        kept_files=landed_here if extras is None else extras.kept_files,
        kept_bytes=0 if extras is None else extras.kept_bytes,
        retry_at=None if extras is None else extras.retry_at,
        token_missed=extras is not None and extras.token_missed,
        added_files=None if facts is None else facts.added_files,
        finished=row.state == "done" if facts is None else facts.finished,
        ending=facts is not None and facts.ending,
    )


@router.post("/swap/start", dependencies=[Depends(csrf_protect)])
async def start_swap(
    body: StartSwap,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    library: Annotated[LibraryStore, Depends(wiring.library)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    key: Annotated[bytes | None, Depends(master_key)],
) -> SwapStarted:
    """Start a swap: restart the chosen tunnel with a listener, and answer the token. A swap
    that sends and receives names the folder of this library its received files go in."""
    try:
        chosen = chosen_list([one.model_dump() for one in body.chosen])
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    if body.takes and (
        body.dest_folder_id is None or await library.get_folder(body.dest_folder_id) is None
    ):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            NO_FOLDER,
            headers={"Sift-Field": FOLDER_FIELD},
        )
    partner = None if body.for_device is None else await sessions.store.partner(body.for_device)
    if body.for_device is not None and partner is None:
        # Forgotten, or never met: Swap again is only for a device in the list.
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_PARTNER)
    try:
        started = await sessions.start(
            viewer=viewer,
            chosen=chosen,
            tunnel_id=body.tunnel_id,
            share_boxes=body.share_boxes,
            master_key=key,
            two_way=body.takes,
            receive=body.receive,
            dest_folder_id=body.dest_folder_id if body.takes else None,
            for_device=body.for_device,
        )
    except SwapRefused as error:
        raise _refused(error) from None
    return SwapStarted(
        session_id=started.session_id,
        token=started.token.text,
        sentence=SENTENCE,
        expires=started.token.expires,
        for_device=body.for_device,
        for_name=None if partner is None or partner["name"] is None else str(partner["name"]),
    )


@router.post("/swap/join", dependencies=[Depends(csrf_protect)])
async def join_swap(
    body: JoinSwap,
    request: Request,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    library: Annotated[LibraryStore, Depends(wiring.library)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    key: Annotated[bytes | None, Depends(master_key)],
) -> SwapJoined:
    """Join a swap with a pasted token, into a folder of this library, through the tunnel
    chosen beside Join."""
    if await library.get_folder(body.dest_folder_id) is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Choose a folder for the files you receive.",
            headers={"Sift-Field": "dest_folder_id"},
        )
    # A tunnel removed since the chooser was drawn: said as a missing one is, beside the chooser.
    if body.tunnel_id is not None and body.tunnel_id not in {
        view.id for view in await _tunnels(request).list()
    }:
        raise HTTPException(
            status.HTTP_409_CONFLICT, NO_TUNNEL, headers={"Sift-Field": TUNNEL_FIELD}
        )
    try:
        session_id = await sessions.join(
            viewer_id=viewer.id,
            token_text=body.token,
            dest_folder_id=body.dest_folder_id,
            master_key=key,
            tunnel_id=body.tunnel_id,
        )
    except SwapRefused as error:
        raise _refused(error) from None
    return SwapJoined(session_id=session_id)


@router.get("/swap/sessions/{session_id}")
async def swap_session(
    session_id: str,
    request: Request,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwapSession:
    """One session: its state, the code once there is one, the counts and the measured rate, and
    while it runs, its manifest and the file crossing now."""
    return await _session_view(sessions, session_id, request)


@router.post("/swap/sessions/{session_id}/code", dependencies=[Depends(csrf_protect)])
async def answer_code(
    session_id: str,
    body: CodeAnswer,
    request: Request,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwapSession:
    """They match / They don't match. On the host, They match releases the offer; on the guest
    of a swap that sends and receives, the guest's own offer, of what the body chose."""
    if await sessions.row(session_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sift couldn't find that Swap.")
    try:
        chosen = chosen_list([one.model_dump() for one in body.chosen]) if body.chosen else ()
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    try:
        await sessions.answer_code(
            session_id, body.match, viewer=viewer, chosen=chosen, share_boxes=body.share_boxes
        )
    except SwapRefused as error:
        raise _refused(error) from None
    return await _session_view(sessions, session_id, request)


@router.post("/swap/sessions/{session_id}/end", dependencies=[Depends(csrf_protect)])
async def end_swap(
    session_id: str,
    request: Request,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwapSession:
    """End the swap. The other side is told; what has arrived stays."""
    if await sessions.row(session_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sift couldn't find that Swap.")
    await sessions.end(session_id)
    return await _session_view(sessions, session_id, request)


@router.get("/swap/device")
async def swap_device(
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    key: Annotated[bytes | None, Depends(master_key)],
) -> SwapDevice:
    """This install's device id, made the first time it is asked for when the keys are open."""
    known = await device.device_id(sessions.store)
    if known is not None:
        return SwapDevice(device_id=known, locked=key is None)
    if key is None:
        return SwapDevice(device_id=None, locked=True)
    return SwapDevice(device_id=await device.ensure_device(sessions.store, sessions.secrets, key))


@router.post("/swap/device/reset", dependencies=[Depends(csrf_protect)])
async def reset_swap_device(
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    key: Annotated[bytes | None, Depends(master_key)],
) -> SwapDevice:
    """Reset device id: a new key and a new id. Refused while a swap is running."""
    if sessions.any_live():
        raise HTTPException(
            status.HTTP_409_CONFLICT, "End the Swap before you reset your device ID."
        )
    try:
        return SwapDevice(device_id=await device.reset(sessions.store, sessions.secrets, key))
    except device.DeviceLocked as error:
        raise _refused(error) from None


# ================================================================================================
# THE SCREENS' ROUTES
# ================================================================================================


def _tunnels(request: Request) -> TunnelStore:
    return part_of(request, TUNNELS)


router.include_router(router_keep_out.router)


@router.post("/swap/sessions/{session_id}/take", dependencies=[Depends(csrf_protect)])
async def take_offer(
    session_id: str,
    body: TakeOffer,
    request: Request,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwapSession:
    """Take these: the answer to the other side's offer (the guest's, and the host's in a swap
    that sends and receives). What is taken starts arriving."""
    if await sessions.row(session_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sift couldn't find that Swap.")
    try:
        await sessions.take(session_id, _taken(sessions, session_id, body))
    except SwapRefused as error:
        raise _refused(error) from None
    return await _session_view(sessions, session_id, request)


def _taken(sessions: SwapSessions, session_id: str, body: TakeOffer) -> Taken:
    """The answer as the session takes it, whole groups skipped included; 422 for a group the
    offer does not have."""
    taken = Taken(
        skipped=frozenset(body.skipped),
        unticked=frozenset(body.unticked),
        ticked=frozenset(body.ticked),
    )
    try:
        return sessions.with_groups(session_id, taken, body.skipped_groups)
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None


@router.post("/swap/sessions/{session_id}/weigh", dependencies=[Depends(csrf_protect)])
async def weigh_answer(
    session_id: str,
    body: TakeOffer,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwapWeight:
    """What this answer to the offer would bring, before Take these is pressed: the files and the
    bytes, by the same rule the answer itself is made by. Changes nothing."""
    if await sessions.row(session_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sift couldn't find that Swap.")
    try:
        files, size, room = await sessions.weigh_answer(
            session_id, _taken(sessions, session_id, body)
        )
    except SwapRefused as error:
        raise _refused(error) from None
    return SwapWeight(files=files, bytes=size, room=room)


@router.post("/swap/weigh", dependencies=[Depends(csrf_protect)])
async def weigh_picks(
    body: WeighSwap,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwapWeight:
    """What the picks would offer, as files and bytes, before Start: read as this admin with
    Hidden open, through the same read the offer makes, so the figure is the offer's. A POST
    because the picks are a body (up to `MAX_CHOSEN` of them); it changes nothing."""
    try:
        chosen = chosen_list([one.model_dump() for one in body.chosen])
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    weight = await sessions.weigh(viewer, chosen)
    return SwapWeight(
        files=weight.files,
        bytes=weight.bytes,
        left_out=[
            LeftOut(kind=one.kind, id=one.id, name=one.name, mark=one.mark, files=one.files)
            for one in weight.left_out
        ],
        left_out_other=weight.left_out_other,
        left_out_file=weight.left_out_file,
        groups=list(weight.groups),
        learns=weight.learns,
        too_long=list(weight.too_long),
    )


@router.post("/swap/weigh/left-out", dependencies=[Depends(csrf_protect)])
async def left_out_of_picks(
    body: WeighSwap,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
) -> KeptOutFiles:
    """A page of the files the picks leave out by a mark on something else, each by name with what
    keeps it out: what the count under the figure opens. A POST for the reason `weigh_picks` is."""
    try:
        chosen = chosen_list([one.model_dump() for one in body.chosen])
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    return await sessions.left_out_files(viewer, chosen, offset=offset, limit=limit)


@router.get("/swap/tunnels")
async def swap_tunnels(
    tunnels: Annotated[TunnelStore, Depends(_tunnels)],
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> list[SwapTunnel]:
    """Every tunnel, with whether it can host a swap: yes, no, or not tried yet.

    Every tunnel rather than only the ones that can: whether one can is learned by starting a swap
    on it, so a tunnel nobody has tried is a real choice and the screen marks it as untried."""
    return [
        SwapTunnel(
            id=view.id,
            name=view.name,
            can_host=view.can_host,
            # Only while it is up, as Sites and Tunnels says it: the server a tunnel that is not
            # connected was last on is not where a swap would go.
            endpoint=view.endpoint if view.up else None,
            rate_bps=await sessions.store.last_rate(view.id),
        )
        for view in await tunnels.list()
    ]


@router.get("/swap/partners")
async def swap_partners(
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> list[SwapPartner]:
    """The devices met in a swap whose code both people said matches, the last met first."""
    return [_partner(row) for row in await sessions.store.partners()]


@router.get("/swap/partners/{device}/again")
async def swap_again(
    device: str,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwapAgain:
    """The choices Swap again with this device starts from: the way and the offer of the last
    swap with it. The start itself is `/swap/start` with `for_device`, so only that device may join."""
    partner = await sessions.store.partner(device)
    row = None if partner is None else await sessions.store.last_with(device)
    if partner is None or row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_PARTNER)
    return SwapAgain(
        device=device,
        name=None if partner["name"] is None else str(partner["name"]),
        way=_way_again(row),
        # What goes along, never a file picked one by one: those are picked again.
        chosen=[one for one in chosen_list(row.chosen) if one.kind != "asset"]
        if row.role == "host"
        else [],
        dest_folder_id=row.dest_folder_id,
        tunnel_id=row.tunnel_id if row.role == "host" else None,
    )


def _way_again(row: SessionRow) -> Literal["send", "receive", "exchange"]:
    """This side's way in a swap like the last one: a guest's way turned round to the host's."""
    if row.role == "host":
        return "receive" if row.only == "receive" else "exchange" if row.two_way else "send"
    return "send" if row.only == "send" else "exchange" if row.two_way else "receive"


@router.put("/swap/partners/{device}", dependencies=[Depends(csrf_protect)])
async def name_swap_partner(
    device: str,
    body: PartnerName,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwapPartner:
    """Give a met device a name, or take its name away."""
    if not await sessions.store.name_partner(device, body.name):
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_PARTNER)
    row = await sessions.store.partner(device)
    if row is None:  # pragma: no cover (forgotten between the two reads)
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_PARTNER)
    return _partner(row)


@router.delete(
    "/swap/partners/{device}",
    dependencies=[Depends(csrf_protect)],
    status_code=status.HTTP_204_NO_CONTENT,
)
async def forget_swap_partner(
    device: str,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> None:
    """Forget a met device: its name and dates go. Its swaps stay in History."""
    if not await sessions.store.forget_partner(device):
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_PARTNER)


_NO_PARTNER = "Sift couldn't find that device."


def _partner(row: Row) -> SwapPartner:
    return SwapPartner(
        device=str(row["device"]),
        name=None if row["name"] is None else str(row["name"]),
        first_at=int(row["first_at"]),
        last_at=int(row["last_at"]),
        swaps=int(row["swaps"]),
    )


router.include_router(router_held_faces.router)


# ================================================================================================
# THE MANIFEST'S AND THE RECEIPT'S ROUTES
# ================================================================================================

#: The most files one page of a group holds.
GROUP_PAGE_MOST = 200


@router.get("/swap/sessions/{session_id}/groups/{key}/files")
async def group_files(
    session_id: str,
    key: str,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=GROUP_PAGE_MOST)] = 100,
) -> GroupFiles:
    """A page of one group's files, in the offer's order: what a group row folds open to past
    the first few the session view carries."""
    if await sessions.row(session_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sift couldn't find that Swap.")
    try:
        files, total = sessions.group_files(session_id, key, offset=offset, limit=limit)
    except SwapRefused as error:
        raise _refused(error) from None
    except KeyError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That group isn't in the offer.") from None
    return GroupFiles(files=files, total=total)


@router.get("/swap/sessions/{session_id}/shared-files")
async def shared_files(
    session_id: str,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
) -> SharedFiles:
    """A page of the offered files under more than one offered person, in the offer's order."""
    if await sessions.row(session_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sift couldn't find that Swap.")
    return session_view.shared_page(sessions.live(session_id), offset=offset, limit=limit)


@router.get("/swap/sessions/{session_id}/refused-files")
async def refused_files(
    session_id: str,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
) -> RefusedFiles:
    """A page of the files that couldn't be imported, with why, past the ones the session names."""
    if await sessions.row(session_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sift couldn't find that Swap.")
    return session_view.refused_page(sessions.live(session_id), offset=offset, limit=limit)


@router.get("/swap/sessions/{session_id}/added-files")
async def added_files(
    session_id: str,
    request: Request,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
) -> AddedFiles:
    """A page of the files this swap has added to your library so far, which stay there."""
    if await sessions.row(session_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sift couldn't find that Swap.")
    return await session_view.added_page(
        sessions.live(session_id), wiring.access(request), viewer, offset=offset, limit=limit
    )


@router.post("/swap/token/read", dependencies=[Depends(csrf_protect)])
async def read_token(
    body: ReadToken,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> TokenRead:
    """Who a pasted token is from and until when it is good, before Join: nothing is dialled, and
    the address inside it is never said."""
    try:
        token = parse(body.token, sessions.now())
    except TokenRefused as error:
        raise _refused(SwapRefused(str(error), field=PASTED_FIELD)) from None
    return TokenRead(
        device_id=token.host_device,
        device_name=await _name_of(sessions, token.host_device),
        expires=token.expires,
        swapped_before=await sessions.store.swapped_before(token.host_device, ""),
    )


@router.post("/swap/sessions/{session_id}/retry", dependencies=[Depends(csrf_protect)])
async def retry_swap(
    session_id: str,
    request: Request,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwapSession:
    """Try now: the guest of a swap a tunnel cut off dials again immediately."""
    if await sessions.row(session_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sift couldn't find that Swap.")
    try:
        sessions.try_now(session_id)
    except SwapRefused as error:
        raise _refused(error) from None
    return await _session_view(sessions, session_id, request)


async def _receipt_view(
    request: Request,
    sessions: SwapSessions,
    library: LibraryStore,
    viewer: Viewer,
    session_id: str,
) -> SwapReceipt:
    row = await sessions.row(session_id)
    if row is None or row.live:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This Swap doesn't have a receipt yet.")
    kept = await receipt.read(sessions.store.database, session_id)
    folder = None if row.folder_id is None else await library.get_folder(row.folder_id)
    shown = receipt.view(
        row,
        kept,
        folder=None
        if folder is None
        else ReceiptFolder(id=folder.id, path=folder.rel_path or folder.name),
        tunnel=await _tunnel_name(request, row.tunnel_id),
        device_name=await _name_of(sessions, row.peer_device),
        undoing=await undo_plan.mark_of(sessions.store.database, session_id) is not None,
    )
    if kept is not None and kept.lists.rows:
        shown.listed = await receipt_lists.heads(
            sessions.store.database,
            wiring.access(request),
            viewer,
            kept.lists,
            refused=shown.refused,
            undo=kept.undo,
        )
    return shown


@router.get("/swap/receipts/{session_id}")
async def swap_receipt(
    session_id: str,
    request: Request,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    library: Annotated[LibraryStore, Depends(wiring.library)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwapReceipt:
    """A swap that has ended, signed: what landed or was sent per group and how it was filed, where,
    how long, how fast, and whether it was undone. What History opens for a swap."""
    return await _receipt_view(request, sessions, library, viewer, session_id)


@router.get("/swap/receipts/{session_id}/listed/{which}")
async def swap_receipt_listed(
    session_id: str,
    which: ReceiptWhich,
    request: Request,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
) -> ReceiptThings:
    """A page of the files, People or Sites one of a receipt's counts stands for, by name."""
    row = await sessions.row(session_id)
    if row is None or row.live:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This Swap doesn't have a receipt yet.")
    kept = await receipt.read(sessions.store.database, session_id)
    if kept is None:
        return ReceiptThings()
    return await receipt_lists.page(
        sessions.store.database,
        wiring.access(request),
        viewer,
        kept.lists,
        which,
        refused=int(kept.body.get("refused", 0) or 0),
        undo=kept.undo,
        offset=offset,
        limit=limit,
    )


@router.get("/swap/running")
async def running_swaps(
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    requests: Annotated[SwapRequests, Depends(router_requests.the_requests)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 25,
) -> RunningSwaps:
    """The swaps started and not ended, whichever admin or browser opened them, newest first, a
    page at a time. Each opens its own screen."""
    rows, total = await sessions.store.running(limit=limit, offset=offset)
    ids = [str(row["id"]) for row in rows]
    # Before it joins, the one device a Swap again is for is known to the running session alone.
    devices = {
        str(row["id"]): row["peer_device"]
        or getattr(sessions.live(str(row["id"])), "for_device", None)
        for row in rows
    }
    names = await sessions.store.partner_names([one for one in devices.values() if one])
    guests = await requests.guests_of(ids)
    swaps = []
    for row, session_id in zip(rows, ids, strict=True):
        guest, cut_off = guests.get(session_id), row["cut_off_at"] is not None
        swaps.append(
            RunningSwap(
                session_id=session_id,
                started_at=int(row["started_at"]),
                role="host" if row["role"] == "host" else "guest",
                two_way=bool(row["two_way"]),
                only=row["only"] if row["only"] in ("send", "receive") else None,
                state="cut_off" if cut_off else cast(LiveState, row["state"]),
                device=devices[session_id],
                device_name=names.get(str(devices[session_id])),
                guest_name=None if guest is None else guest.name,
                rejoin_until=_rejoin_until(
                    row["state"], int(row["started_at"]), row["cut_off_at"], row["token_expires"]
                ),
                retry_at=getattr(sessions.live(session_id), "retry_at", None) if cut_off else None,
            )
        )
    return RunningSwaps(items=swaps, total=total)


@router.get("/swap/past")
async def past_swaps(
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 25,
) -> PastSwaps:
    """The swaps that have ended, newest first, a page at a time: when, with whom, which way, how
    many files and how much, how each ended, and whether it was undone. Each opens its receipt."""
    rows, total = await sessions.store.past(limit=limit, offset=offset)
    names = await sessions.store.partner_names(
        [str(row["peer_device"]) for row in rows if row["peer_device"] is not None]
    )
    swaps = [
        PastSwap(
            session_id=str(row["id"]),
            started_at=int(row["started_at"]),
            ended_at=None if row["ended_at"] is None else int(row["ended_at"]),
            role="host" if row["role"] == "host" else "guest",
            two_way=bool(row["two_way"]),
            only=row["only"] if row["only"] in ("send", "receive") else None,
            device=row["peer_device"],
            device_name=names.get(str(row["peer_device"])),
            files=int(row["sent_files"]),
            bytes=int(row["sent_bytes"]),
            back_files=int(row["back_files"]),
            back_bytes=int(row["back_bytes"]),
            reason=row["end_reason"],
            undone=bool(row["undone"]),
        )
        for row in rows
    ]
    return PastSwaps(swaps=swaps, total=total)


@router.post("/swap/receipts/{session_id}/undo", dependencies=[Depends(csrf_protect)])
async def undo_swap(
    session_id: str,
    request: Request,
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    library: Annotated[LibraryStore, Depends(wiring.library)],
    content: Annotated[ContentStore, Depends(wiring.content)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwapReceipt:
    """Undo this swap: every file it landed goes from the library, and from the disk since they
    sit in the folder the swap made; then the People, Sites and Usernames it made that nothing
    else holds, and what it left staged. Answers at once: what it made is written down and the
    Undo said on History, and a task carries it out, shown on Activity. Once, unless files were
    in use: then again for those."""
    shown = await _receipt_view(request, sessions, library, viewer, session_id)
    if shown.undo is not None and shown.undo.in_use == 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "You already undid this Swap.")
    if shown.undoing:
        await undo_task.resume(queue, sessions)
        raise HTTPException(status.HTTP_409_CONFLICT, BEING_UNDONE)
    if not shown.can_undo:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This Swap didn't add any files to your library, so there's nothing to undo.",
        )
    row = await sessions.row(session_id)
    if row is None:  # pragma: no cover (read just above)
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sift couldn't find that Swap.")
    if not await receipt.begin(sessions.store.database, row, actor_id=viewer.id, content=content):
        raise HTTPException(status.HTTP_409_CONFLICT, BEING_UNDONE)
    await undo_task.start(queue, session_id, actor_id=viewer.id)
    return await _receipt_view(request, sessions, library, viewer, session_id)


#: Said to a second Undo of a swap whose Undo is under way.
BEING_UNDONE = "Sift is still undoing this Swap."
