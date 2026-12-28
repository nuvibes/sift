# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which tests reach past this machine: each lookup and connection written down, none refused.

Off unless `TESTS_NETWORK_RECORD` names a folder. Each process of the run then adds a file there,
one line for each new thing a test did: the test, what it did, and where to. An empty folder is a
run that never left the machine.

    TESTS_NETWORK_RECORD=/some/folder python -m pytest

Python announces its own lookups and connections (audit events), whatever library makes them. On
Windows an asyncio connection to a bare address is not announced, so that one call is wrapped. A
program a test starts makes connections of its own that are not seen here: one started with a web
address among its arguments is written down instead.
"""

from __future__ import annotations

import ipaddress
import os
import re
import socket
import sys
from pathlib import Path
from typing import Any, Final

import pytest

FOLDER: Final = "TESTS_NETWORK_RECORD"

_LOOKUPS: Final = frozenset({"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"})
_WEB_ADDRESS: Final = re.compile(r"https?://(\[[^\]]+\]|[^/:?#\s]+)")


def leaves(host: object) -> bool:
    """Whether reaching this host is reaching past the machine."""
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if not isinstance(host, str):
        return False
    name = host.strip("[]").partition("%")[0].lower().rstrip(".")
    if name in ("", "localhost", socket.gethostname().lower()) or name.endswith(".localhost"):
        return False
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return True
    return not (address.is_loopback or address.is_unspecified)


class Record:
    """One process's file of what its tests did, each thing once."""

    def __init__(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"{os.getpid()}.txt"
        self._said: set[str] = set()

    def add(self, what: str, where: str) -> None:
        # Set by pytest for the whole process, so a thread or a loop of the test's says it too.
        test = os.environ.get("PYTEST_CURRENT_TEST", "outside any test").rpartition(" (")[0]
        line = f"{test or 'outside any test'}\t{what}\t{where}\n"
        if line in self._said:
            return
        self._said.add(line)
        with self.path.open("a", encoding="utf-8") as out:
            out.write(line)

    def heard(self, event: str, args: tuple[Any, ...]) -> None:
        """One audit event: a lookup, a connection or a program started."""
        if event in _LOOKUPS:
            if leaves(args[0]):
                self.add("lookup", str(args[0]))
        elif event == "socket.connect":
            self.connecting(args[1])
        elif event == "subprocess.Popen":
            for host in _WEB_ADDRESS.findall(_words(args[1])):
                if leaves(host):
                    self.add("program", f"{Path(str(args[0] or 'a program')).name} {host}")

    def connecting(self, address: object) -> None:
        # Any other shape is a socket of the machine's own (a path, a Bluetooth address).
        if isinstance(address, tuple) and len(address) >= 2 and leaves(address[0]):
            self.add("connection", f"{address[0]}:{address[1]}")


def _words(command: object) -> str:
    """A command line as text, given whole or as a list."""
    if isinstance(command, (list, tuple)):
        return " ".join(os.fsdecode(one) for one in command if isinstance(one, (str, bytes)))
    return os.fsdecode(command) if isinstance(command, (str, bytes)) else ""


def _wrap_asyncio(record: Record) -> None:
    if sys.platform != "win32":
        return
    from asyncio.windows_events import IocpProactor

    connect = IocpProactor.connect

    def noted(self: Any, conn: Any, address: Any) -> Any:
        record.connecting(address)
        return connect(self, conn, address)

    IocpProactor.connect = noted  # type: ignore[method-assign]


def pytest_configure(config: pytest.Config) -> None:
    folder = os.environ.get(FOLDER)
    if not folder:
        return
    record = Record(Path(folder))
    # Never taken off: an audit hook lasts as long as its process, as this record does.
    sys.addaudithook(record.heard)
    _wrap_asyncio(record)
