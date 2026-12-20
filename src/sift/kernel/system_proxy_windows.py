# SPDX-License-Identifier: AGPL-3.0-or-later
"""Windows' own answer to "which proxy for this address": the settings in Internet Options, and an
automatic configuration script evaluated by WinHTTP. Read only; nothing here changes a setting."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from urllib.parse import urlsplit
from urllib.request import getproxies_registry, proxy_bypass_registry  # type: ignore[attr-defined]

_NO_PROXY_ACCESS = 1
_NAMED_PROXY = 3
_CONFIG_URL = 0x2
#: Milliseconds for each step of fetching a script: a script that does not come is no answer.
_SCRIPT_WAIT_MS = 5000


def first_proxy(listed: str) -> str | None:
    """The first proxy of a list as Windows writes one (`a:80;b:80`, `http=a:80`), or None."""
    for entry in listed.replace(" ", ";").split(";"):
        entry = entry.split("=", 1)[-1].strip()
        if entry:
            return entry
    return None


class _IEConfig(ctypes.Structure):
    _fields_ = (
        ("auto_detect", wintypes.BOOL),
        ("script", ctypes.c_void_p),
        ("proxy", ctypes.c_void_p),
        ("bypass", ctypes.c_void_p),
    )


class _AutoProxyOptions(ctypes.Structure):
    _fields_ = (
        ("flags", wintypes.DWORD),
        ("detect_flags", wintypes.DWORD),
        ("script", wintypes.LPCWSTR),
        ("reserved", ctypes.c_void_p),
        ("reserved_count", wintypes.DWORD),
        ("log_on_if_asked", wintypes.BOOL),
    )


class _ProxyInfo(ctypes.Structure):
    _fields_ = (
        ("access", wintypes.DWORD),
        ("proxy", ctypes.c_void_p),
        ("bypass", ctypes.c_void_p),
    )


def _winhttp() -> ctypes.WinDLL:
    dll = ctypes.WinDLL("winhttp", use_last_error=True)
    dll.WinHttpOpen.restype = ctypes.c_void_p
    dll.WinHttpOpen.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
    )
    dll.WinHttpSetTimeouts.argtypes = (ctypes.c_void_p, *(ctypes.c_int,) * 4)
    dll.WinHttpCloseHandle.argtypes = (ctypes.c_void_p,)
    dll.WinHttpGetProxyForUrl.restype = wintypes.BOOL
    dll.WinHttpGetProxyForUrl.argtypes = (
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.POINTER(_AutoProxyOptions),
        ctypes.POINTER(_ProxyInfo),
    )
    dll.WinHttpGetIEProxyConfigForCurrentUser.restype = wintypes.BOOL
    dll.WinHttpGetIEProxyConfigForCurrentUser.argtypes = (ctypes.POINTER(_IEConfig),)
    return dll


def _taken(pointer: int | None) -> str:
    """The text WinHTTP handed back, its memory given back to Windows."""
    if not pointer:
        return ""
    try:
        return ctypes.wstring_at(pointer)
    finally:
        ctypes.windll.kernel32.GlobalFree(ctypes.c_void_p(pointer))


def script_address() -> str:
    """The configuration script set for this user, or empty. "Detect settings automatically" is
    not followed: anyone on the network can answer that discovery."""
    config = _IEConfig()
    if not _winhttp().WinHttpGetIEProxyConfigForCurrentUser(ctypes.byref(config)):
        return ""
    script = _taken(config.script)
    _taken(config.proxy)
    _taken(config.bypass)
    return script


def ask_script(url: str, script: str) -> str | None:
    """The proxy `script` names for `url`, as Windows evaluates it; None for a direct connection.
    Raises LookupError when the script cannot be fetched or run."""
    dll = _winhttp()
    session = dll.WinHttpOpen("Sift", _NO_PROXY_ACCESS, None, None, 0)
    if not session:
        raise LookupError(f"WinHTTP would not open: {ctypes.get_last_error()}")
    try:
        dll.WinHttpSetTimeouts(session, *(_SCRIPT_WAIT_MS,) * 4)
        options = _AutoProxyOptions(_CONFIG_URL, 0, script, None, 0, True)
        info = _ProxyInfo()
        if not dll.WinHttpGetProxyForUrl(session, url, ctypes.byref(options), ctypes.byref(info)):
            raise LookupError(f"the script gave no answer: {ctypes.get_last_error()}")
        listed, _ = _taken(info.proxy), _taken(info.bypass)
        return first_proxy(listed) if info.access == _NAMED_PROXY else None
    finally:
        dll.WinHttpCloseHandle(session)


class WindowsSettings:
    """The settings of the user Sift runs as."""

    def from_script(self, url: str) -> str | None:
        script = script_address()
        if not script:
            raise LookupError("no configuration script is set")
        return ask_script(url, script)

    def set_by_hand(self, url: str) -> str | None:
        parts = urlsplit(url)
        proxies = getproxies_registry()
        if not proxies or proxy_bypass_registry(parts.hostname or ""):
            return None
        found = proxies.get(parts.scheme.lower())
        return found if isinstance(found, str) else None


__all__ = ["WindowsSettings", "ask_script", "first_proxy", "script_address"]
