# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the end of an asset takes with it in stores no foreign key reaches; a gate checks it."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from sift.kernel.db import Database
from sift.kernel.log import get_logger

log = get_logger(__name__)


class Forgetting(Protocol):
    """One store that holds asset ids the database cannot cascade, and how to clear them."""

    @property
    def name(self) -> str: ...

    async def forget(self, asset_ids: Sequence[str]) -> int:
        """Drop everything held about these assets; returns a count for the log."""
        ...


#: Registration happens at import, before a database exists.
Builder = Callable[[Database], Forgetting]


@dataclass(frozen=True, slots=True)
class RemovedFile:
    """One place a file removed from Sift sat: its path, size and age, and the identity of its
    bytes, so a moved copy is known too. `mtime_ns` is 0 for a picture in an archive; `identity` is
    None for a file whose identity was never taken. `asset_id` is the file it was, None where that
    is not known."""

    root_id: str
    rel_path: str
    size_bytes: int
    mtime_ns: int
    identity: str | None
    asset_id: str | None = None


@dataclass(frozen=True, slots=True)
class Registered:
    #: Stated so the gate can check every uncascaded asset-id column against them.
    tables: tuple[str, ...]
    build: Builder


_REGISTERED: dict[str, Registered] = {}


def register_forgetting(name: str, tables: Sequence[str], builder: Builder) -> None:
    """Claim a name and its tables; a repeated name or a table claimed twice is a bug."""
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
    """Every table somebody has taken responsibility for, and which store did."""
    return {table: name for name, entry in _REGISTERED.items() for table in entry.tables}


#: Told that a library folder, or one inside it, has left the library, after the write.
FolderGone = Callable[[Database], Awaitable[object]]

_FOLDERS_GONE: dict[str, FolderGone] = {}


def register_folder_forgetting(name: str, listener: FolderGone) -> None:
    """Claim a name for what is let go once a folder has left; a repeated name is a bug."""
    if name in _FOLDERS_GONE:
        raise ValueError(f"a folder forgetting named {name!r} is already registered")
    _FOLDERS_GONE[name] = listener


async def forget_gone_folders(database: Database) -> None:
    """Let go of what waits for a folder that is no longer in the library."""
    for name, listener in _FOLDERS_GONE.items():
        try:
            await listener(database)
        except Exception:
            # The removal is durable, as in `forget_everywhere`.
            log.exception("forgetting.failed", store=name)


async def forget_everywhere(database: Database, asset_ids: Sequence[str]) -> dict[str, int]:
    """Clear these assets from every declared store, after the removing write commits."""
    if not asset_ids:
        return {}
    cleared: dict[str, int] = {}
    for name, entry in _REGISTERED.items():
        try:
            cleared[name] = await entry.build(database).forget(asset_ids)
        except Exception:
            # The delete is durable; a loud line and the next store, never a failed delete.
            log.exception("forgetting.failed", store=name, assets=len(asset_ids))
    return cleared
