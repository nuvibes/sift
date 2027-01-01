# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re

from sift.kernel.settings_registry import SettingError, register_setting, retire_setting
from sift.slices.swap import schema as schema
from sift.slices.swap.router import router
from sift.slices.swap.session import (
    SESSIONS,
    SWAP_SESSION,
    SwapRefused,
    SwapSessions,
    Taken,
    register_handlers,
)
from sift.slices.swap.store import SessionStore, peer_devices

DEFAULT_TUNNEL_KEY = "swap.default_tunnel"
_JOIN_TUNNEL_KEY = "swap.guest_tunnel"

_TUNNEL_ID = re.compile(r"\A[A-Za-z0-9_-]{0,64}\Z")


def _tunnel_id(value: object) -> str:
    if not isinstance(value, str) or not _TUNNEL_ID.match(value):
        raise SettingError("choose one of your tunnels")
    return value


register_setting(
    key=DEFAULT_TUNNEL_KEY,
    scope="app",
    default="",
    validator=_tunnel_id,
    section="Sites and Tunnels",
    label="Default tunnel",
    help="Set the default tunnel used for a Swap.",
    names_a_tunnel=True,
)
retire_setting(
    _JOIN_TUNNEL_KEY,
    into=(DEFAULT_TUNNEL_KEY,),
    read=lambda now: now[0],
    write=lambda value, _now: (value,),
    why="One default tunnel covers every Swap, not joining alone",
)

__all__ = [
    "DEFAULT_TUNNEL_KEY",
    "SESSIONS",
    "SWAP_SESSION",
    "SessionStore",
    "SwapRefused",
    "SwapSessions",
    "Taken",
    "peer_devices",
    "register_handlers",
    "router",
]
