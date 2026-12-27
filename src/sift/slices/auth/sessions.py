# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who a request is: the session cookie read, its viewer built, and the refusals routes ask for.

`current_viewer` resolves the session cookie to a user from the database on every request.
A state-changing request also passes `csrf_protect`; with the SameSite cookie, that is the CSRF
defence, neither half trusted alone.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Annotated, Any, Protocol

from fastapi import Depends, HTTPException, Request, Response, status
from starlette.requests import HTTPConnection

from sift.kernel.access import Concealment, Viewer
from sift.kernel.client import (
    DEVICE_COOKIE_NAME,
    DEVICE_COOKIE_SECONDS,
    Client,
    client_of,
    new_device,
)
from sift.kernel.client import enter as enter_client
from sift.kernel.config import Settings
from sift.kernel.front_door import Reach, came_from_outside, reach_of
from sift.kernel.http import (
    CSRF_HEADER_NAME,
    SECURE_SESSION_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    is_https,
    session_token_in,
)
from sift.kernel.log import security_event
from sift.kernel.wire import reading_as_admin
from sift.kernel.wiring import ACCESS, SETTINGS_HUB, part_of
from sift.slices.auth.crypto import derive_csrf_token, hash_token, tokens_equal
from sift.slices.auth.models import ViewerResponse
from sift.slices.auth.service import (
    SERVICE,
    Authenticated,
    AuthService,
    Moved,
    ResolvedSession,
)
from sift.slices.auth.tuning import (
    SESSION_DAYS_KEY,
    VAULT_CONCEALMENT_KEY,
    VAULT_IDLE_KEY,
    session_seconds_from,
)

# --- Wiring --------------------------------------------------------------------------------


def token_from(connection: HTTPConnection) -> str:
    """The session credential this connection carries, or empty, read in one place."""
    return session_token_in(connection.cookies) or ""


def service_of(connection: HTTPConnection) -> AuthService:
    """The auth service, off any connection: a WebSocket carries the same cookie."""
    return part_of(connection, SERVICE)


# --- Dependencies other slices use ---------------------------------------------------------


class SettingsReader(Protocol):
    """The one thing session resolution needs from the preference store, typed structurally."""

    async def get_user(self, user_id: str, key: str) -> Any: ...


async def _concealment_for(connection: HTTPConnection, user_id: str) -> Concealment:
    """How this user has asked the vault to hide things, read on every request."""
    hub = part_of(connection, SETTINGS_HUB)
    return Concealment(await hub.get_user(user_id, VAULT_CONCEALMENT_KEY))


async def _vault_view(connection: HTTPConnection, viewer: Viewer, *, unlocked: bool) -> Viewer:
    """Settle both Hidden facts for this viewer: whether it is open, and how it conceals.

    Every user gets both: what a viewer hid is hidden only from that viewer.
    """
    return replace(
        viewer,
        show_hidden=unlocked,
        concealment=await _concealment_for(connection, viewer.id),
    )


#: 423, not 401: a 401 makes a browser drop the session the PIN would open.
LOCKED_SESSION = "Sift is locked in this browser"

#: Marks this 423 as the whole session shut, not one file in a vault (`kernel.reach.vault_locked`).
#: The mark is on this one, so a refusal that forgets it reads as the ordinary kind.
SESSION_LOCKED_MARK = {"Sift-Locked": "session"}


@dataclass(frozen=True, slots=True)
class SessionViewer:
    """Who is behind a connection and whether Sift is locked on it; a socket cannot get a 423."""

    viewer: Viewer | None
    locked: bool


async def _viewer_of(connection: HTTPConnection, resolved: ResolvedSession) -> Viewer | None:
    """The session's user, built closed: from what its own read said of the user, or read now
    for a session held in memory. None for a user turned off or gone."""
    access = part_of(connection, ACCESS)
    if not resolved.user_read:
        return await access.load_viewer(resolved.user_id)
    if resolved.user is None:
        return None
    role, cache_stamp = resolved.user
    return access.viewer_read(resolved.user_id, role, cache_stamp)


async def viewer_on(connection: HTTPConnection) -> SessionViewer:
    """The user behind this connection, rebuilt from the database, or None.

    The one place a session becomes a viewer, sockets included, with both Hidden facts settled.
    """
    token = token_from(connection)
    if not token:
        return SessionViewer(None, locked=False)
    service = service_of(connection)
    resolved = await service.resolve_session_state(token)
    if resolved is None:
        return SessionViewer(None, locked=False)
    if resolved.home_only and came_from_outside(connection):
        # Begun at home with no code asked: outside, it is no session at all.
        return SessionViewer(None, locked=False)
    # Built closed, then opened as far as this browser has opened it.
    viewer = await _viewer_of(connection, resolved)
    if viewer is None:
        return SessionViewer(None, locked=resolved.locked)
    unlocked = await _hidden_open(connection, service, hash_token(token), viewer.id)
    # Which window and device made this request, for the writers that stamp it.
    enter_client(client_of(connection))
    # Whether what an admin wrote about things goes out in this request's answers (`wire`).
    reading_as_admin(viewer.is_admin)
    return SessionViewer(
        await _vault_view(connection, viewer, unlocked=unlocked), locked=resolved.locked
    )


async def _hidden_open(
    connection: HTTPConnection, service: AuthService, token_hash: str, user_id: str
) -> bool:
    """Whether Hidden is open on this session, shut here once it has gone unused for as long as
    the user's own setting allows. The live feed's beat is not use."""
    if not service.vault_unlocks.is_unlocked(token_hash):
        return False
    minutes = await part_of(connection, SETTINGS_HUB).get_user(user_id, VAULT_IDLE_KEY)
    return service.vault_unlocks.still_open(
        token_hash,
        idle_seconds=int(minutes or 0) * 60,
        use=connection.scope["type"] != "websocket",
    )


async def _resolve_viewer(request: Request, *, allow_locked: bool = False) -> Viewer | None:
    """The user behind the session, or None; a locked session is refused (423) unless allowed."""
    found = await viewer_on(request)
    if found.locked and not allow_locked:
        raise HTTPException(status.HTTP_423_LOCKED, LOCKED_SESSION, headers=SESSION_LOCKED_MARK)
    return found.viewer


#: Marks a 401 as no session, not a wrong credential, so a mistyped password signs nobody out.
SESSION_CHALLENGE = {"WWW-Authenticate": "Session"}


async def current_viewer(request: Request) -> Viewer:
    """The signed-in user, or a 401. The dependency a scoped route asks for."""
    viewer = await _resolve_viewer(request)
    if viewer is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "not signed in", headers=SESSION_CHALLENGE
        )
    return viewer


async def optional_viewer(request: Request) -> Viewer | None:
    """The signed-in user, or None; a locked session is refused rather than read as nobody."""
    return await _resolve_viewer(request)


async def viewer_even_if_locked(request: Request) -> Viewer:
    """The signed-in user, locked or not: for unlocking, signing out and asking who you are."""
    viewer = await _resolve_viewer(request, allow_locked=True)
    if viewer is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "not signed in", headers=SESSION_CHALLENGE
        )
    return viewer


async def require_admin(
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> Viewer:
    """An admin, or a 403, enforced here on the server."""
    if not viewer.is_admin:
        security_event("admin_only.refused", user_id=viewer.id)
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admins only")
    return viewer


#: Written out, as `can_save_to_device` is below: the setting is drawn with the others.
_GUESTS_CHANGE_KEY = "guests.can_change_sign_in"


async def may_change_sign_in(request: Request, *, is_admin: bool) -> bool:
    """Whether this user looks after their own sign-in: an admin always, a guest if let."""
    if is_admin:
        return True
    return bool(await part_of(request, SETTINGS_HUB).get_app(_GUESTS_CHANGE_KEY))


async def own_sign_in(
    request: Request, viewer: Annotated[Viewer, Depends(current_viewer)]
) -> Viewer:
    """The signed-in user where their sign-in is theirs to change, or a 403: where several people
    share one guest, none of them may shut out the rest."""
    if not await may_change_sign_in(request, is_admin=viewer.is_admin):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Your admin manages this sign-in. Ask your admin to change it.",
        )
    return viewer


async def master_key(request: Request) -> bytes | None:
    """The unwrapped master key for this session, or None, which means wait for a login."""
    viewer = await _resolve_viewer(request)
    if viewer is None:
        return None
    return service_of(request).master_keys.get(viewer.id)


def session_key(request: Request) -> str | None:
    """This session's handle in the vault-unlock store: the hashed token, never the token."""
    token = session_token_in(request.cookies)
    return None if token is None else hash_token(token)


async def require_vault_pin(request: Request, viewer: Viewer) -> None:
    """Refuse to conceal anything for a user with no PIN, which alone opens the vault."""
    if not await service_of(request).has_pin(viewer.id):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Create a PIN before you hide anything. Your PIN is the only thing that unlocks "
            "Hidden.",
        )


async def csrf_protect(request: Request) -> None:
    """Refuse a state-changing request whose header lacks the session's CSRF token."""
    token = session_token_in(request.cookies)
    header = request.headers.get(CSRF_HEADER_NAME)
    if token is None or header is None or not tokens_equal(derive_csrf_token(token), header):
        if token is not None and header is not None and _missed_a_move(request, token, header):
            # A page still holding the token from before its session moved: it signs in again
            # rather than being told it may not.
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "not signed in", headers=SESSION_CHALLENGE
            )
        raise HTTPException(status.HTTP_403_FORBIDDEN, "missing or invalid CSRF token")
    if reach_of(request.method, request.url.path) is Reach.ASKS:
        await recent_password(request)


def _missed_a_move(request: Request, token: str, header: str) -> bool:
    retired = service_of(request).retired_csrf(token)
    return retired is not None and tokens_equal(retired, header)


#: Marks a 403 that giving the password again (`/auth/again`) turns into a yes.
ASKS_AGAIN = {"Sift-Asks": "password"}


async def recent_password(request: Request) -> None:
    """From outside, refuse an admin whose password was not given in the last few minutes, so a
    session taken from them cannot let anybody in, show anybody more, or delete."""
    if not came_from_outside(request):
        return
    service = service_of(request)
    session = await service.resolve_session_state(token_from(request))
    if session is None or service.recently_proved(session):
        return
    viewer = await part_of(request, ACCESS).load_viewer(session.user_id)
    if viewer is not None and viewer.is_admin:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Enter your password to do this.", headers=ASKS_AGAIN
        )


# --- Helpers -------------------------------------------------------------------------------


async def session_seconds(request: Request) -> int:
    """How long a sign-in lasts, read now from the setting, for both the row and the cookie."""
    return session_seconds_from(await part_of(request, SETTINGS_HUB).get_app(SESSION_DAYS_KEY))


def _came_securely(request: Request, settings: Settings) -> bool:
    """Whether the browser reached Sift over HTTPS, or the operator says it always does."""
    if settings.cookie_secure is not None:
        return settings.cookie_secure
    return is_https(request.url.scheme, request.headers.get("x-forwarded-proto", ""))


def set_session_cookie(
    request: Request, response: Response, settings: Settings, token: str, ttl_seconds: int
) -> None:
    """Hand the browser its session: under the HTTPS name where it came securely, which also
    takes the plain name away, and under the plain name at home."""
    secure = _came_securely(request, settings)
    response.set_cookie(
        key=SECURE_SESSION_COOKIE_NAME if secure else SESSION_COOKIE_NAME,
        value=token,
        max_age=ttl_seconds,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    if secure:
        response.delete_cookie(SESSION_COOKIE_NAME, path="/")


def keep_across_names(
    request: Request, response: Response, settings: Settings, ttl_seconds: int
) -> None:
    """Over HTTPS, give a live session still carried under the plain name its HTTPS name."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    moved = SECURE_SESSION_COOKIE_NAME in request.cookies
    if token and not moved and _came_securely(request, settings):
        set_session_cookie(request, response, settings, token, ttl_seconds)


def forget_session_cookie(response: Response) -> None:
    """Take the session away from the browser, under both of its names."""
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(SECURE_SESSION_COOKIE_NAME, path="/", secure=True)


#: Carries the CSRF token of a session that has just begun or moved to a new token. A page asks
#: again whatever it sent before this answer and had refused, rather than going to sign in.
CSRF_ANSWER_HEADER = "Sift-Csrf"


def begin_session(
    request: Request, response: Response, settings: Settings, begun: Authenticated, seconds: int
) -> None:
    """Hand this browser the session it has just begun, and the CSRF token that goes with it."""
    set_session_cookie(request, response, settings, begun.session_token, seconds)
    response.headers[CSRF_ANSWER_HEADER] = begun.csrf_token


def move_session(request: Request, response: Response, settings: Settings, moved: Moved) -> None:
    """Hand this browser its session's new token, and the CSRF token that goes with it."""
    set_session_cookie(request, response, settings, moved.session_token, moved.seconds_left)
    response.headers[CSRF_ANSWER_HEADER] = moved.csrf_token


def give_device(request: Request, response: Response, settings: Settings) -> Client:
    """Give this browser its device id cookie, keeping one it already has, and answer the client."""
    found = client_of(request)
    device = found.device or new_device()
    secure = (
        settings.cookie_secure
        if settings.cookie_secure is not None
        else is_https(request.url.scheme, request.headers.get("x-forwarded-proto", ""))
    )
    response.set_cookie(
        key=DEVICE_COOKIE_NAME,
        value=device,
        max_age=DEVICE_COOKIE_SECONDS,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    return Client(found.kind, device)


# Written out: importing it back from `browse` or `settings_hub` would be a cycle.
_CAN_SAVE_KEY = "guests.can_save_to_device"


async def can_save_to_device(request: Request, *, is_admin: bool) -> bool:
    """Whether this viewer may save originals: an admin always, a guest when turned on."""
    if is_admin:
        return True
    return bool(await part_of(request, SETTINGS_HUB).get_app(_CAN_SAVE_KEY))


async def viewer_response(request: Request, result: Authenticated) -> ViewerResponse:
    """What a browser that has just signed in is told about itself."""
    admin = result.role == "admin"
    return ViewerResponse(
        id=result.user_id,
        username=result.username,
        role=result.role,
        csrf_token=result.csrf_token,
        can_save_to_device=await can_save_to_device(request, is_admin=admin),
        outside=came_from_outside(request),
        may_change_sign_in=await may_change_sign_in(request, is_admin=admin),
    )
