# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each Site's saved cookies: read back, sealed, checked against the Site, forgotten."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Annotated, Any
from urllib.parse import urljoin, urlsplit

from fastapi import APIRouter, Depends, HTTPException, status

from sift.kernel.access import Viewer
from sift.kernel.log import get_logger
from sift.kernel.tunnels import (
    EgressRouter,
    TunnelError,
)
from sift.slices.auth import csrf_protect, master_key, require_admin
from sift.slices.download.models import (
    ConnectionCheck,
    ConnectionItem,
    CookiePreview,
    PreviewConnectionRequest,
    SaveConnectionRequest,
    SavedConnection,
)
from sift.slices.download.router_parts import _egress, _refused, _service
from sift.slices.download.service import (
    DownloadService,
    site_name_of,
)
from sift.slices.download.sources import cookie_health
from sift.slices.download.sources.cookies import CookieInvalid, header_for, understand
from sift.slices.download.sources.hosts import host_matches
from sift.slices.download.sources.net import guarded_session
from sift.slices.download.sources.sites import catalog
from sift.slices.download.url_guard import MAX_REDIRECT_HOPS

router = APIRouter()

log = get_logger(__name__)


@router.get("/site-connections")
async def list_connections(
    service: Annotated[DownloadService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> list[ConnectionItem]:
    """Every Site with saved cookies: that they exist and their state, never what they are."""
    connections = await service.list_connections()
    return [
        ConnectionItem(
            id=connection.id,
            site=connection.site,
            status=connection.status,
            updated_at=connection.updated_at,
            # `cookie_health` sits below the models, so the wire narrows the plain word here.
            state=connection.state,  # type: ignore[arg-type]
            expires_at=connection.expires_at,
            expires_last=connection.expires_last,
            last_used_at=connection.last_used_at,
        )
        for connection in connections
    ]


@router.post("/site-connections/preview", dependencies=[Depends(csrf_protect)])
async def preview_connection(
    body: PreviewConnectionRequest,
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> CookiePreview:
    """Read pasted cookies back before Save, by the same reading Save uses; nothing is stored."""
    record = catalog.by_site(body.site)
    try:
        _, summary = await understand(
            body.cookie, domain=record.hosts[0] if record is not None else None
        )
    except CookieInvalid as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return CookiePreview(
        cookies=summary.count,
        domains=list(summary.domains),
        expires_at=summary.expires_at,
        expires_last=summary.expires_last,
        expired=summary.expired,
    )


@router.post(
    "/site-connections",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(csrf_protect)],
)
async def save_connection(
    body: SaveConnectionRequest,
    service: Annotated[DownloadService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    key: Annotated[bytes | None, Depends(master_key)],
) -> SavedConnection:
    """Save a Site's cookies, read first and sealed under the master key."""
    if key is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Your saved cookies and tunnels are locked. Enter your password in the box at the "
            "top of this page to unlock your cookies, then save the cookies again.",
        )
    record = catalog.by_site(body.site)
    try:
        readable, summary = await understand(
            body.cookie, domain=record.hosts[0] if record is not None else None
        )
    except CookieInvalid as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    connection_id = await service.save_connection(
        site=body.site,
        cookie=readable,
        master_key=key,
        by=viewer.id,
        expires_at=summary.expires_at,
        expires_last=summary.expires_last,
    )
    return SavedConnection(
        id=connection_id,
        cookies=summary.count,
        domains=list(summary.domains),
        expires_at=summary.expires_at,
        expires_last=summary.expires_last,
        expired=summary.expired,
    )


#: When each Site was last checked, by Site key: in memory, as a restart costs one request.
_CHECKED_AT: dict[str, float] = {}

#: A jar of cookies does not recover in under a minute.
_CHECK_EVERY_SECONDS = 60.0


def forget_checks() -> None:
    """Forget every check's timing, as a fresh process starts: for tests."""
    _CHECKED_AT.clear()


@router.post("/site-connections/{connection_id}/check", dependencies=[Depends(csrf_protect)])
async def check_connection(
    connection_id: str,
    service: Annotated[DownloadService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    router_: Annotated[EgressRouter, Depends(_egress)],
    key: Annotated[bytes | None, Depends(master_key)],
) -> ConnectionCheck:
    """Ask one Site now, the way its downloads go out, whether its cookies sign Sift in: its front
    page asked with them and without them."""
    if key is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Your saved cookies and tunnels are locked. Enter your password in the box at the "
            "top of this page to unlock your cookies, then test the cookies again.",
        )
    saved = await service.connection_by_id(connection_id)
    if saved is None or saved.secret_id is None or saved.site is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There are no saved cookies to check.")

    record = catalog.by_site(saved.site)
    if record is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Sift doesn't know the address of {saved.site}, so Sift can't test these cookies.",
        )
    host = record.hosts[0]
    called = site_name_of(f"https://{host}/") or saved.site
    site_key = record.key
    now = time.monotonic()
    last = _CHECKED_AT.get(site_key)
    if last is not None and now - last < _CHECK_EVERY_SECONDS:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "You tested these cookies a moment ago. Try again in a minute.",
        )

    header = await _header_of(service, saved.secret_id, key, saved.site, host)
    _CHECKED_AT[site_key] = now
    verdict = await _signed_in(router_, f"https://{host}/", header, record.hosts)
    return await _answer(service, saved.site, called, verdict)


async def _header_of(
    service: DownloadService, secret_id: str, key: bytes, site: str, host: str
) -> str:
    """The saved jar unsealed and turned into the Cookie header the site's host is sent."""
    jar = await service.open_cookie(secret_id, key)
    if jar is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Sift couldn't read the cookies saved for {site}. Add the cookies again.",
        )
    try:
        header = header_for(jar, host)
    except CookieInvalid as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    if not header:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"None of the saved cookies are for {site}. Export new cookies while you're signed in "
            "to that Site.",
        )
    return header


async def _answer(
    service: DownloadService, site: str, called: str, verdict: str | None
) -> ConnectionCheck:
    """What the check says of one verdict, and the health it writes: only a proof moves it."""
    if verdict is None:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"Sift couldn't reach {site} just now. Test the cookies again in a little while.",
        )
    if verdict == _UNCLEAR:
        return ConnectionCheck(
            accepted=False,
            said=(
                f"{called} answered, but not in a way that shows whether these cookies work. Test "
                "the cookies again in a little while."
            ),
        )
    if verdict == _SIGNED_IN:
        # Released too, or the killswitch would keep the cookies off however often they work.
        await service.record_login_health(site, cookie_health.SAVED)
        cookie_health.clear_for_site(site)
        return ConnectionCheck(
            accepted=True,
            said=(
                f"These cookies work. {called} let Sift in with the cookies, and kept Sift out "
                "without them."
            ),
        )
    if verdict == _SAME:
        return ConnectionCheck(
            accepted=False,
            said=(
                f"Sift can't tell whether these cookies work, because {called} showed the same "
                "page with and without them. Try downloading a link that needs cookies."
            ),
        )
    await service.record_login_health(site, cookie_health.NEEDS_COOKIES)
    return ConnectionCheck(
        accepted=False,
        said=(
            f"{called} didn't let Sift in with these cookies. The cookies have expired or belong "
            "to another username, so export new cookies from your browser."
        ),
    )


_SIGNED_IN = "signed_in"
_SAME = "same"
_REFUSED = "refused"
_UNCLEAR = "unclear"

_LET_IN = "in"
_KEPT_OUT = "out"

_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_WALLS = frozenset({status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN})


@dataclass(frozen=True, slots=True)
class _Visit:
    """How one visit ended: let in, kept out or unclear, and the address it ended at."""

    outcome: str
    ended_at: str


async def _signed_in(
    router_: EgressRouter, url: str, header: str, hosts: tuple[str, ...]
) -> str | None:
    """Whether these cookies sign Sift in to the Site at `url`; None if it was not reached.

    The page is asked twice on the Site's own route: with the cookies, then without. Signed in only
    when the first is let in and the second is not; the same either way says nothing."""
    try:
        async with router_.route_for(url) as proxy:
            # A session each: what the Site set on the first visit would sign in the second.
            async with guarded_session(proxy=proxy) as session:
                with_them = await _visit(session, url, header, hosts)
            async with guarded_session(proxy=proxy) as session:
                without = await _visit(session, url, "", hosts)
    except TunnelError as exc:
        raise _refused(exc) from exc
    except Exception as exc:
        # Nothing a network does here says anything about the cookies. The type only: a message
        # can carry the address, and a hop's address can carry anything.
        log.info("download.cookie_check_unreachable", error=type(exc).__name__)
        return None
    return _verdict(with_them, without, url)


async def _visit(session: Any, url: str, header: str, hosts: tuple[str, ...]) -> _Visit:
    """One visit, redirects followed here so the cookies go to the Site's own hosts and no other.
    Let in: a 2xx at the address asked. Kept out: 401, 403, or sent on to another address. Nothing
    of a page is read."""
    current = url
    for _ in range(MAX_REDIRECT_HOPS):
        own = host_matches((urlsplit(current).hostname or "").lower(), hosts)
        sent = {"Cookie": header} if header and own else {}
        async with session.get(current, headers=sent, allow_redirects=False) as response:
            answered, location = response.status, response.headers.get("Location")
        if answered in _REDIRECTS and location:
            current = urljoin(current, location)
            continue
        if answered in _WALLS or (200 <= answered < 300 and not _same_page(current, url)):
            return _Visit(_KEPT_OUT, current)
        return _Visit(_LET_IN if 200 <= answered < 300 else _UNCLEAR, current)
    return _Visit(_UNCLEAR, current)


def _same_page(one: str, other: str) -> bool:
    """The same address, by host and path: a query or a scheme change is not another page."""
    a, b = urlsplit(one), urlsplit(other)
    return (a.hostname, a.path.rstrip("/")) == (b.hostname, b.path.rstrip("/"))


def _verdict(with_them: _Visit, without: _Visit, url: str) -> str:
    """Signed in only when the cookies are let in and a visitor without them is not."""
    if _UNCLEAR in (with_them.outcome, without.outcome):
        return _UNCLEAR
    if with_them.outcome == _LET_IN:
        return _SIGNED_IN if without.outcome == _KEPT_OUT else _SAME
    sent_alike = _same_page(with_them.ended_at, without.ended_at)
    if without.outcome == _KEPT_OUT and sent_alike and not _same_page(with_them.ended_at, url):
        # Both sent on to one other page: a wall and a page that moved for everyone look alike.
        return _SAME
    return _REFUSED


@router.delete(
    "/site-connections/{connection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def delete_connection(
    connection_id: str,
    service: Annotated[DownloadService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> None:
    """Forget a Site's saved cookies and the sealed jar behind them; idempotent."""
    await service.delete_connection(connection_id, by=viewer.id)
