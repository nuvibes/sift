# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio

from sift.kernel.log import get_logger
from sift.kernel.tunnels import TunnelError
from sift.slices.swap.handshake import (
    EXIT_WAIT_SECONDS,
    SAME_SERVER,
    TUNNEL_FIELD,
    SwapRefused,
)
from sift.slices.swap.ports import ExitOf, Hoster, ServerOf, Switch
from sift.slices.swap.token import Token, server_or_none

log = get_logger("sift.slices.swap.session")


class GuestTunnelMixin:
    hoster: Hoster
    server_of: ServerOf
    exit_of: ExitOf

    async def _tunnel_ready(self, route: str, token: Token, master_key: bytes) -> bool:
        switched_on = await self._switch_on(route, master_key)
        try:
            if await self._same_server(route, token):
                log.info("swap.same_server")
                raise SwapRefused(SAME_SERVER, field=TUNNEL_FIELD)
        except BaseException:
            await self.switch_off(route, switched_on)
            raise
        return switched_on

    async def _switch_on(self, route: str, master_key: bytes) -> bool:
        tunnels = self.hoster
        if not isinstance(tunnels, Switch):
            return False
        view = next((one for one in await tunnels.list() if one.id == route), None)
        if view is None or view.running:
            return False
        try:
            await tunnels.start(route, master_key)
        except TunnelError as error:
            log.info("swap.tunnel_would_not_start", detail=str(error))
            raise SwapRefused(
                f"The tunnel {view.name} is off and couldn't start. {error}", field=TUNNEL_FIELD
            ) from None
        log.info("swap.tunnel_switched_on")
        return not view.enabled

    async def switch_off(self, route: str, switched_on: bool) -> None:
        tunnels = self.hoster
        if not switched_on or not isinstance(tunnels, Switch):
            return
        try:
            await tunnels.stop(route)
        except TunnelError as error:
            log.warning("swap.tunnel_not_switched_off", detail=str(error))

    async def _same_server(self, route: str, token: Token) -> bool:
        try:
            return await asyncio.wait_for(self._on_their_server(route, token), EXIT_WAIT_SECONDS)
        except (TimeoutError, TunnelError, OSError):
            return False

    async def _on_their_server(self, route: str, token: Token) -> bool:
        if token.server is not None:
            try:
                server = server_or_none(await self.server_of(route))
            except (TunnelError, OSError):
                server = None
            if server is not None and server == token.server:
                return True
        exit_address = await self.exit_of(route)
        return exit_address is not None and exit_address == token.address
