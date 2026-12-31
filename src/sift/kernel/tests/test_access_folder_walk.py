# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page of one large folder walks its order's index and tests each file as it passes, so its
first rows cost a page and not the folder; a small one is read from its members, and several are
one list. Every side shows the same rows for every viewer."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Viewer, visibility_refill
from sift.kernel.access.constraints import AnyOf, AssetFilter, FolderDepth, Where
from sift.kernel.access.repository import read_files
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, hide
from sift.testing.steps import Counted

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


def _any(ids: dict[str, str], *names: str) -> AssetFilter:
    return AssetFilter(
        where=AnyOf(tuple(Where("folder", (n,)) for n in range(len(names)))),
        folder_scope=tuple((ids[name],) for name in names),
    )


def _ways(actors: Actors) -> list[Viewer]:
    admin = actors.admin
    return [
        admin,
        replace(admin, show_hidden=True),
        replace(admin, concealment=Concealment.PLACEHOLDER),
        actors.guest,
    ]


async def _shown(access: Repository, viewer: Viewer, asked: AssetFilter) -> list[Any]:
    pages: list[Any] = []
    for sort in ("newest", "oldest", "name_az", "random", "rating"):
        for limit, offset in ((1, 0), (7, 0), (7, 9), (7, 58)):
            page = await access.visible_assets(
                viewer, asset_filter=asked, sort=sort, seed=5, limit=limit, offset=offset
            )
            rows = [(view.asset.id, view.concealed) for view in page.items]
            pages.append((page.total, page.total_bytes, rows))
            if rows and sort != "rating":
                page = await access.visible_assets(
                    viewer, asset_filter=asked, sort=sort, seed=5, limit=limit, after=rows[-1][0]
                )
                following = [view.asset.id for view in page.items]
                pages.append((page.total, page.total_bytes, following))
    return pages


@pytest.fixture
async def folders(access: Repository, actors: Actors, temp_db: Database) -> dict[str, str]:
    """`_folders` with sixty files, all shown to the guest, some hidden by the admin."""
    ids = await _folders(temp_db)
    added = await _add(temp_db, ids, 60, 0)
    await access.grant(ObjectType.ROOT, ids["root"], actors.guest.id, Effect.SHARE)
    await hide(temp_db, "asset", added[3], actors.admin.id)
    await hide(temp_db, "folder", ids["inner"], actors.admin.id)
    return ids


async def _shown_by_every_side(
    access: Repository, viewer: Viewer, asked: AssetFilter, monkeypatch: pytest.MonkeyPatch
) -> list[Any]:
    """What a wall shows read from its members, listed and walked, and walked file by file."""
    found = []
    for copies in (0, 1, 10_000):

        async def sized(*_: Any, copies: int = copies) -> int:
            return copies

        with monkeypatch.context() as patched:
            patched.setattr(read_files.FileReads, "_copies_of", sized)
            patched.setattr(read_files, "walks_order", lambda kept, _library: kept > 0)
            found.append(await _shown(access, viewer, asked))
    return found


async def test_every_side_of_a_folder_shows_the_same_rows_for_every_viewer(
    access: Repository, actors: Actors, folders: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The large folder and the small one, for the admin with the vault shut, open and as locked
    tiles, and a guest shown the root."""
    for name in ("big", "small"):
        for viewer in _ways(actors):
            shown = await _shown(access, viewer, _in(folders[name]))
            sides = await _shown_by_every_side(access, viewer, _in(folders[name]), monkeypatch)
            assert sides == [shown] * 3, (name, viewer)


async def test_the_side_is_picked_by_the_copies_under_the_folders(
    access: Repository, actors: Actors, folders: dict[str, str]
) -> None:
    """Any of several folders is sized as each is; anything asked beside them is not sized."""
    inner, small, both = [
        await access._copies_of(actors.guest, asked)
        for asked in (_in(folders["inner"]), _in(folders["small"]), _any(folders, "inner", "small"))
    ]
    assert (inner > 0, small > 0) == (True, True)
    assert both == inner + small
    assert await access._copies_of(actors.guest, _any(folders, "small", "small")) == small
    beside = AnyOf((Where("folder", (0,)), Where("favorite")))
    direct = replace(_in(folders["small"]), folder_depth=FolderDepth.DIRECT)
    for asked in (replace(_in(folders["small"]), where=beside), direct, AssetFilter()):
        assert await access._copies_of(actors.guest, asked) == 0


async def test_any_of_several_folders_is_every_file_in_one_of_them(
    access: Repository, actors: Actors, folders: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The union of what each folder shows alone, each file once, on every side; a condition
    beside the folders in the same OR keeps its own files."""
    names = ("inner", "small", "inner")
    for viewer in _ways(actors):
        alone = set()
        for name in names:
            page = await access.visible_assets(viewer, asset_filter=_in(folders[name]), limit=100)
            alone |= {view.asset.id for view in page.items}
        asked = _any(folders, *names)
        page = await access.visible_assets(viewer, asset_filter=asked, limit=100)
        listed = [view.asset.id for view in page.items]
        assert (sorted(listed), page.total) == (sorted(alone), len(alone))
        shown = await _shown(access, viewer, asked)
        assert await _shown_by_every_side(access, viewer, asked, monkeypatch) == [shown] * 3
        # A kind beside the folders: every file here is a video.
        wide = replace(asked, where=AnyOf((asked.where, Where("media_type", ("video",)))))
        every = await access.visible_assets(viewer, limit=1)
        assert (
            await access.visible_assets(viewer, asset_filter=wide, limit=1)
        ).total == every.total


async def _steps(path: Path, viewer: Viewer, asked: AssetFilter, sort: str) -> int:
    stepped = Counted(path)
    try:
        reads = FileReads(cast(Any, stepped), cast(Any, None))
        await reads.visible_assets(viewer, asset_filter=asked, limit=5, sort=sort, seed=5)
        return stepped.steps
    finally:
        stepped.connection.close()


async def test_many_folders_cost_as_one_folder_of_as_many_files(
    actors: Actors, folders: dict[str, str], temp_db: Database, tmp_path: Path
) -> None:
    """Eighty folders, one of them holding files: a list each was refused as nested too deep, and
    every file was tested against each."""
    async with temp_db.write() as c:
        for n in range(79):
            await c.execute(
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, ?, NULL, ?, ?)",
                (f"empty-{n}", folders["root"], f"empty{n}", f"empty{n}"),
            )
    empty = {f"empty-{n}": f"empty-{n}" for n in range(79)}
    many = _any(folders | empty, "small", *empty)
    path = tmp_path / "test.sqlite3"
    for viewer in (actors.admin, actors.guest):
        for sort in ("newest", "random"):
            one = await _steps(path, viewer, _in(folders["small"]), sort)
            assert await _steps(path, viewer, many, sort) < 4 * one, (viewer.role, sort)


def _cover_steps(path: Path, viewer: Viewer, folder_id: str) -> int:
    stepped = Counted(path)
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
