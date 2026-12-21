# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page of one large folder walks its order's index and tests each file as it passes, so its
first rows cost a page and not the folder; a small one is read from its members. Both sides show
the same rows for every viewer."""

from __future__ import annotations

import asyncio
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Viewer, visibility_refill
from sift.kernel.access.constraints import AssetFilter, Where
from sift.kernel.access.repository import read_files
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, hide

pytestmark = pytest.mark.integration


async def _folders(temp_db: Database) -> dict[str, str]:
    """A root with a large folder, a folder inside it, and a small folder beside them."""
    ids = {name: new_id() for name in ("root", "big", "inner", "small")}
    async with temp_db.write() as c:
        await c.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'r', '/r', 0)",
            (ids["root"],),
        )
        for name, parent, path in (
            ("big", None, "big"),
            ("inner", "big", "big/inner"),
            ("small", None, "small"),
        ):
            await c.execute(
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?,"
                " ?)",
                (ids[name], ids["root"], ids[parent] if parent else None, path, name),
            )
    return ids


async def _add(temp_db: Database, ids: dict[str, str], count: int, start: int) -> list[str]:
    """`count` files, most in the large folder or the one inside it, every seventh in the small
    one, every fifth with a second copy in the other place; `added_at` ties so ids break them."""
    added: list[str] = []
    async with temp_db.write() as c:
        for index in range(start, start + count):
            asset_id = new_id()
            added.append(asset_id)
            places = ["small" if index % 7 == 0 else ("inner" if index % 3 else "big")]
            if index % 5 == 0:
                places.append("big" if places[0] == "small" else "small")
            await c.execute(
                "INSERT INTO assets (id, identity, media_type, original_filename, added_at)"
                " VALUES (?, ?, 'video', ?, ?)",
                (asset_id, f"digest-walk-{index}", f"f{index}.mp4", index % 11),
            )
            for place in places:
                await c.execute(
                    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                    " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                    (new_id(), asset_id, ids["root"], ids[place], f"{place}/{index}", "f"),
                )
    return added


def _in(folder_id: str) -> AssetFilter:
    return AssetFilter(where=Where("folder", (0,)), folder_scope=((folder_id,),))


def _ways(actors: Actors) -> list[Viewer]:
    admin = actors.admin
    return [
        admin,
        replace(admin, show_hidden=True),
        replace(admin, concealment=Concealment.PLACEHOLDER),
        actors.guest,
    ]


async def _shown(access: Repository, viewer: Viewer, folder_id: str) -> list[Any]:
    pages = []
    for sort in ("newest", "oldest", "name"):
        for limit, offset in ((1, 0), (7, 0), (7, 9)):
            page = await access.visible_assets(
                viewer, asset_filter=_in(folder_id), sort=sort, limit=limit, offset=offset
            )
            pages.append((page.total, [(view.asset.id, view.concealed) for view in page.items]))
    return pages


async def test_both_sides_of_a_folder_show_the_same_rows_for_every_viewer(
    access: Repository, actors: Actors, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The large folder walked and read from its members, the small one the same, for the admin
    with the vault shut, open and as locked tiles, and a guest shown the root."""
    ids = await _folders(temp_db)
    added = await _add(temp_db, ids, 60, 0)
    await access.grant(ObjectType.ROOT, ids["root"], actors.guest.id, Effect.SHARE)
    await hide(temp_db, "asset", added[3], actors.admin.id)
    await hide(temp_db, "folder", ids["inner"], actors.admin.id)
    chosen = read_files.FileReads._walks_folder
    sides: dict[str, set[bool]] = {"big": set(), "small": set()}
    for name in ("big", "small"):
        for viewer in _ways(actors):

            async def noted(self: Any, *args: Any, folder: str = name) -> bool:
                walks = await chosen(self, *args)
                sides[folder].add(walks)
                return walks

            with monkeypatch.context() as patched:
                patched.setattr(read_files.FileReads, "_walks_folder", noted)
                found = await _shown(access, viewer, ids[name])
            for side in (True, False):

                async def forced(*_: Any, side: bool = side) -> bool:
                    return side

                with monkeypatch.context() as patched:
                    patched.setattr(read_files.FileReads, "_walks_folder", forced)
                    assert await _shown(access, viewer, ids[name]) == found, (name, viewer, side)
    # The large folder holds most of the library and walks; the small one reads its members.
    assert sides == {"big": {True}, "small": {False}}


class _Stepped:
    """A plain connection counting the statement steps of every read."""

    def __init__(self, path: Path) -> None:
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.steps = 0
        self.connection.set_progress_handler(self._step, 1)

    def _step(self) -> int:
        self.steps += 1
        return 0

    async def fetch_all(self, statement: Any, params: Any = ()) -> list[Any]:
        return self.connection.execute(getattr(statement, "sql", statement), params).fetchall()

    async def fetch_one(self, statement: Any, params: Any = ()) -> Any:
        rows = await self.fetch_all(statement, params)
        return rows[0] if rows else None


def _cover_steps(path: Path, viewer: Viewer, folder_id: str) -> int:
    stepped = _Stepped(path)
    try:
        page = asyncio.run(
            FileReads(cast(Any, stepped), cast(Any, None)).visible_assets(
                viewer, asset_filter=_in(folder_id), limit=1, count_total=False
            )
        )
        assert len(page.items) == 1
        return stepped.steps
    finally:
        stepped.connection.close()


async def test_a_large_folders_first_file_costs_a_page_not_the_folder(
    access: Repository, actors: Actors, temp_db: Database, tmp_path: Path
) -> None:
    """Four times the files under the folder cost its cover almost nothing more."""
    ids = await _folders(temp_db)
    await _add(temp_db, ids, 200, 0)
    await temp_db.execute("ANALYZE")
    path = tmp_path / "test.sqlite3"
    small = await asyncio.to_thread(_cover_steps, path, actors.admin, ids["big"])
    await _add(temp_db, ids, 600, 200)
    # A write this large owes its counts to the pages; the read is measured once they are in.
    while await visibility_refill.next_page(temp_db):
        pass
    await temp_db.execute("ANALYZE")
    large = await asyncio.to_thread(_cover_steps, path, actors.admin, ids["big"])
    assert large < 1.5 * small, f"{small} steps under 200 files, {large} under 800"
