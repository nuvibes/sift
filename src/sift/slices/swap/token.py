# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import base64
import binascii
import ipaddress
import os
import re
import struct
from dataclasses import dataclass, field

from sift.slices.swap.device import ID_BYTES, group, id_bytes, id_from_bytes

VERSION = 3

LENGTH = 67

_SHORTEST = 63

LIFETIME_SECONDS = 24 * 60 * 60

_SKEW_SECONDS = 10 * 60

SECRET_BYTES = 32

SENTENCE = "This token contains your VPN server's IP address, not your own, and it only works once."

_LAYOUT = struct.Struct(">B4sH32sI20s4s")
if _LAYOUT.size != LENGTH:  # pragma: no cover
    raise RuntimeError("the token layout and its length disagree")

_NO_SERVER = bytes(4)

_SPACE = re.compile(r"\s+")


class TokenRefused(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Token:
    address: str
    port: int
    secret: bytes = field(repr=False)
    expires: int
    host_device: str
    server: str | None = None

    @property
    def text(self) -> str:
        packed = _LAYOUT.pack(
            VERSION,
            ipaddress.IPv4Address(self.address).packed,
            self.port,
            self.secret,
            self.expires,
            id_bytes(self.host_device),
            _NO_SERVER if self.server is None else ipaddress.IPv4Address(self.server).packed,
        )
        return group(base64.b32encode(packed).decode("ascii").rstrip("="))


def server_or_none(address: str | None) -> str | None:
    if not address:
        return None
    try:
        parsed = ipaddress.ip_address(address.strip().strip("[]"))
    except ValueError:
        return None
    if not isinstance(parsed, ipaddress.IPv4Address) or not parsed.is_global:
        return None
    if parsed.is_multicast:
        return None
    return str(parsed)


def _check_address(address: str) -> str:
    try:
        parsed = ipaddress.IPv4Address(address)
    except ValueError as error:
        raise TokenRefused(
            "This token doesn't have an address Sift can connect to. Ask the other person to"
            " start a new Swap."
        ) from error
    if not parsed.is_global or parsed.is_multicast:
        raise TokenRefused(
            "This token doesn't have an address Sift can connect to. Ask the other "
            "person to start a new Swap."
        )
    return str(parsed)


def mint(
    public_ipv4: str,
    external_port: int,
    host_device: str,
    now: int,
    *,
    secret: bytes | None = None,
    server: str | None = None,
) -> Token:
    if not 0 < external_port < 65536:
        raise ValueError("the external port is not a port")
    key = os.urandom(SECRET_BYTES) if secret is None else secret
    if len(key) != SECRET_BYTES:
        raise ValueError("a token's secret is 32 bytes")
    id_bytes(host_device)
    return Token(
        address=_check_address(public_ipv4),
        port=external_port,
        secret=key,
        expires=now + LIFETIME_SECONDS,
        host_device=host_device,
        server=server_or_none(server),
    )


def parse(text: str, now: int) -> Token:
    cleaned = _SPACE.sub("", text or "").replace("-", "").upper()
    if not cleaned or len(cleaned) > 2 * LENGTH:
        raise TokenRefused(
            "That isn't a Swap token. Paste the whole token the other person sent you."
        )
    ip, port, secret, expires, device, server_packed = _unpacked(cleaned)
    if expires <= now:
        raise TokenRefused("This token expired. Ask the other person to start a new Swap.")
    if expires > now + LIFETIME_SECONDS + _SKEW_SECONDS:
        raise TokenRefused(
            "That isn't a Swap token. Paste the whole token the other person sent you."
        )
    if port == 0:
        raise TokenRefused(
            "This token doesn't have an address Sift can connect to. Ask the other "
            "person to start a new Swap."
        )
    if len(device) != ID_BYTES:  # pragma: no cover
        raise TokenRefused(
            "That isn't a Swap token. Paste the whole token the other person sent you."
        )
    server = _server_in(server_packed)
    return Token(
        address=_check_address(str(ipaddress.IPv4Address(ip))),
        port=port,
        secret=secret,
        expires=expires,
        host_device=id_from_bytes(device),
        server=server,
    )


FROM_OLDER = (
    "This token is from an older version of Sift. Ask the other person to update"
    " Sift, then start a new Swap."
)
FROM_NEWER = "This token is from a newer version of Sift. Update Sift, then join again."


def _unpacked(cleaned: str) -> tuple[bytes, int, bytes, int, bytes, bytes]:
    try:
        packed = base64.b32decode(cleaned + "=" * (-len(cleaned) % 8))
    except (binascii.Error, ValueError) as error:
        raise TokenRefused(
            "That isn't a Swap token. Paste the whole token the other person sent you."
        ) from (error)
    if len(packed) < _SHORTEST:
        raise TokenRefused(
            "That isn't a Swap token. Paste the whole token the other person sent you."
        )
    if 0 < packed[0] < VERSION:
        raise TokenRefused(FROM_OLDER)
    if packed[0] > VERSION:
        raise TokenRefused(FROM_NEWER)
    if packed[0] != VERSION or len(packed) != LENGTH:
        raise TokenRefused(
            "That isn't a Swap token. Paste the whole token the other person sent you."
        )
    _version, ip, port, secret, expires, device, server_packed = _LAYOUT.unpack(packed)
    return ip, port, secret, expires, device, server_packed


def _server_in(server_packed: bytes) -> str | None:
    server: str | None = None
    if server_packed != _NO_SERVER:
        server = server_or_none(str(ipaddress.IPv4Address(server_packed)))
        if server is None:
            raise TokenRefused(
                "That isn't a Swap token. Paste the whole token the other person sent you."
            )
    return server
