# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from sift.kernel.access import Viewer
from sift.kernel.tunnels import TunnelError
from sift.slices.swap.handshake import EXIT_WAIT_SECONDS
from sift.slices.swap.models import Chosen, Diff, KeptOutFiles, Offer, OfferScreen
from sift.slices.swap.transfer import Prepared
from sift.slices.swap.weight import Weight


class Hosting(Protocol):
    @property
    def public_ipv4(self) -> str: ...

    @property
    def external_port(self) -> int: ...


class Hoster(Protocol):
    async def host_on(
        self,
        tunnel_id: str,
        *,
        target_port: int,
        master_key: bytes,
        on_moved: Callable[[Any], Awaitable[None]] | None = None,
        on_lost: Callable[[TunnelError], Awaitable[None]] | None = None,
        prefer_port: int = 0,
    ) -> Hosting: ...

    async def stop_hosting(self, tunnel_id: str) -> None: ...


@runtime_checkable
class Switch(Protocol):
    async def list(self) -> Sequence[Any]: ...

    async def start(self, tunnel_id: str, master_key: bytes) -> None: ...

    async def stop(self, tunnel_id: str, *, drain: bool = True) -> None: ...


class Egress(Protocol):
    def through(self, route: str | None) -> AbstractAsyncContextManager[str | None]: ...


class Jobs(Protocol):
    async def enqueue(
        self,
        job_type: str,
        payload: Mapping[str, Any] | None = None,
        *,
        max_attempts: int = ...,
        requested_by: str | None = ...,
    ) -> str: ...


@dataclass(frozen=True, slots=True)
class Taken:
    """The guest's answer to the offer screen: the people it skipped and the files it unticked."""

    skipped: frozenset[int] = frozenset()
    unticked: frozenset[str] = frozenset()
    ticked: frozenset[str] = frozenset()


Answer = Callable[[Taken], Diff]

MakeOffer = Callable[..., Awaitable[Offer]]
Assess = Callable[[Offer, str], Awaitable[tuple[OfferScreen, Answer]]]
Land = Callable[..., Awaitable[object]]
PathOf = Callable[[Viewer, str], Awaitable[Path | None]]
Prepare = Callable[[Path, Path], Awaitable[Prepared]]
Weigh = Callable[[Viewer, Sequence[Chosen]], Awaitable[Weight]]
LeftOutPage = Callable[..., Awaitable[KeptOutFiles]]
ReadRoute = Callable[[], Awaitable[str | None]]
LandFingerprints = Callable[..., Awaitable[object]]
FaceModel = Callable[[], Awaitable[str | None]]
ExitOf = Callable[[str], Awaitable[str | None]]
ServerOf = Callable[[str], Awaitable[str | None]]


async def _no_fingerprints(*_args: object, **_kwargs: object) -> None:
    return None


async def _no_model() -> None:
    return None


async def _no_exit(_route: str) -> None:
    return None


async def _no_server(_route: str) -> None:
    return None


async def _read_within(read: Callable[[str], Awaitable[str | None]], route: str) -> str | None:
    try:
        return await asyncio.wait_for(read(route), EXIT_WAIT_SECONDS)
    except (TimeoutError, TunnelError, OSError):
        return None


def _not_wired(what: str) -> Callable[..., Awaitable[Any]]:
    async def missing(*_args: object, **_kwargs: object) -> Any:
        raise RuntimeError(f"{what} is not wired")

    return missing
