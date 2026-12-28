# SPDX-License-Identifier: AGPL-3.0-or-later
"""Library folders at new places, together: the rows of `LibraryStore.relocate_roots`.

The switch writes only the folders' own rows, a handful, in one transaction. The sizes and modified
times found at the new place follow a page per write (`write_times`), so a scan after them finds
every file as it was and reads none, and no write holds the library's one writer for long."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.config import Settings
from sift.kernel.content.library import (
    LibraryError,
    Root,
    RootKind,
    RootOverlap,
    check_name,
    check_not_reserved,
    overlaps,
    resolve_directory,
    root_from_row,
)
from sift.kernel.db import Connection, Database, Row
from sift.kernel.log import get_logger

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class NewTimes:
    """What the new place holds for one library folder, as a scan would see it: one page."""

    root_id: str
    #: (rel_path, size, modified second) of each plain file found the size the rows record.
    files: Sequence[tuple[str, int, int]] = ()
    #: (rel_path, modified second) of each archive whose pictures the rows hold.
    archives: Sequence[tuple[str, int]] = ()
    #: (rel_path, modified time) of each folder listed there; "" is the library folder itself.
    folders: Sequence[tuple[str, float | None]] = field(default_factory=tuple)


_ROOTS = "SELECT * FROM library_roots ORDER BY id"
_RELOCATE_ROOT = (
    "UPDATE library_roots SET name = ?, abs_path = ?, kind = ? WHERE id = ? RETURNING *"
)
#: A path no folder can have, held for a moment while libraries change places.
_PARKED = "\x00moving:"
_PARK_ROOT = "UPDATE library_roots SET abs_path = ? WHERE id = ?"
_RENAME_ROOT_FOLDER = "UPDATE folders SET name = ? WHERE root_id = ? AND parent_id IS NULL"

_FILE_TIME = (
    "UPDATE asset_locations SET mtime = ? "
    "WHERE root_id = ? AND rel_path = ? AND archive_rel_path IS NULL "
    "AND (size_bytes = ? OR size_bytes IS NULL)"
)
_ARCHIVE_PICTURES_TIME = (
    "UPDATE asset_locations SET mtime = ? WHERE root_id = ? AND archive_rel_path = ?"
)
_FOLDER_TIME = "UPDATE folders SET seen_mtime = ? WHERE root_id = ? AND rel_path = ?"

_KNOWN = """
SELECT l.asset_id, l.rel_path, l.size_bytes, l.archive_rel_path, a.identity, a.identity_version
  FROM asset_locations l JOIN assets a ON a.id = l.asset_id
 WHERE l.root_id = ?
"""


async def known(database: Database, root_id: str) -> list[Row]:
    """Each place a file has in one library: the file, its path, size, the archive it is inside, if
    any, and the fingerprint of what it holds."""
    return await database.fetch_all(_KNOWN, (root_id,))


def refuse_overlaps(paths: Mapping[str, Path], names: Mapping[str, str]) -> None:
    """Refuse a set of library folders where two are the same or one is inside another."""
    ordered = sorted(paths.items(), key=lambda pair: (len(pair[1].parts), str(pair[1])))
    for at, (one_id, one) in enumerate(ordered):
        for other_id, other in ordered[at + 1 :]:
            if one == other:
                raise RootOverlap(
                    f"'{names.get(one_id, one.name)}' and '{names.get(other_id, other.name)}' "
                    "would be the same folder. Leave one of the two out, or choose another "
                    "location."
                )
            if overlaps(one, other):
                raise RootOverlap(
                    f"'{names.get(one_id, one.name)}' and '{names.get(other_id, other.name)}' "
                    "would be inside one another, and library folders can't be. Leave one of the "
                    "two out, or choose another location."
                )


async def relocate(
    database: Database,
    settings: Settings,
    moves: Mapping[str, tuple[Path, RootKind]],
    *,
    inside: Callable[[Connection], Awaitable[None]] | None = None,
) -> list[Root]:
    """Every rule adding a folder keeps, asked of the state AFTER the change, so two libraries may
    trade places; then the paths and the caller's own rows (`inside`) in ONE transaction."""
    resolved: dict[str, tuple[Path, RootKind]] = {}
    for root_id, (path, kind) in moves.items():
        found = await asyncio.to_thread(resolve_directory, path)
        await asyncio.to_thread(check_not_reserved, found, settings)
        resolved[root_id] = (found, kind)

    async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
        rows = {str(row["id"]): row for row in await connection.execute_fetchall(_ROOTS)}
        if any(root_id not in rows for root_id in resolved):
            raise LibraryError("That library folder is no longer part of your library.")
        after = {root_id: Path(str(row["abs_path"])) for root_id, row in rows.items()}
        after.update({root_id: path for root_id, (path, _) in resolved.items()})
        refuse_overlaps(after, {root_id: str(row["name"]) for root_id, row in rows.items()})

        # Parked first, so two libraries trading places never hold one path at the same time.
        for root_id in resolved:
            await connection.execute(_PARK_ROOT, (_PARKED + root_id, root_id))
        moved: list[Root] = []
        for root_id, (path, kind) in resolved.items():
            written = list(
                await connection.execute_fetchall(
                    _RELOCATE_ROOT,
                    (check_name(path.name or str(path)), str(path), kind.value, root_id),
                )
            )
            root = root_from_row(written[0])
            # The library's own folder row is named after the directory, so it moves with it.
            await connection.execute(_RENAME_ROOT_FOLDER, (root.name, root_id))
            moved.append(root)
        if inside is not None:
            await inside(connection)

    log.info("library.roots_relocated", count=len(moved))
    return moved


async def write_times(
    database: Database,
    one: NewTimes,
    *,
    inside: Callable[[Connection], Awaitable[None]],
) -> None:
    """One page of what a new place holds, written onto the rows of its files with the caller's own
    rows (`inside`) in one write. Written again, it changes nothing."""
    async with database.write() as connection:
        await connection.executemany(
            _FILE_TIME,
            [(mtime, one.root_id, rel_path, size) for rel_path, size, mtime in one.files],
        )
        await connection.executemany(
            _ARCHIVE_PICTURES_TIME,
            [(mtime, one.root_id, rel_path) for rel_path, mtime in one.archives],
        )
        await connection.executemany(
            _FOLDER_TIME,
            [(seen_at, one.root_id, rel_path) for rel_path, seen_at in one.folders],
        )
        await inside(connection)
