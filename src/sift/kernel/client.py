# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
import secrets
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Final, Literal, Protocol, cast

CLIENT_HEADER: Final = "sift-client"

DEVICE_COOKIE_NAME: Final = "sift_device"

# quirk: A browser keeps no cookie longer than 400 days
DEVICE_COOKIE_SECONDS: Final = 400 * 24 * 60 * 60

ClientKind = Literal["app", "computer", "phone", "tablet", "remote", "unknown"]

CLIENT_KINDS: Final[frozenset[str]] = frozenset(
    {"app", "computer", "phone", "tablet", "remote", "unknown"}
)

_DEVICE_SHAPE: Final = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


@dataclass(frozen=True, slots=True)
class Client:
    kind: ClientKind
    device: str | None


UNKNOWN: Final = Client("unknown", None)


class Carries(Protocol):
    @property
    def headers(self) -> Mapping[str, str]: ...

    @property
    def cookies(self) -> Mapping[str, str]: ...


def kind_from(said: str | None) -> ClientKind:
    word = (said or "").strip().lower()
    return cast("ClientKind", word) if word in CLIENT_KINDS else "unknown"


def device_from(said: str | None) -> str | None:
    if said is None or not _DEVICE_SHAPE.fullmatch(said):
        return None
    return said


def new_device() -> str:
    return secrets.token_urlsafe(16)


def client_of(connection: Carries) -> Client:
    return Client(
        kind=kind_from(connection.headers.get(CLIENT_HEADER)),
        device=device_from(connection.cookies.get(DEVICE_COOKIE_NAME)),
    )


_CURRENT: ContextVar[Client | None] = ContextVar("sift_client", default=None)


def enter(client: Client) -> None:
    _CURRENT.set(client)


def current() -> Client | None:
    return _CURRENT.get()
