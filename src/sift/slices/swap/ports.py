# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a swap session is handed at the composition root, and what an install without each does."""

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
    """What the tunnel manager answers a host with (`kernel.tunnels.Hosting`)."""

    @property
    def public_ipv4(self) -> str: ...

    @property
    def external_port(self) -> int: ...


class Hoster(Protocol):
    """The tunnel manager's two calls a host makes (`kernel.tunnels.TunnelStore`)."""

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
    """The tunnel manager's switch, for joining through a tunnel that is off (`TunnelStore`)."""

    async def list(self) -> Sequence[Any]: ...

    async def start(self, tunnel_id: str, master_key: bytes) -> None: ...

    async def stop(self, tunnel_id: str, *, drain: bool = True) -> None: ...


class Egress(Protocol):
    """The guest's way out (`kernel.tunnels.EgressRouter.through`): its tunnel's proxy, held."""

    def through(self, route: str | None) -> AbstractAsyncContextManager[str | None]: ...


class Jobs(Protocol):
    """The one call on the job queue a session makes."""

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
    ticked: frozenset[str] = frozenset()  # files that only look like one here, to come anyway


#: The diff for the guest's answer (`diff.answer`), over the assessment made as the offer came.
Answer = Callable[[Taken], Diff]

#: The host's offer for what was chosen (`offer.offer_for`), held to `only=` where given.
MakeOffer = Callable[..., Awaitable[Offer]]
#: The guest's reading of an offer as it arrives: what the offer screen draws, and its answer.
Assess = Callable[[Offer, str], Awaitable[tuple[OfferScreen, Answer]]]
#: The guest's landing of one received file (`ingest.land`, bound at boot).
Land = Callable[..., Awaitable[object]]
#: Where the host's file is on disk, through the one vault-shut check that may serve bytes.
PathOf = Callable[[Viewer, str], Awaitable[Path | None]]
#: The sender's look, strip and measure (`transfer.prepare`, bound to the settings).
Prepare = Callable[[Path, Path], Awaitable[Prepared]]
#: What the picks would offer and leave out, read with the vault shut (`weight.weigh`).
Weigh = Callable[[Viewer, Sequence[Chosen]], Awaitable[Weight]]
LeftOutPage = Callable[..., Awaitable[KeptOutFiles]]
#: The tunnel chosen last for joining a swap (the `swap.guest_tunnel` setting), or None.
ReadRoute = Callable[[], Awaitable[str | None]]
#: The guest's landing of people offered for their facial fingerprints alone (bound at boot).
LandFingerprints = Callable[..., Awaitable[object]]
#: The face model this install uses, for the guest's hello, or None when faces are off.
FaceModel = Callable[[], Awaitable[str | None]]
#: The public IPv4 address a tunnel leaves from, and its VPN server's; None where unread.
ExitOf = Callable[[str], Awaitable[str | None]]
ServerOf = Callable[[str], Awaitable[str | None]]


async def _no_fingerprints(*_args: object, **_kwargs: object) -> None:
    return None  # an install wired without the face feature


async def _no_model() -> None:
    return None  # an install wired without the face feature


async def _no_exit(_route: str) -> None:
    return None  # an install wired without a tunnel manager that reads one


async def _no_server(_route: str) -> None:
    return None  # an install wired without a tunnel manager that reads one


async def _read_within(read: Callable[[str], Awaitable[str | None]], route: str) -> str | None:
    """One of a tunnel's addresses, or None when it has no answer within `EXIT_WAIT_SECONDS`."""
    try:
        return await asyncio.wait_for(read(route), EXIT_WAIT_SECONDS)
    except (TimeoutError, TunnelError, OSError):
        return None


def _not_wired(what: str) -> Callable[..., Awaitable[Any]]:
    async def missing(*_args: object, **_kwargs: object) -> Any:
        raise RuntimeError(f"{what} is not wired")

    return missing
