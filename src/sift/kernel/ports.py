# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import ctypes
import ntpath
import os
import re
import signal
import socket
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

from sift.kernel.log import get_logger
from sift.kernel.subprocess import SubprocessError, run
from sift.kernel.threads import in_turn

log = get_logger(__name__)

_LOOKUP_TIMEOUT = 15.0

_ON_WINDOWS = sys.platform.startswith("win")

_LISTENING_WITH_ITS_PROCESS = 3
_TOO_SMALL = 122
_V4_ROW, _V6_ROW = struct.Struct("<6I"), struct.Struct("<16s2I16s4I")
_LISTENERS = ((socket.AF_INET, _V4_ROW), (socket.AF_INET6, _V6_ROW))
_QUERY_LIMITED_INFORMATION = 0x1000
_COMMAND_LINE = 60
_LONGEST_COMMAND_LINE = 2 * 32768 + 16


@dataclass(frozen=True, slots=True)
class PortHolder:
    pid: int
    name: str
    command_line: str


class _Text(ctypes.Structure):
    _fields_ = (
        ("length", ctypes.c_ushort),
        ("room", ctypes.c_ushort),
        ("letters", ctypes.c_void_p),
    )


def _listeners(family: int) -> bytes:
    ask = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable  # type: ignore[attr-defined, unused-ignore]
    size, table = ctypes.c_ulong(0), ctypes.create_string_buffer(0)
    while code := ask(
        table, ctypes.byref(size), False, int(family), _LISTENING_WITH_ITS_PROCESS, 0
    ):
        if code != _TOO_SMALL:
            raise OSError(code, "GetExtendedTcpTable")
        table = ctypes.create_string_buffer(size.value)
    return table.raw


def process_listening(table: bytes, row: struct.Struct, port: int) -> int | None:
    (count,) = struct.unpack_from("<I", table)
    for at in range(count):
        fields = row.unpack_from(table, 4 + at * row.size)
        if socket.ntohs(fields[2] & 0xFFFF) == port:
            return int(fields[-1])
    return None


def _program_of(pid: int) -> tuple[str, str]:
    kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined, unused-ignore]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel32.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid))
    if not handle:
        return "", ""
    try:
        name = ctypes.create_unicode_buffer(1024)
        kernel32.QueryFullProcessImageNameW(
            handle, 0, name, ctypes.byref(ctypes.c_ulong(len(name)))
        )
        line = ctypes.create_string_buffer(_LONGEST_COMMAND_LINE)
        ctypes.WinDLL("ntdll").NtQueryInformationProcess(  # type: ignore[attr-defined, unused-ignore]
            handle, _COMMAND_LINE, line, len(line), None
        )
        text = _Text.from_buffer(line)
        said = ctypes.wstring_at(text.letters, text.length // 2) if text.letters else ""
        return ntpath.basename(name.value), said
    finally:
        kernel32.CloseHandle(handle)


def _windows_holder(port: int) -> PortHolder | None:
    for family, row in _LISTENERS:
        pid = process_listening(_listeners(family), row, port)
        if pid is not None:
            return PortHolder(pid, *_program_of(pid))
    return None


_SS_PROCESS = re.compile(r'users:\(\("([^"]+)",pid=(\d+)')


def parse_ss(text: str) -> tuple[str, int] | None:
    found = _SS_PROCESS.search(text)
    if found is None:
        return None
    return found.group(1), int(found.group(2))


def _command_line_of(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return ""
    return " ".join(part.decode("utf-8", "replace") for part in raw.split(b"\0") if part)


async def holder_of(port: int) -> PortHolder | None:
    if not 0 < port < 65536:
        raise ValueError(f"{port} is not a port")
    try:
        if _ON_WINDOWS:
            return await in_turn(_windows_holder, port)
        result = await run(["ss", "-Hltnp", f"sport = :{port}"], time_limit=_LOOKUP_TIMEOUT)
        found = parse_ss(result.stdout.decode("utf-8", "replace"))
        if found is None:
            return None
        name, pid = found
        return PortHolder(
            pid=pid, name=name, command_line=await asyncio.to_thread(_command_line_of, pid)
        )
    except (SubprocessError, OSError) as error:
        log.info("ports.holder_unknown", port=port, detail=str(error))
        return None


async def end_process(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        if _ON_WINDOWS:
            result = await run(["taskkill.exe", "/PID", str(pid), "/F"], time_limit=_LOOKUP_TIMEOUT)
            return result.returncode == 0
        os.kill(pid, signal.SIGTERM)
        return True
    except (SubprocessError, OSError) as error:
        log.warning("ports.end_failed", pid=pid, detail=str(error))
        return False
