# SPDX-License-Identifier: AGPL-3.0-or-later
"""The auth endpoints: first run, signing in and out, the password, the PIN and the users.

Getting in from outside, invites and devices are `door_router`; who a request is, `sessions`.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from sift.kernel import lifecycle, wiring
from sift.kernel.access import Viewer
from sift.kernel.client import client_of
from sift.kernel.config import Settings
from sift.kernel.front_door import address_outside, came_from_outside
from sift.kernel.http import reached_over_the_local_network, session_token_in
from sift.slices.auth.crypto import derive_csrf_token
from sift.slices.auth.errors import (
    CodeNeeded,
    InvalidCredentials,
    LockedOut,
    MasterKeyCorrupted,
    NoSuchUser,
    NotAGuestUser,
    OnlyFromHome,
    SetupAlreadyDone,
    SignInBusy,
    TooManyRenames,
    UnusableUsername,
    UsernameTaken,
    WrongCode,
)
from sift.slices.auth.managed_users import User
from sift.slices.auth.models import (
    GeneratedUserResponse,
    GuestCreateRequest,
    LockResponse,
    LoginRequest,
    PasswordChangeRequest,
    PasswordCheckRequest,
    PasswordCheckResponse,
    PasswordResetRequest,
    PasswordUnlockRequest,
    PinSetRequest,
    PinVerifyRequest,
    SetupRequest,
    SetupStatusResponse,
    UnlockSecretsRequest,
    UserDisabledRequest,
    UsernameChangeRequest,
    UserResponse,
    ViewerResponse,
)
from sift.slices.auth.passwords import PasswordPolicyError, is_breached, validate_password
from sift.slices.auth.service import AuthService
from sift.slices.auth.sessions import (
    begin_session,
    can_save_to_device,
    csrf_protect,
    current_viewer,
    forget_session_cookie,
    give_device,
    keep_across_names,
    may_change_sign_in,
    own_sign_in,
    require_admin,
    service_of,
    session_seconds,
    token_from,
    viewer_even_if_locked,
    viewer_response,
)
from sift.slices.auth.tuning import CLEAR_CACHE_ON_SIGN_OUT, CODE_LOCKOUT_SECONDS

router = APIRouter(prefix="/auth", tags=["auth"])


# --- Routes --------------------------------------------------------------------------------


@router.get("/status")
async def setup_status(
    service: Annotated[AuthService, Depends(service_of)],
) -> SetupStatusResponse:
    """Whether the instance still needs its admin; the one thing a signed-out client may ask."""
    return SetupStatusResponse(needs_setup=not await service.admin_exists())


@router.post("/password/check")
async def check_password(body: PasswordCheckRequest) -> PasswordCheckResponse:
    """What the policy makes of a password being typed, leaked list included; never logged."""
    breached = is_breached(body.password)
    try:
        validate_password(body.password)
    except PasswordPolicyError as exc:
        return PasswordCheckResponse(acceptable=False, breached=breached, reason=str(exc))
    return PasswordCheckResponse(acceptable=True, breached=False)


@router.post("/setup", status_code=status.HTTP_201_CREATED)
async def setup(
    body: SetupRequest,
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(wiring.settings)],
    service: Annotated[AuthService, Depends(service_of)],
) -> ViewerResponse:
    """Create the one admin, on first run only; a second call is a 409."""
    try:
        seconds = await session_seconds(request)
        result = await service.create_first_admin(body.username, body.password, ttl_seconds=seconds)
    except SetupAlreadyDone as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Sift is already set up") from exc
    except (UnusableUsername, PasswordPolicyError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    begin_session(request, response, settings, result, seconds)
    await service.signed_in_here(
        result.session_token,
        give_device(request, response, settings),
        request.headers.get("user-agent"),
    )
    return await viewer_response(request, result)


#: Marks a 401 that a sign-in code turns into a yes.
CODE_ASKED = {"Sift-Code": "asked"}


@router.post("/login")
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(wiring.settings)],
    service: Annotated[AuthService, Depends(service_of)],
) -> ViewerResponse:
    """Sign in; a failure answers the same, in the same time, whatever was wrong."""
    try:
        seconds = await session_seconds(request)
        result = await service.login(
            body.username,
            body.password,
            ttl_seconds=seconds,
            client=address_outside(request) or None,
            code=body.code,
            outside=came_from_outside(request),
        )
    except (CodeNeeded, WrongCode) as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "That code isn't correct."
            if body.code
            else "Enter the code from your authenticator app.",
            headers=CODE_ASKED,
        ) from exc
    except LockedOut as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many wrong codes. Try again in 15 minutes.",
            headers=CODE_ASKED | {"Retry-After": str(CODE_LOCKOUT_SECONDS)},
        ) from exc
    # An admin with no code set up is told nothing more than a wrong password is: the answer
    # would say the password was right. Settings and the log say why.
    except (InvalidCredentials, OnlyFromHome) as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Incorrect username or password."
        ) from exc
    except SignInBusy as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            str(exc),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc
    # The session this browser arrived with, whoever's it was, ends with the new one begun.
    await service.logout(token_from(request))
    begin_session(request, response, settings, result, seconds)
    await service.signed_in_here(
        result.session_token,
        give_device(request, response, settings),
        request.headers.get("user-agent"),
    )
    return await viewer_response(request, result)


@router.post(
    "/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(csrf_protect)]
)
async def logout(
    request: Request,
    response: Response,
    viewer: Annotated[Viewer, Depends(viewer_even_if_locked)],
    service: Annotated[AuthService, Depends(service_of)],
) -> Response:
    """Sign out, revoking the session in the database; reachable from a locked session."""
    # `current_viewer` resolved a session, so the handle is there.
    await service.logout(token_from(request))
    forget_session_cookie(response)
    response.headers["Clear-Site-Data"] = CLEAR_CACHE_ON_SIGN_OUT
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me")
async def me(
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(wiring.settings)],
    viewer: Annotated[Viewer, Depends(viewer_even_if_locked)],
    service: Annotated[AuthService, Depends(service_of)],
) -> ViewerResponse:
    """Who the caller is and the CSRF token, read from the row; answered while locked too."""
    token = session_token_in(request.cookies)
    csrf = derive_csrf_token(token) if token is not None else ""
    keep_across_names(request, response, settings, await session_seconds(request))
    if client_of(request).device is None:
        await service.note_device(token or "", give_device(request, response, settings))
    username = await service.username_of(viewer.id) or ""
    can_save = await can_save_to_device(request, is_admin=viewer.is_admin)
    return ViewerResponse(
        id=viewer.id,
        username=username,
        role=viewer.role.value,
        csrf_token=csrf,
        can_save_to_device=can_save,
        secrets_locked=service.secrets_locked(viewer.id),
        outside=came_from_outside(request),
        may_change_sign_in=await may_change_sign_in(request, is_admin=viewer.is_admin),
        pin_unlock_offered=_over_the_local_network(request)
        and await service.may_reopen_with_pin(viewer.id),
        locked=await service.is_locked(token_from(request)),
        boot=lifecycle.BOOT_ID if viewer.is_admin else None,
    )


@router.post(
    "/unlock-secrets", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(csrf_protect)]
)
async def unlock_secrets(
    body: UnlockSecretsRequest,
    viewer: Annotated[Viewer, Depends(current_viewer)],
    service: Annotated[AuthService, Depends(service_of)],
) -> None:
    """Put this user's master key back in memory, keeping the session."""
    if not await service.unlock_secrets(viewer.id, body.password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect password.")


@router.post(
    "/password",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def change_password(
    body: PasswordChangeRequest,
    request: Request,
    viewer: Annotated[Viewer, Depends(own_sign_in)],
    service: Annotated[AuthService, Depends(service_of)],
) -> Response:
    """Change your own password, the old one required; every other session is revoked."""
    current = session_token_in(request.cookies)
    try:
        await service.change_password(
            viewer.id, body.old_password, body.new_password, current_token=current
        )
    except InvalidCredentials as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "That isn't your current password."
        ) from exc
    except PasswordPolicyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except MasterKeyCorrupted as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "that user's key couldn't be updated"
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/pin", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(csrf_protect)])
async def set_pin(
    body: PinSetRequest,
    viewer: Annotated[Viewer, Depends(current_viewer)],
    service: Annotated[AuthService, Depends(service_of)],
) -> Response:
    """Set or change the PIN; the current password is required.

    Every user's own, a guest whose admin manages the sign-in included: the PIN opens that user's
    Hidden and signs nobody in, and without one hiding is refused."""
    try:
        await service.set_pin(viewer.id, body.pin, body.current_password)
    except InvalidCredentials as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect password.") from exc
    except PasswordPolicyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- User management (admin) -----------------------------------------------------------------
#
# Admin routes acting on somebody else; the service refuses any user who is not a guest.


def _user_response(
    user: User, *, signed_in: int = 0, invite_ends_at: int | None = None
) -> UserResponse:
    return UserResponse(
        id=user.id,
        username=user.username,
        role=user.role,
        disabled=user.disabled,
        created_at=user.created_at,
        signed_in=signed_in,
        invite_ends_at=invite_ends_at,
    )


def _user_gone() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "there's no such user")


def _not_a_guest() -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, "you can only manage guest users here")


@router.get("/users")
async def list_users(
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[AuthService, Depends(service_of)],
) -> list[UserResponse]:
    """Every user on this instance, for an admin only."""
    signed_in = await service.signed_in_counts()
    waiting = await service.invites_waiting()
    return [
        _user_response(
            user, signed_in=signed_in.get(user.id, 0), invite_ends_at=waiting.get(user.id)
        )
        for user in await service.list_users()
    ]


@router.post(
    "/users",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(csrf_protect)],
)
async def create_guest(
    body: GuestCreateRequest,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[AuthService, Depends(service_of)],
) -> UserResponse:
    """Add a guest with a first password an admin chooses; this route makes no admin."""
    try:
        user = await service.create_guest(admin, body.username, body.password)
    except (UsernameTaken, UnusableUsername) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except PasswordPolicyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return _user_response(user)


@router.post(
    "/users/generate",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(csrf_protect)],
)
async def generate_guest(
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[AuthService, Depends(service_of)],
) -> GeneratedUserResponse:
    """Add a guest with an invented name and password; the password is in this reply only."""
    try:
        generated = await service.generate_guest(admin)
    except UsernameTaken as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return GeneratedUserResponse(user=_user_response(generated.user), password=generated.password)


@router.post("/users/{user_id}/username", dependencies=[Depends(csrf_protect)])
async def rename_user(
    user_id: str,
    body: UsernameChangeRequest,
    request: Request,
    viewer: Annotated[Viewer, Depends(current_viewer)],
    service: Annotated[AuthService, Depends(service_of)],
) -> UserResponse:
    """Change what a user is called: your own always, anybody's as an admin."""
    if user_id != viewer.id and not viewer.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "you can only change your own username")
    await own_sign_in(request, viewer)
    try:
        return _user_response(
            await service.rename_user(
                user_id, body.username, counted_against_admin=viewer.is_admin, by=viewer
            )
        )
    except NoSuchUser as exc:
        raise _user_gone() from exc
    except TooManyRenames as exc:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(exc)) from exc
    except (UsernameTaken, UnusableUsername) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.put("/users/{user_id}/disabled", dependencies=[Depends(csrf_protect)])
async def set_user_disabled(
    user_id: str,
    body: UserDisabledRequest,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[AuthService, Depends(service_of)],
) -> UserResponse:
    """Stop a user signing in, or let them again, from their very next request."""
    try:
        user = await service.set_user_disabled(admin, user_id, body.disabled)
    except NoSuchUser as exc:
        raise _user_gone() from exc
    except NotAGuestUser as exc:
        raise _not_a_guest() from exc
    return _user_response(user)


@router.post(
    "/users/{user_id}/password",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def reset_user_password(
    user_id: str,
    body: PasswordResetRequest,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[AuthService, Depends(service_of)],
) -> Response:
    """Set a guest's password without the old one, and end their sessions."""
    try:
        await service.reset_user_password(user_id, body.new_password)
    except NoSuchUser as exc:
        raise _user_gone() from exc
    except NotAGuestUser as exc:
        raise _not_a_guest() from exc
    except PasswordPolicyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/users/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def delete_user(
    user_id: str,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[AuthService, Depends(service_of)],
) -> Response:
    """Remove a guest, their sessions and every share and restrict made to them."""
    try:
        await service.delete_user(admin, user_id)
    except NoSuchUser as exc:
        raise _user_gone() from exc
    except NotAGuestUser as exc:
        raise _not_a_guest() from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- the app lock ------------------------------------------------------------------------------

#: Why the PIN was refused off the local network; the password always works.
PIN_NEEDS_THE_LOCAL_NETWORK = "Your PIN only works on your own network. Use your password instead."


def _over_the_local_network(request: Request) -> bool:
    """Whether this request may be answered with a PIN. See `reached_over_the_local_network`."""
    return not came_from_outside(request) and reached_over_the_local_network(
        request.client.host if request.client is not None else None, request.headers.keys()
    )


@router.post("/lock", dependencies=[Depends(csrf_protect)])
async def lock_app(
    request: Request,
    viewer: Annotated[Viewer, Depends(viewer_even_if_locked)],
    service: Annotated[AuthService, Depends(service_of)],
) -> LockResponse:
    """Shut this session, and say which way it was shut.

    Decided here, where the setting and the PIN are. Allowed on a session already locked, so a
    second press is not worse than the first; it never fails.
    """
    del viewer
    outcome = await service.lock_app(token_from(request))
    return LockResponse(outcome=outcome.value)


@router.post("/unlock/password", dependencies=[Depends(csrf_protect)])
async def unlock_app_with_password(
    body: PasswordUnlockRequest,
    request: Request,
    viewer: Annotated[Viewer, Depends(viewer_even_if_locked)],
    service: Annotated[AuthService, Depends(service_of)],
) -> Response:
    """Open a locked session with the password, always available; Hidden stays shut."""
    del viewer
    ok = await service.unlock_app_with_password(token_from(request), body.password)
    if not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect password.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/unlock", dependencies=[Depends(csrf_protect)])
async def unlock_app(
    body: PinVerifyRequest,
    request: Request,
    viewer: Annotated[Viewer, Depends(viewer_even_if_locked)],
    service: Annotated[AuthService, Depends(service_of)],
) -> Response:
    """Open a locked session with the PIN, verifying and clearing the lock in one step.

    It never mints a session, and Hidden stays shut. A run of wrong PINs ends the session; only
    from the local network.
    """
    del viewer
    if not _over_the_local_network(request):
        raise HTTPException(status.HTTP_403_FORBIDDEN, PIN_NEEDS_THE_LOCAL_NETWORK)
    try:
        ok = await service.unlock_app(token_from(request), body.pin)
    except LockedOut as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again later"
        ) from exc
    if not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect PIN.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
