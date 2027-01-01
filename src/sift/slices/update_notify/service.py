# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import ipaddress
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlsplit

import aiohttp

from sift.kernel.access import Viewer
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now
from sift.kernel.fetch import outbound_session
from sift.kernel.http import read_capped
from sift.kernel.log import get_logger
from sift.kernel.system_proxy import SIGN_IN, ProxyTrouble, trouble_of
from sift.kernel.version import app_version
from sift.kernel.wiring import Part
from sift.slices.update_notify.version import is_newer, is_same

log = get_logger(__name__)

CHECK_INTERVAL_SECONDS = 6 * 60 * 60

FETCH_TIMEOUT_SECONDS = 5.0

MAX_FEED_BYTES = 256 * 1024

MAX_NOTES_CHARS = 20_000

MAX_PAGE_CHARS = 2048

UNREAD = "Sift couldn't check for updates"

NO_LIST = "Sift can't check for updates because it doesn't have a list of releases"

DISMISSED_KEY = "updates.dismissed_version"
ENABLED_KEY = "updates.check_for_new_versions"

Fetcher = Callable[[], Awaitable["Release | None"]]


class NoReleaseList(Exception):
    pass


class SessionFactory(Protocol):
    def __call__(self) -> AbstractAsyncContextManager[aiohttp.ClientSession]: ...


class SettingsStore(Protocol):
    async def get_app(self, key: str) -> Any: ...

    async def apply(self, viewer: Viewer, updates: dict[str, Any]) -> None: ...


@dataclass(frozen=True, slots=True)
class Release:
    version: str
    notes: str
    page: str = ""


@dataclass(frozen=True, slots=True)
class UpdateReport:
    current_version: str
    latest_version: str | None
    update_available: bool
    notes: str

    installed_notes: str

    release_page: str

    last_checked: int
    dismissed: bool
    last_check: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "current_version": self.current_version,
            "latest_version": self.latest_version,
            "update_available": self.update_available,
            "notes": self.notes,
            "installed_notes": self.installed_notes,
            "release_page": self.release_page,
            "last_checked": self.last_checked,
            "dismissed": self.dismissed,
            "last_check": self.last_check,
        }


class UpdateService:
    def __init__(
        self,
        settings: SettingsStore,
        fetch: Fetcher,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._settings = settings
        self._fetch = fetch
        self._clock = clock
        self._known: Release | None = None
        self._trouble: ProxyTrouble | None = None
        self._no_list = False
        self._last_checked: int = 0
        self._said: str | None = None
        self._lock = asyncio.Lock()

    async def report(self) -> UpdateReport:
        async with self._lock:
            return await self._describe()

    async def check(self) -> str:
        async with self._lock:
            found = await self._refresh()
            report = await self._describe()
            self._said = self._found_words(found, report)
            return self._said

    async def dismiss(self, viewer: Viewer, version_seen: str) -> None:
        await self._settings.apply(viewer, {DISMISSED_KEY: version_seen})

    async def _refresh(self) -> Release | None:
        self._last_checked = int(self._clock())
        self._trouble = None
        self._no_list = False
        try:
            release = await self._fetch()
        except NoReleaseList:
            self._no_list, self._last_checked, release = True, 0, None
        except ProxyTrouble as trouble:
            self._trouble, release = trouble, None
        if release is not None and release != self._known:
            self._known = release
            announce_now(EVERY_ADMIN, About.SETTINGS)
        return release

    def _found_words(self, found: Release | None, report: UpdateReport) -> str:
        if self._no_list:
            return f"{NO_LIST}."
        if found is None:
            return self._trouble.after(UNREAD) if self._trouble is not None else f"{UNREAD}."
        if report.update_available:
            return f"Sift {report.latest_version} is available."
        return "Sift is up to date."

    async def _describe(self) -> UpdateReport:
        current, known = app_version(), self._known
        latest = known.version if known is not None else None
        available = latest is not None and is_newer(latest, current)
        installed = latest is not None and is_same(latest, current)
        dismissed = latest is not None and await self._settings.get_app(DISMISSED_KEY) == latest
        return UpdateReport(
            current_version=current,
            latest_version=latest,
            update_available=available,
            notes=known.notes if known is not None and available else "",
            installed_notes=known.notes if known is not None and installed else "",
            release_page=known.page if known is not None and (available or installed) else "",
            last_checked=self._last_checked,
            dismissed=dismissed,
            last_check=self._said,
        )


@asynccontextmanager
async def _direct_session() -> AsyncIterator[aiohttp.ClientSession]:
    async with await outbound_session() as session:
        yield session


def _given_as_an_address(feed_url: str) -> bool:
    try:
        ipaddress.ip_address((urlsplit(feed_url).hostname or "").strip("[]"))
    except ValueError:
        return False
    return True


async def fetch_release(
    open_session: SessionFactory,
    feed_url: str | None = None,
    *,
    open_direct: SessionFactory = _direct_session,
) -> Release | None:
    if not feed_url:
        log.info("update.no_feed")
        raise NoReleaseList
    literal = _given_as_an_address(feed_url)
    try:
        async with (
            (open_direct if literal else open_session)() as session,
            session.get(
                feed_url,
                timeout=aiohttp.ClientTimeout(total=FETCH_TIMEOUT_SECONDS),
                headers={"Accept": "application/json"},
                allow_redirects=not literal,
            ) as response,
        ):
            if response.status != 200:
                log.info("update.check_refused", status=response.status)
                if response.status == SIGN_IN:
                    raise ProxyTrouble("proxy_sign_in")
                return None
            # quirk: aiohttp's read(n) gives what has come so far, which can be a fragment of the answer
            body = await read_capped(response.content, MAX_FEED_BYTES)
        return _read_release(body)
    except Exception as exc:
        trouble = trouble_of(exc)
        log.info("update.check_failed", proxy=trouble.reason if trouble is not None else None)
        if trouble is not None:
            raise trouble from exc
        return None


def _read_release(body: bytes) -> Release | None:
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    tag = payload.get("tag_name")
    if not isinstance(tag, str) or not tag.strip():
        return None
    notes = payload.get("body")
    page = payload.get("html_url")
    return Release(
        version=tag.strip(),
        notes=notes[:MAX_NOTES_CHARS] if isinstance(notes, str) else "",
        page=str(page) if _is_release_page(page) else "",
    )


def _is_release_page(value: object) -> bool:
    if not isinstance(value, str) or len(value) > MAX_PAGE_CHARS:
        return False
    parts = urlsplit(value)
    return parts.scheme == "https" and bool(parts.hostname) and parts.username is None


__all__ = [
    "CHECK_INTERVAL_SECONDS",
    "DISMISSED_KEY",
    "ENABLED_KEY",
    "MAX_FEED_BYTES",
    "MAX_NOTES_CHARS",
    "MAX_PAGE_CHARS",
    "NO_LIST",
    "UNREAD",
    "Fetcher",
    "NoReleaseList",
    "Release",
    "SessionFactory",
    "SettingsStore",
    "UpdateReport",
    "UpdateService",
    "fetch_release",
]


SERVICE: Part[UpdateService] = Part("update_notify")
