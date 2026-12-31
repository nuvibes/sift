# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tunnel a guest joins through: switched on for the join and off again at its end, and
checked against the server and the exit the token names."""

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
    """The sessions' calls on the guest's own tunnel (`SwapSessions`)."""

    hoster: Hoster
    server_of: ServerOf
    exit_of: ExitOf

    async def _tunnel_ready(self, route: str, token: Token, master_key: bytes) -> bool:
        """The tunnel to join through running and on another server than the token's: whether
        joining switched it on (`_switch_on`). A refusal leaves it as it was found."""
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
        """The tunnel to join through running, started here if it is off: True when joining started
        it, so the session's end turns it off again. One that will not start refuses to join, in
        the tunnel's own words and by its name, before any session exists."""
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
        """Turn off a tunnel joining turned on, as the session ends: it was off before."""
        tunnels = self.hoster
        if not switched_on or not isinstance(tunnels, Switch):
            return
        try:
            await tunnels.stop(route)
        except TunnelError as error:
            log.warning("swap.tunnel_not_switched_off", detail=str(error))

    async def _same_server(self, route: str, token: Token) -> bool:
        """Whether the guest's own tunnel is on the host's VPN server. Unknown (no answer in time,
        or none at all) is not the same: the join goes ahead.

        The server first: two configurations for one server leave from different exits, and a
        dial between them is answered by the server all the same. The exit after it, for a token
        whose server is unknown and for the same configuration on both sides. Both reads share
        one wait (`EXIT_WAIT_SECONDS`), the tunnel's start included."""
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
