# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sift.kernel.config import Settings
from sift.kernel.db import Database
from sift.kernel.log import get_logger

log = get_logger(__name__)


class Landing(Protocol):
    @property
    def name(self) -> str: ...

    async def landed(
        self, path: Path, identity: str, settings: Settings, *, root_id: str | None
    ) -> None: ...


Builder = Callable[[Database], Landing]

_REGISTERED: dict[str, Builder] = {}

_DATABASE: Database | None = None
_BUILT: dict[str, Landing] = {}


@dataclass(frozen=True, slots=True)
class KnownShape:
    media_type: str
    probed_at: int | None
    acodec: str | None


async def known_shape(database: Database, identity: str, settings: Settings) -> KnownShape | None:
    from sift.kernel.content.identity import ContentStore

    asset = await ContentStore(database, settings).resolve_by_identity(identity)
    if asset is None:
        return None
    return KnownShape(
        media_type=str(asset.media_type), probed_at=asset.probed_at, acodec=asset.acodec
    )


def register_landing(name: str, builder: Builder) -> None:
    if name in _REGISTERED:
        raise ValueError(f"a landing named {name!r} is already registered")
    _REGISTERED[name] = builder


def registered_landings() -> dict[str, Builder]:
    return dict(_REGISTERED)


def install(database: Database | None) -> None:
    global _DATABASE
    _DATABASE = database
    _BUILT.clear()


async def landed(path: Path, identity: str, *, settings: Settings, root_id: str | None) -> None:
    if _DATABASE is None:
        return
    for name, builder in _REGISTERED.items():
        try:
            landing = _BUILT.get(name)
            if landing is None:
                landing = builder(_DATABASE)
                _BUILT[name] = landing
            await landing.landed(path, identity, settings, root_id=root_id)
        except Exception:
            log.exception("landing.failed", landing=name, path=str(path))
