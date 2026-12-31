# SPDX-License-Identifier: AGPL-3.0-or-later
"""The proxy the computer running Sift is set to use, for Sift's own release feeds and for nothing else.

Read in the order the system applies them: `HTTPS_PROXY` and its family from the environment,
then an automatic configuration script asked through Windows' own resolver, then the proxy set by
hand in Windows. Only plain HTTP proxies, as the HTTP client supports no other."""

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

#: The only callers that go through the system's proxy, and so the only ones whose guard trusts it.
FEED_CALLERS = frozenset({"update_check", "tools_feed"})

TroubleReason = Literal["proxy_unreachable", "proxy_sign_in", "proxy_refused"]

#: What a proxy's failure says, by reason: the cause, then what to check.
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


#: What a proxy answers when it wants a name and password.
SIGN_IN = 407


class ProxyTrouble(Exception):
    """A feed was not read because of the proxy, not the feed. `reason` keys `PROXY_TROUBLE`."""

    def __init__(self, reason: TroubleReason) -> None:
        super().__init__(reason)
        self.reason = reason

    def after(self, opening: str) -> str:
        """The whole sentence a person reads: `opening`, the proxy's part, and what to check."""
        cause, advice = PROXY_TROUBLE[self.reason]
        return f"{opening}: {cause}. {advice}"


def trouble_of(exc: BaseException) -> ProxyTrouble | None:
    """The proxy's part in a failed request, or None when the proxy was not what failed."""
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
    """One proxy to go through. `address` may carry a name and password, so it is never shown."""

    address: str = field(repr=False)
    #: The one host name the guard trusts, lower case.
    host: str
    #: Where it was read: `environment`, `script` or `windows`.
    source: str


class WindowsProxy(Protocol):
    """What Windows says, as a seam: a test stands in for it, and nothing here changes a setting."""

    def from_script(self, url: str) -> str | None:
        """The proxy the configuration script names for `url`, None for a direct connection.
        Raises LookupError when there is no script or it gave no answer."""
        ...

    def set_by_hand(self, url: str) -> str | None:
        """The proxy set by hand for `url`'s scheme, None when there is none or `url` bypasses it."""
        ...


@waits_on_storage
def system_proxy_for(
    caller: str, url: str, *, windows: WindowsProxy | None = None
) -> SystemProxy | None:
    """The proxy `caller` goes through to reach `url`, or None to go direct. Blocking: a script
    may be fetched. Every caller but Sift's own feeds is answered None."""
    if caller not in FEED_CALLERS:
        return None
    parts = urlsplit(url)
    host, scheme = parts.hostname or "", parts.scheme.lower()
    environment = getproxies_environment()
    if environment:
        # As the HTTP client's own reading: the environment, once set, is the whole answer.
        if proxy_bypass_environment(host, environment):
            return None
        return _named(environment.get(scheme), "environment")
    settings = windows if windows is not None else WINDOWS
    try:
        return _named(settings.from_script(url), "script")
    except LookupError:
        return _named(settings.set_by_hand(url), "windows")


def _named(value: str | None, source: str) -> SystemProxy | None:
    """A proxy setting as one to go through, or None when it is absent or not plain HTTP."""
    if not value:
        return None
    address = value if "://" in value else f"http://{value}"
    try:
        parts = urlsplit(address)
        host = parts.hostname
        parts.port  # noqa: B018 (a port that is not a number raises here, not at connect)
    except ValueError:
        return None
    if parts.scheme.lower() != "http" or not host:
        return None
    return SystemProxy(address=address, host=host.lower(), source=source)


class _NoWindows:
    """Elsewhere there is no Windows setting to read."""

    def from_script(self, url: str) -> str | None:
        raise LookupError(url)

    def set_by_hand(self, url: str) -> str | None:
        return None


def _windows() -> WindowsProxy:
    if os.name == "nt":
        from sift.kernel.system_proxy_windows import WindowsSettings

        return WindowsSettings()
    return _NoWindows()  # pragma: no cover (the other operating system's branch)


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
