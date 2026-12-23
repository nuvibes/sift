# SPDX-License-Identifier: AGPL-3.0-or-later
"""The routes about getting in: the sign-in code, invites, devices, and the password asked again.

Mounted under the same prefix as the rest of sign-in (`router`), which includes this one.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from sift.kernel import wiring
from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.front_door import HOME_ONLY, came_from_outside
from sift.slices.auth.crypto import hash_token
from sift.slices.auth.errors import (
    CodeAlreadyOn,
    InvalidCredentials,
    MasterKeyCorrupted,
    MasterKeyShared,
    NoMasterKey,
    NoSuchInvite,
    NoSuchUser,
    NotAGuestUser,
)
from sift.slices.auth.models import (
    AgainRequest,
    AgainState,
    BackupCodesResponse,
    CodeOfferResponse,
    CodesResponse,
    CodesTurnOnRequest,
    FailedHour,
    FailedSignInsResponse,
    InviteAcceptRequest,
    InviteLookRequest,
    InviteLookResponse,
    InviteResponse,
    MasterKeyChanged,
    SignedInResponse,
    ViewerResponse,
)
from sift.slices.auth.passwords import PasswordPolicyError
from sift.slices.auth.service import AuthService
from sift.slices.auth.sessions import (
    csrf_protect,
    current_viewer,
    give_device,
    move_session,
    own_sign_in,
    require_admin,
    service_of,
    session_seconds,
    set_session_cookie,
    token_from,
    viewer_response,
)

router = APIRouter(prefix="/auth", tags=["auth"])

Service = Annotated[AuthService, Depends(service_of)]

_LINK_GONE = "That link doesn't work. It may have been used already, or be more than a week old."


def _wrong_password() -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect password.")


def _already_on() -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, "Sign-in codes are already on.")


# --- the password, asked again ---------------------------------------------------------------


Config = Annotated[Settings, Depends(wiring.settings)]


async def _password(service: AuthService, viewer: Viewer, password: str) -> None:
    try:
        await service.password_given(viewer.id, password)
    except InvalidCredentials as exc:
        raise _wrong_password() from exc


async def _moved(
    request: Request, response: Response, settings: Settings, service: AuthService
) -> str:
    """Move the session to a new token once the act has gone through; the new token. Only then,
    since a refusal's answer would not carry the new cookie."""
    try:
        moved = await service.move(token_from(request))
    except InvalidCredentials as exc:
        raise _wrong_password() from exc
    move_session(request, response, settings, moved)
    return moved.session_token


@router.post("/again", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(csrf_protect)])
async def password_again(
    body: AgainRequest,
    request: Request,
    response: Response,
    settings: Config,
    viewer: Annotated[Viewer, Depends(current_viewer)],
    service: Service,
) -> None:
    """Give the password again on this session, so what asks for it goes through for a while.

    The session moves to a new token: the new CSRF token is in the `Sift-Csrf` header."""
    await _password(service, viewer, body.password)
    await _moved(request, response, settings, service)


@router.get("/again")
async def password_given_when(
    request: Request,
    response: Response,
    viewer: Annotated[Viewer, Depends(current_viewer)],
    service: Service,
) -> AgainState:
    """When the password was last given on this session. The desktop app asks it with the window's
    own session before a change to the PC that needs the password given just before it."""
    response.headers["Cache-Control"] = "no-store"
    session = await service.resolve_session_state(token_from(request))
    if session is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not signed in")
    return AgainState(
        admin=viewer.is_admin,
        proved_at=session.proved_at,
        seconds_ago=service.proved_ago(session),
    )


# --- sign-in codes ---------------------------------------------------------------------------


@router.get("/codes")
async def read_codes(
    viewer: Annotated[Viewer, Depends(current_viewer)], service: Service
) -> CodesResponse:
    """Whether the caller has sign-in codes on, and how many backup codes are left."""
    state = await service.codes.state(viewer.id)
    return CodesResponse(on=state.on, backup_codes_left=state.backup_codes_left)


@router.post("/codes/offer", dependencies=[Depends(csrf_protect)])
async def offer_codes(
    body: AgainRequest,
    request: Request,
    response: Response,
    settings: Config,
    viewer: Annotated[Viewer, Depends(own_sign_in)],
    service: Service,
) -> CodeOfferResponse:
    """What an authenticator app scans. Codes are on only once one has been given back."""
    response.headers["Cache-Control"] = "no-store"
    await _password(service, viewer, body.password)
    try:
        username = await service.username_of(viewer.id) or ""
        offered = await service.codes.offer(viewer.id, username, body.password)
    except CodeAlreadyOn as exc:
        raise _already_on() from exc
    await _moved(request, response, settings, service)
    return CodeOfferResponse(address=offered.address, typed=offered.typed)


@router.post("/codes", dependencies=[Depends(csrf_protect)])
async def turn_codes_on(
    body: CodesTurnOnRequest,
    request: Request,
    response: Response,
    settings: Config,
    viewer: Annotated[Viewer, Depends(own_sign_in)],
    service: Service,
) -> BackupCodesResponse:
    """Turn codes on with the first one the app shows; the backup codes are in this reply only."""
    response.headers["Cache-Control"] = "no-store"
    await _password(service, viewer, body.password)
    try:
        made = await service.codes.confirm(
            viewer.id, body.password, body.code, session=hash_token(token_from(request))
        )
    except CodeAlreadyOn as exc:
        raise _already_on() from exc
    if made is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "That code isn't right. Check the time on your phone, then type the newest code.",
        )
    # The row keeps what `confirm` wrote on it as it moves.
    await _moved(request, response, settings, service)
    return BackupCodesResponse(codes=made)


@router.post(
    "/codes/off", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(csrf_protect)]
)
async def turn_codes_off(
    body: AgainRequest,
    request: Request,
    response: Response,
    settings: Config,
    viewer: Annotated[Viewer, Depends(own_sign_in)],
    service: Service,
) -> None:
    """Forget the code and its backup codes. An admin does this only at home."""
    if viewer.is_admin and came_from_outside(request):
        raise HTTPException(status.HTTP_403_FORBIDDEN, HOME_ONLY)
    await _password(service, viewer, body.password)
    await service.codes.turn_off(viewer.id, admin=viewer.is_admin)
    await _moved(request, response, settings, service)


# --- the master key --------------------------------------------------------------------------

_KEY_NOT_CHANGED = (
    "The key that protects your saved cookies and keys couldn't be changed. The old key "
    "still works."
)


@router.post("/master-key", dependencies=[Depends(csrf_protect)])
async def change_master_key(
    body: AgainRequest,
    viewer: Annotated[Viewer, Depends(require_admin)],
    service: Service,
) -> MasterKeyChanged:
    """Seal every saved secret under a new master key, the password given. The front door
    refuses it from outside."""
    try:
        done = await service.change_master_key(viewer.id, body.password)
    except InvalidCredentials as exc:
        raise _wrong_password() from exc
    except (NoMasterKey, MasterKeyShared, MasterKeyCorrupted) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, _KEY_NOT_CHANGED) from exc
    return MasterKeyChanged(sealed=done.sealed, unreadable=done.unreadable)


# --- devices ---------------------------------------------------------------------------------


@router.get("/sessions")
async def list_sessions(
    request: Request,
    viewer: Annotated[Viewer, Depends(own_sign_in)],
    service: Service,
) -> list[SignedInResponse]:
    """Where the caller is signed in."""
    return [
        SignedInResponse(
            id=one.id,
            kind=one.kind,
            since=one.since,
            last_seen=one.last_seen,
            current=one.current,
            outside=one.outside,
            name=one.name,
        )
        for one in await service.signed_in(viewer.id, token_from(request))
    ]


@router.delete(
    "/sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def end_session(
    session_id: str,
    viewer: Annotated[Viewer, Depends(own_sign_in)],
    service: Service,
) -> None:
    """Sign the caller out of one of their own devices."""
    if not await service.end_session(viewer.id, session_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "that device isn't signed in")


@router.post(
    "/users/{user_id}/sign-out",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def sign_out_user(
    user_id: str, admin: Annotated[Viewer, Depends(require_admin)], service: Service
) -> None:
    """End every session a guest has. Their password still works."""
    del admin
    try:
        await service.sign_out_user(user_id)
    except NoSuchUser as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "there's no such user") from exc
    except NotAGuestUser as exc:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "you can only manage guest users here"
        ) from exc


@router.post(
    "/sign-out-everyone",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def sign_out_everyone(
    request: Request, admin: Annotated[Viewer, Depends(require_admin)], service: Service
) -> None:
    """End every session but this one, every invite link and every open Hidden."""
    await service.sign_everyone_out(admin.id, token_from(request))


@router.get("/failed")
async def read_failed(
    admin: Annotated[Viewer, Depends(require_admin)], service: Service
) -> FailedSignInsResponse:
    """How many sign-ins were refused in the last week, and how near they came."""
    del admin
    found = await service.failed_lately()
    return FailedSignInsResponse(
        tries=found.tries,
        outside=found.outside,
        password_right=found.password_right,
        last_at=found.last_at,
        outside_hours=[FailedHour(at=one.at, tries=one.tries) for one in found.outside_hours],
    )


# --- invites ---------------------------------------------------------------------------------


@router.post("/users/{user_id}/invite", dependencies=[Depends(csrf_protect)])
async def make_invite(
    user_id: str,
    response: Response,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Service,
) -> InviteResponse:
    """A link for a guest to choose their own password from, once; it replaces the last one."""
    del admin
    response.headers["Cache-Control"] = "no-store"
    try:
        made = await service.invite(user_id)
    except NoSuchUser as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "there's no such user") from exc
    except NotAGuestUser as exc:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "you can only manage guest users here"
        ) from exc
    return InviteResponse(token=made.token, expires_at=made.expires_at)


@router.delete(
    "/users/{user_id}/invite",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def cancel_invite(
    user_id: str, admin: Annotated[Viewer, Depends(require_admin)], service: Service
) -> None:
    """End a guest's unused invite link."""
    del admin
    try:
        await service.cancel_invite(user_id)
    except NoSuchUser as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "there's no such user") from exc
    except NotAGuestUser as exc:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "you can only manage guest users here"
        ) from exc


@router.post("/invite/look")
async def look_at_invite(body: InviteLookRequest, service: Service) -> InviteLookResponse:
    """Who a link is for, so the page can say the username it will sign in."""
    try:
        return InviteLookResponse(username=(await service.invited(body.token)).username)
    except NoSuchInvite as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _LINK_GONE) from exc


@router.post("/invite")
async def accept_invite(
    body: InviteAcceptRequest,
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(wiring.settings)],
    service: Service,
) -> ViewerResponse:
    """Set the password a guest chose, use the link up, and sign them in."""
    seconds = await session_seconds(request)
    try:
        result = await service.accept_invite(
            body.token, body.password, ttl_seconds=seconds, outside=came_from_outside(request)
        )
    except (NoSuchInvite, InvalidCredentials) as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _LINK_GONE) from exc
    except PasswordPolicyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    await service.logout(token_from(request))
    set_session_cookie(request, response, settings, result.session_token, seconds)
    await service.signed_in_here(
        result.session_token,
        give_device(request, response, settings),
        request.headers.get("user-agent"),
    )
    return await viewer_response(request, result)
