# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
import signal
import socket
import sys
from pathlib import Path

import pytest

from sift.kernel import ports
from sift.kernel.subprocess import SubprocessError

pytestmark = pytest.mark.unit


def test_the_process_is_read_off_the_row_of_that_port() -> None:
    def row(port: int, pid: int) -> bytes:
        return ports._V4_ROW.pack(2, 0x0100007F, socket.htons(port), 0, 0, pid)

    table = (2).to_bytes(4, "little") + row(47100, 11) + row(47101, 4242)

    assert ports.process_listening(table, ports._V4_ROW, 47101) == 4242
    assert ports.process_listening(table, ports._V4_ROW, 47102) is None


def test_nothing_listening_reads_as_nobody() -> None:
    assert ports.process_listening(bytes(4), ports._V6_ROW, 47101) is None
    assert ports.parse_ss("") is None


def test_the_linux_answer_is_read_as_name_and_id() -> None:
    line = 'LISTEN 0 4096 127.0.0.1:47101 0.0.0.0:* users:(("wireproxy",pid=4242,fd=7))\n'

    assert ports.parse_ss(line) == ("wireproxy", 4242)


@pytest.mark.parametrize("address", ["127.0.0.1", "::1"])
async def test_the_process_behind_a_port_is_this_one_when_this_one_is_listening(
    address: str,
) -> None:
    async def handle(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.close()

    server = await asyncio.start_server(handle, address, 0)
    try:
        port = server.sockets[0].getsockname()[1]

        holder = await ports.holder_of(port)

        assert holder is not None, "the system names nobody for a port this process holds"
        assert holder.pid == os.getpid()
        assert holder.name.startswith("python")
        assert sys.orig_argv[1] in holder.command_line
    finally:
        server.close()
        await server.wait_closed()
    assert await ports.holder_of(port) is None


@pytest.mark.skipif(not ports._ON_WINDOWS, reason="reads Windows' own table")
def test_a_process_windows_will_not_open_has_no_name_and_no_command_line() -> None:
    assert ports._program_of(0) == ("", "")


@pytest.mark.skipif(not ports._ON_WINDOWS, reason="reads Windows' own table")
def test_a_table_windows_does_not_give_is_said_with_its_number() -> None:
    with pytest.raises(OSError, match="GetExtendedTcpTable"):
        ports._listeners(99)


def test_a_port_that_is_not_a_port_is_refused() -> None:
    with pytest.raises(ValueError):
        asyncio.run(ports.holder_of(0))


class _Answer:
    def __init__(self, stdout: bytes = b"", returncode: int = 0) -> None:
        self.stdout = stdout
        self.returncode = returncode


async def test_the_linux_lookup_asks_ss_and_names_the_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[list[str]] = []

    async def answer(argv: list[str], **_: object) -> _Answer:
        asked.append(argv)
        return _Answer(
            b'LISTEN 0 4096 127.0.0.1:47101 0.0.0.0:* users:(("wireproxy",pid=4242,fd=7))\n'
        )

    monkeypatch.setattr(ports, "_ON_WINDOWS", False)
    monkeypatch.setattr(ports, "run", answer)
    monkeypatch.setattr(ports, "_command_line_of", lambda pid: f"wireproxy -c {pid}.conf")

    holder = await ports.holder_of(47101)

    assert holder == ports.PortHolder(
        pid=4242, name="wireproxy", command_line="wireproxy -c 4242.conf"
    )
    assert asked == [["ss", "-Hltnp", "sport = :47101"]]


async def test_a_lookup_windows_refuses_is_nobody_rather_than_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(_family: int) -> bytes:
        raise OSError(50, "GetExtendedTcpTable")

    monkeypatch.setattr(ports, "_ON_WINDOWS", True)
    monkeypatch.setattr(ports, "_listeners", refuse)

    assert await ports.holder_of(47101) is None


async def test_a_linux_port_nothing_is_listening_on_is_nobody(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def answer(_argv: list[str], **_: object) -> _Answer:
        return _Answer(b"")

    monkeypatch.setattr(ports, "_ON_WINDOWS", False)
    monkeypatch.setattr(ports, "run", answer)

    assert await ports.holder_of(47101) is None


async def test_a_lookup_that_fails_is_nobody_rather_than_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    async def refuse(_argv: list[str], **_: object) -> _Answer:
        raise SubprocessError("ss is not installed")

    monkeypatch.setattr(ports, "_ON_WINDOWS", False)
    monkeypatch.setattr(ports, "run", refuse)

    assert await ports.holder_of(47101) is None


def test_a_command_line_that_cannot_be_read_is_empty_rather_than_a_failure() -> None:
    assert ports._command_line_of(4242) == ""


def test_a_command_line_is_read_off_the_process_filesystem(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    written = tmp_path / "cmdline"
    written.write_bytes(b"wireproxy\x00-c\x00/etc/tunnel with a space.conf\x00")
    monkeypatch.setattr(ports, "Path", lambda _path: written)

    assert ports._command_line_of(4242) == "wireproxy -c /etc/tunnel with a space.conf"


async def test_ending_a_process_on_linux_asks_for_a_term(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[int, int]] = []
    monkeypatch.setattr(ports, "_ON_WINDOWS", False)
    monkeypatch.setattr(os, "kill", lambda pid, sig: sent.append((pid, sig)))

    assert await ports.end_process(4242) is True
    assert sent == [(4242, signal.SIGTERM)]


async def test_ending_a_process_on_windows_asks_taskkill(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[list[str]] = []

    async def answer(argv: list[str], **_: object) -> _Answer:
        asked.append(argv)
        return _Answer(returncode=0)

    monkeypatch.setattr(ports, "_ON_WINDOWS", True)
    monkeypatch.setattr(ports, "run", answer)

    assert await ports.end_process(4242) is True
    assert asked == [["taskkill.exe", "/PID", "4242", "/F"]]


async def test_a_taskkill_that_refused_is_reported_as_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    async def answer(_argv: list[str], **_: object) -> _Answer:
        return _Answer(returncode=1)

    monkeypatch.setattr(ports, "_ON_WINDOWS", True)
    monkeypatch.setattr(ports, "run", answer)

    assert await ports.end_process(4242) is False


async def test_a_process_that_has_already_gone_is_not_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def gone(_pid: int, _sig: int) -> None:
        raise ProcessLookupError("no such process")

    monkeypatch.setattr(ports, "_ON_WINDOWS", False)
    monkeypatch.setattr(os, "kill", gone)

    assert await ports.end_process(4242) is False


async def test_a_pid_that_is_not_a_pid_is_refused_before_anything_is_asked() -> None:
    assert await ports.end_process(0) is False
    assert await ports.end_process(-1) is False
