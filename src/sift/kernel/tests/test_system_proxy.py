# SPDX-License-Identifier: AGPL-3.0-or-later
"""The system's proxy, read for Sift's own feeds: the environment, then a configuration script
through Windows' own resolver, then the proxy set by hand. Windows is stood in for; the script
test serves a real script on loopback and asks Windows itself, changing no setting."""

from __future__ import annotations

import ctypes
import http.server
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field

import aiohttp
import pytest
from aiohttp.client_reqrep import ConnectionKey
from multidict import CIMultiDict, CIMultiDictProxy
from yarl import URL

from sift.kernel import system_proxy, system_proxy_windows
from sift.kernel.system_proxy import (
    FEED_CALLERS,
    ProxyTrouble,
    SystemProxy,
    system_proxy_for,
    trouble_of,
)
from sift.kernel.system_proxy_windows import WindowsSettings, ask_script, first_proxy

FEED = "https://feed.example/latest"

_PROXY_NAMES = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY", "REQUEST_METHOD")


@pytest.fixture(autouse=True)
def no_proxy_in_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _PROXY_NAMES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


class _NoScript(LookupError):
    pass


@dataclass
class FakeWindows:
    """What Windows would say. `script` raises when it is an exception, as a missing one does."""

    script: str | LookupError | None = field(default_factory=_NoScript)
    by_hand: str | None = None

    def from_script(self, url: str) -> str | None:
        if isinstance(self.script, LookupError):
            raise self.script
        return self.script

    def set_by_hand(self, url: str) -> str | None:
        return self.by_hand


def test_the_environment_names_the_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://Proxy.Example:3128")
    found = system_proxy_for("update_check", FEED, windows=FakeWindows(by_hand="other:1"))
    assert found == SystemProxy(
        address="http://Proxy.Example:3128", host="proxy.example", source="environment"
    )


def test_the_environment_once_set_is_the_whole_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """As the HTTP client reads it: an http-only setting says nothing for an https feed."""
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example:3128")
    assert system_proxy_for("tools_feed", FEED, windows=FakeWindows(by_hand="other:1")) is None


def test_an_address_the_environment_bypasses_goes_direct(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    monkeypatch.setenv("NO_PROXY", "feed.example")
    assert system_proxy_for("tools_feed", FEED) is None


def test_a_configuration_script_answers_before_the_proxy_set_by_hand() -> None:
    windows = FakeWindows(script="script.example:8080", by_hand="byhand.example:3128")
    found = system_proxy_for("tools_feed", FEED, windows=windows)
    assert found == SystemProxy(
        address="http://script.example:8080", host="script.example", source="script"
    )


def test_a_script_that_says_direct_is_not_overruled_by_the_proxy_set_by_hand() -> None:
    windows = FakeWindows(script=None, by_hand="byhand.example:3128")
    assert system_proxy_for("tools_feed", FEED, windows=windows) is None


def test_the_proxy_set_by_hand_answers_when_no_script_does() -> None:
    found = system_proxy_for("update_check", FEED, windows=FakeWindows(by_hand="byhand:3128"))
    assert found == SystemProxy(address="http://byhand:3128", host="byhand", source="windows")
    assert system_proxy_for("update_check", FEED, windows=FakeWindows()) is None


@pytest.mark.parametrize(
    "caller",
    [
        "site_download",
        "site_page",
        "cover",
        "cookies_check",
        "stash_box",
        "acoustid",
        "download_tool",
        "tunnel",
        "",
    ],
)
def test_no_other_caller_is_ever_given_the_systems_proxy(
    monkeypatch: pytest.MonkeyPatch, caller: str
) -> None:
    assert caller not in FEED_CALLERS
    everything = FakeWindows(script="script.example:8080", by_hand="byhand.example:3128")
    assert system_proxy_for(caller, FEED, windows=everything) is None
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    assert system_proxy_for(caller, FEED, windows=everything) is None


@pytest.mark.parametrize(
    "setting",
    [
        "https://proxy.example:3128",
        "socks5://proxy.example:1080",
        "http://proxy:port",
        "http://:80",
    ],
)
def test_a_proxy_the_client_cannot_use_is_no_proxy(setting: str) -> None:
    assert system_proxy_for("tools_feed", FEED, windows=FakeWindows(by_hand=setting)) is None


def test_a_password_in_the_address_is_kept_out_of_its_description(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", f"http://{'someone:hidden-word'}@proxy.example:3128")
    found = system_proxy_for("tools_feed", FEED)
    assert found is not None and found.host == "proxy.example"
    assert "hidden-word" in found.address
    assert "hidden-word" not in repr(found)


def test_what_a_proxy_failure_says() -> None:
    sign_in = ProxyTrouble("proxy_sign_in")
    assert trouble_of(sign_in) is sign_in
    assert sign_in.after("Sift couldn't read the list") == (
        "Sift couldn't read the list: the proxy on the computer running Sift requires a sign-in. "
        "Add the username and password to the HTTPS_PROXY address, or ask your network "
        "administrator."
    )
    asked = aiohttp.RequestInfo(URL(FEED), "GET", CIMultiDictProxy(CIMultiDict()))
    wanted = aiohttp.ClientHttpProxyError(asked, (), status=407)
    refused = aiohttp.ClientHttpProxyError(asked, (), status=403)
    unreached = aiohttp.ClientProxyConnectionError(
        ConnectionKey("proxy", 1, False, True, None, None, None),
        OSError("refused"),
    )
    assert getattr(trouble_of(wanted), "reason", None) == "proxy_sign_in"
    assert getattr(trouble_of(refused), "reason", None) == "proxy_refused"
    assert getattr(trouble_of(unreached), "reason", None) == "proxy_unreachable"
    assert trouble_of(aiohttp.ClientConnectionError("the feed, not the proxy")) is None


def test_elsewhere_there_is_no_windows_setting() -> None:
    elsewhere = system_proxy._NoWindows()
    with pytest.raises(LookupError):
        elsewhere.from_script(FEED)
    assert elsewhere.set_by_hand(FEED) is None


# --- what Windows itself answers ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("listed", "first"),
    [
        ("a.example:80", "a.example:80"),
        ("a.example:80;b.example:8080", "a.example:80"),
        ("a.example:80 b.example:8080", "a.example:80"),
        ("http=a.example:80;https=b.example:443", "a.example:80"),
        (" ; ", None),
    ],
)
def test_the_first_proxy_of_a_windows_list(listed: str, first: str | None) -> None:
    assert first_proxy(listed) == first


_SCRIPT = b"""function FindProxyForURL(url, host) {
  if (host == "direct.example") return "DIRECT";
  return "PROXY stand-in.example:3128; PROXY second.example:8080";
}"""


@pytest.fixture
def served_script() -> Iterator[str]:
    """A configuration script served on loopback, for Windows to fetch and run."""

    class Script(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ns-proxy-autoconfig")
            self.send_header("Content-Length", str(len(_SCRIPT)))
            self.end_headers()
            self.wfile.write(_SCRIPT)

        def log_message(self, *_: object) -> None:
            return None

    server = http.server.HTTPServer(("127.0.0.1", 0), Script)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/sift-test.pac"
    finally:
        server.shutdown()
        server.server_close()


def test_windows_runs_a_configuration_script_for_the_feeds_address(served_script: str) -> None:
    assert ask_script("https://feed.example/latest", served_script) == "stand-in.example:3128"
    assert ask_script("https://direct.example/latest", served_script) is None


def test_a_script_that_cannot_be_fetched_is_no_answer() -> None:
    with pytest.raises(LookupError):
        ask_script("https://feed.example/latest", "http://127.0.0.1:9/missing.pac")


def test_the_settings_ask_the_script_this_user_has_set(
    monkeypatch: pytest.MonkeyPatch, served_script: str
) -> None:
    settings = WindowsSettings()
    monkeypatch.setattr(system_proxy_windows, "script_address", lambda: "")
    with pytest.raises(LookupError):
        settings.from_script(FEED)
    monkeypatch.setattr(system_proxy_windows, "script_address", lambda: served_script)
    assert settings.from_script(FEED) == "stand-in.example:3128"


def test_the_settings_read_the_proxy_set_by_hand(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = WindowsSettings()
    set_by_hand = {"http": "http://byhand.example:3128", "https": "http://byhand.example:3129"}
    bypassed: list[str] = []

    def bypass(host: str) -> bool:
        bypassed.append(host)
        return host == "intranet"

    monkeypatch.setattr(system_proxy_windows, "getproxies_registry", lambda: set_by_hand)
    monkeypatch.setattr(system_proxy_windows, "proxy_bypass_registry", bypass)
    assert settings.set_by_hand(FEED) == "http://byhand.example:3129"
    assert settings.set_by_hand("https://intranet/latest") is None
    assert bypassed == ["feed.example", "intranet"]
    monkeypatch.setattr(system_proxy_windows, "getproxies_registry", dict)
    assert settings.set_by_hand(FEED) is None


def test_the_users_own_setting_is_read_without_changing_it() -> None:
    """Whatever this machine is set to, the read answers a string and leaves nothing behind."""
    assert isinstance(system_proxy_windows.script_address(), str)


class _Refusing:
    """WinHTTP as it answers when every call fails."""

    def __getattr__(self, _name: str) -> object:
        return lambda *_args: 0


def test_winhttp_refusing_is_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system_proxy_windows, "_winhttp", _Refusing)
    assert system_proxy_windows.script_address() == ""
    with pytest.raises(LookupError):
        ask_script(FEED, "http://127.0.0.1:9/x.pac")


def test_nothing_windows_hands_back_is_read_from_an_empty_pointer() -> None:
    assert system_proxy_windows._taken(None) == ""
    assert system_proxy_windows._taken(ctypes.c_void_p().value) == ""
