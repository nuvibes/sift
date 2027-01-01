# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from sift.kernel.db import Database
from sift.kernel.log import get_logger

log = get_logger(__name__)


class Forgetting(Protocol):
    @property
    def name(self) -> str: ...

    async def forget(self, asset_ids: Sequence[str]) -> int: ...


Builder = Callable[[Database], Forgetting]


@dataclass(frozen=True, slots=True)
class RemovedFile:
    root_id: str
    rel_path: str
    size_bytes: int
    mtime_ns: int
    identity: str | None
    asset_id: str | None = None


@dataclass(frozen=True, slots=True)
class Registered:
    tables: tuple[str, ...]
    build: Builder


_REGISTERED: dict[str, Registered] = {}


def register_forgetting(name: str, tables: Sequence[str], builder: Builder) -> None:
    if name in _REGISTERED:
        raise ValueError(f"a forgetting named {name!r} is already registered")
    if not tables:
        raise ValueError(f"the forgetting named {name!r} names no table, so nothing checks it")
    for table in tables:
        owner = declared_tables().get(table)
        if owner is not None:
            raise ValueError(
                f"{table!r} is already cleared by {owner!r}, so {name!r} cannot own it"
            )
    _REGISTERED[name] = Registered(tables=tuple(tables), build=builder)


def registered_forgettings() -> dict[str, Registered]:
    return dict(_REGISTERED)


def declared_tables() -> dict[str, str]:
    return {table: name for name, entry in _REGISTERED.items() for table in entry.tables}


FolderGone = Callable[[Database], Awaitable[object]]

_FOLDERS_GONE: dict[str, FolderGone] = {}


def register_folder_forgetting(name: str, listener: FolderGone) -> None:
    if name in _FOLDERS_GONE:
        raise ValueError(f"a folder forgetting named {name!r} is already registered")
    _FOLDERS_GONE[name] = listener


async def forget_gone_folders(database: Database) -> None:
    for name, listener in _FOLDERS_GONE.items():
        try:
            await listener(database)
        except Exception:
            log.exception("forgetting.failed", store=name)


async def forget_everywhere(database: Database, asset_ids: Sequence[str]) -> dict[str, int]:
    if not asset_ids:
        return {}
    cleared: dict[str, int] = {}
    for name, entry in _REGISTERED.items():
        try:
            cleared[name] = await entry.build(database).forget(asset_ids)
        except Exception:
            log.exception("forgetting.failed", store=name, assets=len(asset_ids))
    return cleared
