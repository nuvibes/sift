# SPDX-License-Identifier: AGPL-3.0-or-later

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


def token_from(connection: HTTPConnection) -> str:
    return session_token_in(connection.cookies) or ""


def service_of(connection: HTTPConnection) -> AuthService:
    return part_of(connection, SERVICE)


class SettingsReader(Protocol):
    async def get_user(self, user_id: str, key: str) -> Any: ...


async def _concealment_for(connection: HTTPConnection, user_id: str) -> Concealment:
    hub = part_of(connection, SETTINGS_HUB)
    return Concealment(await hub.get_user(user_id, VAULT_CONCEALMENT_KEY))


async def _vault_view(connection: HTTPConnection, viewer: Viewer, *, unlocked: bool) -> Viewer:
    return replace(
        viewer,
        show_hidden=unlocked,
        concealment=await _concealment_for(connection, viewer.id),
    )


LOCKED_SESSION = "Sift is locked in this browser"

SESSION_LOCKED_MARK = {"Sift-Locked": "session"}


@dataclass(frozen=True, slots=True)
class SessionViewer:
    viewer: Viewer | None
    locked: bool


async def _viewer_of(connection: HTTPConnection, resolved: ResolvedSession) -> Viewer | None:
    access = part_of(connection, ACCESS)
    if not resolved.user_read:
        return await access.load_viewer(resolved.user_id)
    if resolved.user is None:
        return None
    role, cache_stamp = resolved.user
    return access.viewer_read(resolved.user_id, role, cache_stamp)


async def viewer_on(connection: HTTPConnection) -> SessionViewer:
    token = token_from(connection)
    if not token:
        return SessionViewer(None, locked=False)
    service = service_of(connection)
    resolved = await service.resolve_session_state(token)
    if resolved is None:
        return SessionViewer(None, locked=False)
    if resolved.home_only and came_from_outside(connection):
        return SessionViewer(None, locked=False)
    viewer = await _viewer_of(connection, resolved)
    if viewer is None:
        return SessionViewer(None, locked=resolved.locked)
    unlocked = await _hidden_open(connection, service, hash_token(token), viewer.id)
    enter_client(client_of(connection))
    reading_as_admin(viewer.is_admin)
    return SessionViewer(
        await _vault_view(connection, viewer, unlocked=unlocked), locked=resolved.locked
    )


async def _hidden_open(
    connection: HTTPConnection, service: AuthService, token_hash: str, user_id: str
) -> bool:
    if not service.vault_unlocks.is_unlocked(token_hash):
        return False
    minutes = await part_of(connection, SETTINGS_HUB).get_user(user_id, VAULT_IDLE_KEY)
    return service.vault_unlocks.still_open(
        token_hash,
        idle_seconds=int(minutes or 0) * 60,
        use=connection.scope["type"] != "websocket",
    )


async def _resolve_viewer(request: Request, *, allow_locked: bool = False) -> Viewer | None:
    found = await viewer_on(request)
    if found.locked and not allow_locked:
        raise HTTPException(status.HTTP_423_LOCKED, LOCKED_SESSION, headers=SESSION_LOCKED_MARK)
    return found.viewer


SESSION_CHALLENGE = {"WWW-Authenticate": "Session"}


async def current_viewer(request: Request) -> Viewer:
    viewer = await _resolve_viewer(request)
    if viewer is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "not signed in", headers=SESSION_CHALLENGE
        )
    return viewer


async def optional_viewer(request: Request) -> Viewer | None:
    return await _resolve_viewer(request)


async def viewer_even_if_locked(request: Request) -> Viewer:
    viewer = await _resolve_viewer(request, allow_locked=True)
    if viewer is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "not signed in", headers=SESSION_CHALLENGE
        )
    return viewer


async def require_admin(
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> Viewer:
    if not viewer.is_admin:
        security_event("admin_only.refused", user_id=viewer.id)
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admins only")
    return viewer


_GUESTS_CHANGE_KEY = "guests.can_change_sign_in"


async def may_change_sign_in(request: Request, *, is_admin: bool) -> bool:
    if is_admin:
        return True
    return bool(await part_of(request, SETTINGS_HUB).get_app(_GUESTS_CHANGE_KEY))


async def own_sign_in(
    request: Request, viewer: Annotated[Viewer, Depends(current_viewer)]
) -> Viewer:
    if not await may_change_sign_in(request, is_admin=viewer.is_admin):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Your admin manages this sign-in. Ask your admin to change it.",
        )
    return viewer


async def master_key(request: Request) -> bytes | None:
    viewer = await _resolve_viewer(request)
    if viewer is None:
        return None
    return service_of(request).master_keys.get(viewer.id)


def session_key(request: Request) -> str | None:
    token = session_token_in(request.cookies)
    return None if token is None else hash_token(token)


async def require_vault_pin(request: Request, viewer: Viewer) -> None:
    if not await service_of(request).has_pin(viewer.id):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Create a PIN before you hide anything. You need it to unlock Hidden.",
        )


async def csrf_protect(request: Request) -> None:
    token = session_token_in(request.cookies)
    header = request.headers.get(CSRF_HEADER_NAME)
    if token is None or header is None or not tokens_equal(derive_csrf_token(token), header):
        if token is not None and header is not None and _missed_a_move(request, token, header):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "not signed in", headers=SESSION_CHALLENGE
            )
        raise HTTPException(status.HTTP_403_FORBIDDEN, "missing or invalid CSRF token")
    if reach_of(request.method, request.url.path) is Reach.ASKS:
        await recent_password(request)


def _missed_a_move(request: Request, token: str, header: str) -> bool:
    retired = service_of(request).retired_csrf(token)
    return retired is not None and tokens_equal(retired, header)


ASKS_AGAIN = {"Sift-Asks": "password"}


async def recent_password(request: Request) -> None:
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


async def session_seconds(request: Request) -> int:
    return session_seconds_from(await part_of(request, SETTINGS_HUB).get_app(SESSION_DAYS_KEY))


def _came_securely(request: Request, settings: Settings) -> bool:
    if settings.cookie_secure is not None:
        return settings.cookie_secure
    return is_https(request.url.scheme, request.headers.get("x-forwarded-proto", ""))


def set_session_cookie(
    request: Request, response: Response, settings: Settings, token: str, ttl_seconds: int
) -> None:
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
    token = request.cookies.get(SESSION_COOKIE_NAME)
    moved = SECURE_SESSION_COOKIE_NAME in request.cookies
    if token and not moved and _came_securely(request, settings):
        set_session_cookie(request, response, settings, token, ttl_seconds)


def forget_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(SECURE_SESSION_COOKIE_NAME, path="/", secure=True)


CSRF_ANSWER_HEADER = "Sift-Csrf"


def begin_session(
    request: Request, response: Response, settings: Settings, begun: Authenticated, seconds: int
) -> None:
    set_session_cookie(request, response, settings, begun.session_token, seconds)
    response.headers[CSRF_ANSWER_HEADER] = begun.csrf_token


def move_session(request: Request, response: Response, settings: Settings, moved: Moved) -> None:
    set_session_cookie(request, response, settings, moved.session_token, moved.seconds_left)
    response.headers[CSRF_ANSWER_HEADER] = moved.csrf_token


def give_device(request: Request, response: Response, settings: Settings) -> Client:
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


_CAN_SAVE_KEY = "guests.can_save_to_device"


async def can_save_to_device(request: Request, *, is_admin: bool) -> bool:
    if is_admin:
        return True
    return bool(await part_of(request, SETTINGS_HUB).get_app(_CAN_SAVE_KEY))


async def viewer_response(request: Request, result: Authenticated) -> ViewerResponse:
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
