# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: Python raises no audit event for an asyncio connection to a bare address on Windows

from __future__ import annotations

import ipaddress
import os
import re
import socket
import sys
from collections.abc import Generator
from pathlib import Path
from typing import Any, Final

import pytest

FOLDER: Final = "TESTS_NETWORK_RECORD"

_LOOKUPS: Final = frozenset({"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"})
_WEB_ADDRESS: Final = re.compile(r"https?://(\[[^\]]+\]|[^/:?#\s]+)")


class LeftTheMachine(OSError):
    pass


def _text(host: object) -> str:
    return host.decode("ascii", "replace") if isinstance(host, bytes) else str(host)


def _address(host: object) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(_text(host).strip("[]").partition("%")[0])
    except ValueError:
        return None


def leaves(host: object) -> bool:
    if not isinstance(host, str | bytes):
        return False
    name = _text(host).strip("[]").partition("%")[0].lower().rstrip(".")
    if name in ("", "localhost", socket.gethostname().lower()) or name.endswith(".localhost"):
        return False
    address = _address(name)
    return address is None or not (address.is_loopback or address.is_unspecified)


class Record:
    def __init__(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"{os.getpid()}.txt"
        self._said: set[str] = set()

    def add(self, what: str, where: str) -> None:
        test = os.environ.get("PYTEST_CURRENT_TEST", "outside any test").rpartition(" (")[0]
        line = f"{test or 'outside any test'}\t{what}\t{where}\n"
        if line in self._said:
            return
        self._said.add(line)
        with self.path.open("a", encoding="utf-8") as out:
            out.write(line)


class Door:
    def __init__(self, record: Record | None = None) -> None:
        self.record = record
        self._reached: list[str] = []

    def heard(self, event: str, args: tuple[Any, ...]) -> None:
        if event in _LOOKUPS:
            if leaves(args[0]) and _address(args[0]) is None:
                self._refuse("lookup", _text(args[0]))
        elif event == "socket.connect":
            self.connecting(args[0], args[1])
        elif event == "subprocess.Popen" and self.record is not None:
            for host in _WEB_ADDRESS.findall(_words(args[1])):
                if leaves(host):
                    self.record.add("program", f"{Path(str(args[0] or 'a program')).name} {host}")

    def connecting(self, sock: Any, address: object) -> None:
        if getattr(sock, "type", None) == socket.SOCK_DGRAM:
            return
        if isinstance(address, tuple) and len(address) >= 2 and leaves(address[0]):
            self._refuse("connection", f"{_text(address[0])}:{address[1]}")

    def _refuse(self, what: str, where: str) -> None:
        if self.record is not None:
            self.record.add(what, where)
        self._reached.append(f"{what} {where}")
        raise LeftTheMachine(f"a test may not leave this machine: {what} {where}")

    def ended(self) -> list[str]:
        reached, self._reached = sorted(set(self._reached)), []
        return reached


def _words(command: object) -> str:
    if isinstance(command, (list, tuple)):
        return " ".join(os.fsdecode(one) for one in command if isinstance(one, (str, bytes)))
    return os.fsdecode(command) if isinstance(command, (str, bytes)) else ""


def _wrap_asyncio(door: Door) -> None:
    if sys.platform != "win32":
        return
    from asyncio.windows_events import IocpProactor

    connect = IocpProactor.connect

    def asked(self: Any, conn: Any, address: Any) -> Any:
        door.connecting(conn, address)
        return connect(self, conn, address)

    IocpProactor.connect = asked  # type: ignore[method-assign]


def no_model_arrives(monkeypatch: pytest.MonkeyPatch) -> None:
    from sift.kernel.fetch import FetchFailed, fetch_resumable

    async def answered(*args: Any, session_factory: Any = None, **options: Any) -> bool:
        if session_factory is None:
            raise FetchFailed("No model is downloaded in a test.")
        return await fetch_resumable(*args, session_factory=session_factory, **options)

    monkeypatch.setattr("sift.kernel.ml.weights.fetch_resumable", answered)
    monkeypatch.setattr("sift.kernel.ml.accel.fetch_resumable", answered)


_DOOR: Final = Door()


def pytest_configure(config: pytest.Config) -> None:
    folder = os.environ.get(FOLDER)
    _DOOR.record = Record(Path(folder)) if folder else None
    sys.addaudithook(_DOOR.heard)
    _wrap_asyncio(_DOOR)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item) -> Generator[None]:
    try:
        yield
    except BaseException:
        _DOOR.ended()
        raise
    if reached := _DOOR.ended():
        pytest.fail(
            f"{item.nodeid} reached past this machine: {', '.join(reached)}."
            " Answer it inside the test (httpx.MockTransport, a server on 127.0.0.1).",
            pytrace=False,
        )
