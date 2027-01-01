# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import os
import re
import shutil
import socket
import tempfile
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO

import aiohttp

from sift.kernel import ports
from sift.kernel.config import vendored_tool
from sift.kernel.fetch import outbound_session
from sift.kernel.ids import new_id
from sift.kernel.log import get_logger
from sift.kernel.subprocess import LongLivedChild, SubprocessError, start_long_lived
from sift.kernel.subprocess import run as run_once
from sift.kernel.tunnels.client import client_fault

log = get_logger(__name__)

TUNNEL_BINARY = vendored_tool("wireproxy")

TUNNEL_HANDSHAKE_TIMEOUT_SECONDS = 20.0

# quirk: WireGuard rekeys every two minutes under traffic, so an older handshake carries nothing
TUNNEL_STALE_HANDSHAKE_SECONDS = 300.0

NATPMP_GATEWAY = "10.2.0.1:5351"

_CONFIGTEST_TIMEOUT = 15.0
_HEALTH_TIMEOUT = 3.0
_POLL_INTERVAL = 0.5
_PORT_ATTEMPTS = 3
_FOLDER_PREFIX = "sift-tunnel-"
_STOP_GRACE_SECONDS = 5.0
_HANDSHAKE_FIELD = "last_handshake_time_sec="

_ENDPOINT_FIELD = "endpoint="

EXIT_ECHO_URL = "https://api.ipify.org"
_EXIT_TIMEOUT = 5.0
_EXIT_MOST_BYTES = 64


class TunnelError(Exception):
    pass


class TunnelConfigInvalid(TunnelError):
    pass


class TunnelClientLost(TunnelError):
    pass


_NO_CLIENT = (
    "Sift can't start a tunnel because its tunnel program is missing. Your antivirus"
    " may have removed it. Allow it in your antivirus, then install Sift again."
)


def _program() -> str:
    return vendored_tool("wireproxy")


def _client_is_present() -> bool:
    program = _program()
    return Path(program).is_file() or shutil.which(program) is not None


def _client_is_missing(exc: Exception) -> TunnelError:
    log.warning("tunnel.client_missing", binary=TUNNEL_BINARY, detail=str(exc.__cause__ or exc))
    return TunnelError(_NO_CLIENT)


def _is_the_client_program(holder: ports.PortHolder) -> bool:
    return Path(holder.name).stem.lower() == Path(TUNNEL_BINARY).stem.lower()


@dataclass(frozen=True, slots=True)
class TunnelSpec:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class ListenPorts:
    proxy: int
    status: int


def _free_ports() -> ListenPorts:
    with socket.socket() as proxy, socket.socket() as status:
        proxy.bind(("127.0.0.1", 0))
        status.bind(("127.0.0.1", 0))
        return ListenPorts(proxy=proxy.getsockname()[1], status=status.getsockname()[1])


@dataclass(frozen=True, slots=True)
class TunnelHealth:
    name: str
    running: bool
    up: bool
    draining: bool
    last_handshake_at: int | None
    endpoint: str | None = None


def _http_section(port: int) -> str:
    return f"\n[http]\nBindAddress = 127.0.0.1:{port}\n"


def _is_a_port(value: object) -> bool:
    return type(value) is int and 0 < value < 65536


@dataclass(frozen=True, slots=True)
class Listener:
    internal_port: int
    natpmp_port: int
    target_port: int

    def __post_init__(self) -> None:
        for field in ("internal_port", "natpmp_port", "target_port"):
            if not _is_a_port(getattr(self, field)):
                raise ValueError(f"{field} is not a port number")


def _listener_sections(listener: Listener) -> str:
    return (
        f"\n[TCPServerTunnel]\nListenPort = {listener.internal_port}\n"
        f"Target = 127.0.0.1:{listener.target_port}\n"
        f"\n[UDPProxyTunnel]\nBindAddress = 127.0.0.1:{listener.natpmp_port}\n"
        f"Target = {NATPMP_GATEWAY}\n"
    )


_MUST_CONTAIN: tuple[tuple[str, str], ...] = (
    (
        "[interface]",
        "This file doesn't have an [Interface] section. Copy the whole file from your VPN"
        " provider again.",
    ),
    (
        "privatekey",
        "This file doesn't have a PrivateKey line. Copy the whole file from your VPN"
        " provider again.",
    ),
    (
        "[peer]",
        "This file doesn't have a [Peer] section. Copy the whole file from your VPN"
        " provider again.",
    ),
    (
        "endpoint",
        "This file doesn't have an Endpoint line, so Sift can't tell which VPN server to"
        " connect to. Copy the whole file from your VPN provider again.",
    ),
)


_SECOND_FILE = re.compile(r"(?i)^wgconfig\s*=")

_LISTENER_SECTIONS: tuple[str, ...] = (
    "[http]",
    "[socks5]",
    "[tcpclienttunnel]",
    "[tcpservertunnel]",
    "[udpproxytunnel]",
    "[stdiotunnel]",
    "[sni]",
)


_KEY_LINE = re.compile(
    r"^[ \t]*(PrivateKey|PublicKey)[ \t]*=[ \t]*(\S*)", re.IGNORECASE | re.MULTILINE
)

_MASKED = re.compile(r"^[*.x_-]{3,}$|hidden|redact|your.?key", re.IGNORECASE)

_KEY_SHAPE = re.compile(r"^[A-Za-z0-9+/]{43}=$")


def _check_no_listeners(flattened: str, config: str) -> None:
    for line in flattened.splitlines():
        heading = line.strip()
        if _SECOND_FILE.match(heading):
            log.warning("tunnel.config_names_a_second_file", **_shape_of(config))
            raise TunnelConfigInvalid(
                "This file uses a second file (its WGConfig line), which Sift doesn't support."
                " Use a configuration with only [Interface] and [Peer] sections."
            )
        if heading in _LISTENER_SECTIONS:
            log.warning("tunnel.config_has_listener", section=heading, **_shape_of(config))
            raise TunnelConfigInvalid(
                f"Sift doesn't support the {heading} section in this file. Use a standard"
                " WireGuard configuration file with only [Interface] and [Peer] sections."
            )


def _check_the_keys(config: str) -> None:
    for found in _KEY_LINE.finditer(config):
        field, value = found.group(1), found.group(2)
        if _MASKED.match(value):
            raise TunnelConfigInvalid(
                f"The {field} in this file is hidden ({value!r}). Download the configuration file"
                " from your VPN provider, or show the key on their website and copy it again."
            )
        if not _KEY_SHAPE.match(value):
            raise TunnelConfigInvalid(
                f"The {field} in this file isn't valid. Download the configuration file from your"
                " VPN provider again, and don't change it."
            )


def _shape_of(config: str) -> dict[str, object]:
    lines = [line.strip() for line in config.splitlines() if line.strip()]
    sections = [line.lower() for line in lines if line.startswith("[")]
    fields = sorted(
        {line.split("=", 1)[0].strip().lower() for line in lines if "=" in line and line[0] != "#"}
    )
    return {"lines": len(lines), "sections": sections, "fields": fields, "bytes": len(config)}


async def validate_config(config: str, *, port: int = 9000) -> None:
    flattened = config.lower()
    for needle, sentence in _MUST_CONTAIN:
        if needle not in flattened:
            log.warning("tunnel.config_incomplete", missing=needle, **_shape_of(config))
            raise TunnelConfigInvalid(sentence)
    _check_no_listeners(flattened, config)
    _check_the_keys(config)
    lost = await client_fault()
    if lost is not None:
        raise TunnelConfigInvalid(lost)

    async with _config_file(config, port, prefix=_FOLDER_PREFIX) as path:
        try:
            result = await run_once(
                [_program(), "--configtest", "-c", str(path)], time_limit=_CONFIGTEST_TIMEOUT
            )
        except SubprocessError as exc:
            if not await asyncio.to_thread(_client_is_present):
                raise TunnelConfigInvalid(_NO_CLIENT) from exc
            raise TunnelConfigInvalid(
                "Sift couldn't check the tunnel. Try saving it again."
            ) from exc
    if result.returncode != 0:
        said = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
        log.warning("tunnel.config_rejected", detail=said[:400], **_shape_of(config))
        raise TunnelConfigInvalid(
            "Sift can't open this configuration file. Download it from your VPN provider"
            " again, and don't change it."
        )


@asynccontextmanager
async def _config_file(
    config: str, port: int, *, prefix: str, listener: Listener | None = None
) -> AsyncIterator[Path]:
    # quirk: Windows ignores the mode a file is created with
    workspace = await asyncio.to_thread(tempfile.TemporaryDirectory, "", prefix)
    path = Path(workspace.name) / "tunnel.conf"
    try:
        sections = _http_section(port) + (
            _listener_sections(listener) if listener is not None else ""
        )
        await asyncio.to_thread(_write_private, path, config + sections)
        yield path
    finally:
        await asyncio.to_thread(workspace.cleanup)


def _write_private(path: Path, text: str) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(text)


class TunnelProcess:
    def __init__(self, spec: TunnelSpec, *, owner: str | None = None) -> None:
        self._spec = spec
        self._owner = owner or new_id()
        self._process: LongLivedChild | None = None
        self._ports: ListenPorts | None = None
        self._client_log: Path | None = None
        self._client_output: IO[bytes] | None = None
        self._client_said = ""
        self._leases = 0
        self._draining = False
        self._drained = asyncio.Event()
        self._drained.set()
        self._exit: tuple[ListenPorts, str] | None = None

    @property
    def proxy_url(self) -> str:
        if self._ports is None:
            raise self._not_available()
        return f"http://127.0.0.1:{self._ports.proxy}"

    @property
    def name(self) -> str:
        return self._spec.name

    @property
    def draining(self) -> bool:
        return self._draining

    def running(self) -> bool:
        return self._process is not None and self._process.returncode is None

    async def start(self, config: str, *, listener: Listener | None = None) -> None:
        if self.running():
            return
        lost = await client_fault()
        if lost is not None:
            raise TunnelClientLost(lost)
        try:
            for _attempt in range(_PORT_ATTEMPTS):
                if await self._start_on(config, _free_ports(), listener):
                    self._draining = False
                    log.info("tunnel.up", tunnel=self._spec.name)
                    return
        except BaseException:
            await self.stop_now()
            raise
        raise TunnelError(
            f"The tunnel {self._spec.name} didn't start because another app was using its"
            " ports. Try turning it on again."
        )

    async def _start_on(
        self, config: str, chosen: ListenPorts, listener: Listener | None = None
    ) -> bool:
        self._ports = chosen
        output = await asyncio.to_thread(self._open_client_log)
        async with _config_file(
            config, chosen.proxy, prefix=self._token(), listener=listener
        ) as path:
            try:
                child = await start_long_lived(
                    [_program(), "-c", str(path), "-i", f"127.0.0.1:{chosen.status}", "-s"],
                    stderr=output,
                )
            except SubprocessError as exc:
                raise _client_is_missing(exc) from exc
            self._process = child
            handshake = await self._await_handshake()
        exited = not self.running()
        strangers: list[ports.PortHolder] = []
        if handshake is not None and not exited:
            strangers = await self._strangers_on(chosen, child.pid)
            if not strangers:
                return True
        await self.stop_now()
        if exited:
            strangers = await self._strangers_on(chosen, child.pid)
        if strangers:
            for holder in strangers:
                await self._leave_or_end(holder)
            return False
        said = f" The tunnel program's message: {self._client_said}" if self._client_said else ""
        raise TunnelError(
            f"The tunnel {self._spec.name} didn't connect. Check that its configuration file"
            " is up to date and that the computer running Sift is connected to the internet."
            f"{said}"
        )

    def _token(self) -> str:
        return f"{_FOLDER_PREFIX}{self._owner}-"

    async def _strangers_on(self, chosen: ListenPorts, own_pid: int) -> list[ports.PortHolder]:
        found = await asyncio.gather(ports.holder_of(chosen.proxy), ports.holder_of(chosen.status))
        others = {
            holder.pid: holder for holder in found if holder is not None and holder.pid != own_pid
        }
        return list(others.values())

    async def _leave_or_end(self, holder: ports.PortHolder) -> None:
        if self._is_own_client(holder):
            log.warning("tunnel.orphan_ended", tunnel=self._spec.name, pid=holder.pid)
            await ports.end_process(holder.pid)
        elif _is_the_client_program(holder):
            log.warning("tunnel.foreign_client_left", tunnel=self._spec.name, pid=holder.pid)
        else:
            log.warning(
                "tunnel.port_taken", tunnel=self._spec.name, pid=holder.pid, program=holder.name
            )

    def _is_own_client(self, holder: ports.PortHolder) -> bool:
        return _is_the_client_program(holder) and self._token() in holder.command_line

    def _not_available(self) -> TunnelError:
        return TunnelError(
            f"The tunnel {self._spec.name} isn't connected. Turn it on in Settings > Sites and"
            " Tunnels, or select another connection."
        )

    def _open_client_log(self) -> IO[bytes]:
        handle, name = tempfile.mkstemp(prefix="sift-tunnel-log-")
        os.close(handle)
        self._client_log = Path(name)
        self._client_output = self._client_log.open("wb")
        return self._client_output

    def _close_client_log(self) -> None:
        if self._client_output is not None:
            with contextlib.suppress(OSError):
                self._client_output.close()
            self._client_output = None
        if self._client_log is not None:
            with contextlib.suppress(OSError):
                self._client_said = self._client_log.read_text(errors="replace").strip()[-300:]
            with contextlib.suppress(OSError):
                self._client_log.unlink()  # nosemgrep: sift-no-file-removal-outside-delete-trash
            self._client_log = None

    async def _await_handshake(self) -> int | None:
        deadline = time.monotonic() + TUNNEL_HANDSHAKE_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if not self.running():
                return None
            handshake = await self._read_handshake()
            if handshake:
                return handshake
            await asyncio.sleep(_POLL_INTERVAL)
        return None

    async def _read_metrics(self) -> tuple[int | None, str | None]:
        if self._ports is None:
            return None, None
        url = f"http://127.0.0.1:{self._ports.status}/metrics"
        timeout = aiohttp.ClientTimeout(total=_HEALTH_TIMEOUT)
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as session,
                session.get(url) as response,
            ):
                body = await response.text()
        except (aiohttp.ClientError, TimeoutError):
            return None, None
        handshake: int | None = None
        endpoint: str | None = None
        for line in body.splitlines():
            if line.startswith(_HANDSHAKE_FIELD):
                with contextlib.suppress(ValueError):
                    handshake = int(line.removeprefix(_HANDSHAKE_FIELD)) or None
            elif line.startswith(_ENDPOINT_FIELD):
                endpoint = line.removeprefix(_ENDPOINT_FIELD).rsplit(":", 1)[0].strip() or None
        return handshake, endpoint

    async def _read_handshake(self) -> int | None:
        return (await self._read_metrics())[0]

    async def server_address(self) -> str | None:
        return (await self._read_metrics())[1] if self.running() else None

    async def exit_address(self, *, again: bool = False) -> str | None:
        chosen = self._ports
        if chosen is None or not self.running():
            return None
        if not again and self._exit is not None and self._exit[0] is chosen:
            return self._exit[1]
        timeout = aiohttp.ClientTimeout(total=_EXIT_TIMEOUT)
        try:
            async with (
                await outbound_session(timeout=timeout) as session,
                session.get(EXIT_ECHO_URL, proxy=self.proxy_url) as response,
            ):
                if response.status != 200:
                    return None
                body = await response.content.read(_EXIT_MOST_BYTES)
        except (aiohttp.ClientError, TimeoutError, OSError):
            return None
        try:
            address = ipaddress.IPv4Address(body.decode("ascii").strip())
        except (UnicodeDecodeError, ValueError):
            return None
        if not address.is_global:
            return None
        if self._ports is chosen:
            self._exit = (chosen, str(address))
        return str(address)

    async def health(self) -> TunnelHealth:
        handshake, endpoint = await self._read_metrics() if self.running() else (None, None)
        fresh = handshake is not None and (time.time() - handshake) < TUNNEL_STALE_HANDSHAKE_SECONDS
        return TunnelHealth(
            name=self._spec.name,
            running=self.running(),
            up=self.running() and fresh,
            draining=self._draining,
            last_handshake_at=handshake,
            endpoint=endpoint,
        )

    @asynccontextmanager
    async def lease(self) -> AsyncIterator[str]:
        if self._draining or not self.running():
            raise self._not_available()
        self._leases += 1
        self._drained.clear()
        try:
            yield self.proxy_url
        finally:
            self._leases -= 1
            if self._leases == 0:
                self._drained.set()

    async def drain(self) -> None:
        self._draining = True
        await self._drained.wait()
        await self.stop_now()

    async def stop_now(self) -> None:
        self._draining = True
        process = self._process
        self._process = None
        self._ports = None
        if process is None or process.returncode is not None:
            if process is not None:
                await process.wait()
            await asyncio.to_thread(self._close_client_log)
            return
        with contextlib.suppress(ProcessLookupError):
            process.terminate()
        try:
            await process.wait(time_limit=_STOP_GRACE_SECONDS)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
        await asyncio.to_thread(self._close_client_log)
        log.info("tunnel.stopped", tunnel=self._spec.name)


__all__ = [
    "NATPMP_GATEWAY",
    "TUNNEL_BINARY",
    "ListenPorts",
    "Listener",
    "TunnelClientLost",
    "TunnelConfigInvalid",
    "TunnelError",
    "TunnelHealth",
    "TunnelProcess",
    "TunnelSpec",
    "validate_config",
]
