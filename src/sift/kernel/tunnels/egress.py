# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

from sift.kernel.tunnels.client import client_fault
from sift.kernel.tunnels.process import TunnelError, TunnelProcess
from sift.kernel.wiring import Part

DIRECT = "direct"

DIRECT_LABEL = "Direct"

SiteRouteReader = Callable[[str], Awaitable[str | None]]

DefaultRouteReader = Callable[[], Awaitable[str]]

SiteOf = Callable[[str], str | None]

TunnelStarter = Callable[[str], Awaitable[None]]

TunnelProblem = Callable[[str], Awaitable[str | None]]


@dataclass(frozen=True, slots=True)
class Route:
    proxy: str | None
    label: str
    tunnel_id: str | None = None
    address: str | None = None


async def _always_direct() -> str:
    return DIRECT


async def _no_override(_key: str) -> None:
    return None


def _no_site(_url: str) -> None:
    return None


async def _already_running(_tunnel_id: str) -> None:
    return None


async def _no_reason(_tunnel_id: str) -> None:
    return None


class EgressRouter:
    def __init__(
        self,
        tunnels: dict[str, TunnelProcess],
        *,
        read_default: DefaultRouteReader = _always_direct,
        read_site: SiteRouteReader = _no_override,
        ensure_started: TunnelStarter = _already_running,
        site_of: SiteOf = _no_site,
        why_down: TunnelProblem = _no_reason,
    ) -> None:
        self._tunnels = tunnels
        self._why_down = why_down
        self._read_default = read_default
        self._read_site = read_site
        self._ensure_started = ensure_started
        self._site_of = site_of

    async def route_of(self, url: str) -> str:
        site = self._site_of(url)
        if site is not None:
            chosen = await self._read_site(site)
            if chosen:
                return chosen
        return await self._read_default()

    @asynccontextmanager
    async def route_for(self, url: str) -> AsyncIterator[str | None]:
        async with self.take(url) as taken:
            yield taken.proxy

    @asynccontextmanager
    async def take(self, url: str) -> AsyncIterator[Route]:
        route = await self.route_of(url)
        async with self._hold(route) as (proxy, tunnel):
            if tunnel is None:
                yield Route(proxy=None, label=DIRECT_LABEL)
                return
            yield Route(
                proxy=proxy,
                label=tunnel.name,
                tunnel_id=route,
                address=await tunnel.server_address(),
            )

    @asynccontextmanager
    async def through(self, route: str | None) -> AsyncIterator[str | None]:
        async with self._hold(route) as (proxy, _tunnel):
            yield proxy

    @asynccontextmanager
    async def _hold(
        self, route: str | None
    ) -> AsyncIterator[tuple[str | None, TunnelProcess | None]]:
        if route is None or route == DIRECT:
            yield None, None
            return
        await self._ensure_started(route)
        tunnel = self._tunnels.get(route)
        if tunnel is None or not tunnel.running():
            lost = await client_fault()
            if lost is not None:
                raise TunnelError(lost)
        if tunnel is None:
            why = await self._why_down(route)
            raise TunnelError(
                why
                or (
                    "Sift didn't connect because the tunnel for this connection was deleted. Select"
                    " another tunnel, then try again."
                )
            )
        async with tunnel.lease() as proxy:
            yield proxy, tunnel


__all__ = [
    "DIRECT",
    "DIRECT_LABEL",
    "DefaultRouteReader",
    "EgressRouter",
    "Route",
    "SiteOf",
    "SiteRouteReader",
    "TunnelProblem",
    "TunnelStarter",
]


EGRESS: Part[EgressRouter] = Part("egress")
