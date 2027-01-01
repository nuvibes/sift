# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Literal, Protocol
from urllib.parse import urlsplit
from urllib.request import (  # type: ignore[attr-defined]
    getproxies_environment,
    proxy_bypass_environment,
)

from sift.kernel.threads import waits_on_storage

FEED_CALLERS = frozenset({"update_check", "tools_feed"})

TroubleReason = Literal["proxy_unreachable", "proxy_sign_in", "proxy_refused"]

PROXY_TROUBLE: dict[TroubleReason, tuple[str, str]] = {
    "proxy_unreachable": (
        "the computer running Sift uses a proxy that didn't respond",
        "Check the proxy settings on the computer running Sift.",
    ),
    "proxy_sign_in": (
        "the proxy on the computer running Sift requires a sign-in",
        (
            "Add the username and password to the HTTPS_PROXY address, or ask your "
            "network administrator."
        ),
    ),
    "proxy_refused": (
        "the proxy on the computer running Sift blocked the connection",
        "Check the proxy settings on the computer running Sift.",
    ),
}


SIGN_IN = 407


class ProxyTrouble(Exception):
    def __init__(self, reason: TroubleReason) -> None:
        super().__init__(reason)
        self.reason = reason

    def after(self, opening: str) -> str:
        cause, advice = PROXY_TROUBLE[self.reason]
        return f"{opening}: {cause}. {advice}"


def trouble_of(exc: BaseException) -> ProxyTrouble | None:
    import aiohttp

    if isinstance(exc, ProxyTrouble):
        return exc
    if isinstance(exc, aiohttp.ClientHttpProxyError):
        return ProxyTrouble("proxy_sign_in" if exc.status == SIGN_IN else "proxy_refused")
    if isinstance(exc, aiohttp.ClientProxyConnectionError):
        return ProxyTrouble("proxy_unreachable")
    return None


@dataclass(frozen=True, slots=True)
class SystemProxy:
    address: str = field(repr=False)
    host: str
    source: str


class WindowsProxy(Protocol):
    def from_script(self, url: str) -> str | None: ...

    def set_by_hand(self, url: str) -> str | None: ...


@waits_on_storage
def system_proxy_for(
    caller: str, url: str, *, windows: WindowsProxy | None = None
) -> SystemProxy | None:
    if caller not in FEED_CALLERS:
        return None
    parts = urlsplit(url)
    host, scheme = parts.hostname or "", parts.scheme.lower()
    environment = getproxies_environment()
    if environment:
        if proxy_bypass_environment(host, environment):
            return None
        return _named(environment.get(scheme), "environment")
    settings = windows if windows is not None else WINDOWS
    try:
        return _named(settings.from_script(url), "script")
    except LookupError:
        return _named(settings.set_by_hand(url), "windows")


def _named(value: str | None, source: str) -> SystemProxy | None:
    if not value:
        return None
    address = value if "://" in value else f"http://{value}"
    try:
        parts = urlsplit(address)
        host = parts.hostname
        parts.port  # noqa: B018
    except ValueError:
        return None
    if parts.scheme.lower() != "http" or not host:
        return None
    return SystemProxy(address=address, host=host.lower(), source=source)


class _NoWindows:
    def from_script(self, url: str) -> str | None:
        raise LookupError(url)

    def set_by_hand(self, url: str) -> str | None:
        return None


def _windows() -> WindowsProxy:
    if os.name == "nt":
        from sift.kernel.system_proxy_windows import WindowsSettings

        return WindowsSettings()
    return _NoWindows()  # pragma: no cover


WINDOWS: WindowsProxy = _windows()


__all__ = [
    "FEED_CALLERS",
    "PROXY_TROUBLE",
    "SIGN_IN",
    "WINDOWS",
    "ProxyTrouble",
    "SystemProxy",
    "TroubleReason",
    "WindowsProxy",
    "system_proxy_for",
    "trouble_of",
]
