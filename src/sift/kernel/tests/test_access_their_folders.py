# SPDX-License-Identifier: AGPL-3.0-or-later
"""The folders of anybody but an admin are read from their grants: the same folders the rules give
when asked of every folder there is, and no work that says how many others there are or what they
are named."""

from __future__ import annotations

import random
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any, cast

import pytest

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Effect,
    Folder,
    ObjectType,
    Repository,
    Viewer,
    Where,
)
from sift.kernel.access.repository import core
from sift.kernel.access.repository.folders import _VISIBLE_FOLDERS
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, hide
from sift.testing.steps import Counted

_FOLDER = "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)"
_FILTERS: dict[str, AssetFilter] = {
    "nothing": AssetFilter(),
    "a kind": AssetFilter(where=AllOf((Where("media_type", ("video",)),))),
    "a file's own row": AssetFilter(where=AllOf((Where("container", ("mp4",)),))),
}


async def _root(db: Database, name: str) -> str:
    """A library and the row for its own top, as adding one writes them."""
    root = new_id()
    await db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)",
        (root, name, f"/{name}"),
    )
    await db.execute(_FOLDER, (f"{name}/", root, None, "", name))
    return root


async def _folder(db: Database, root: str, top: str, path: str) -> str:
    """The folder at `path`, its id its library's name and its path."""
    above, _, name = path.rpartition("/")
    await db.execute(_FOLDER, (f"{top}/{path}", root, f"{top}/{above}", path, name))
    return f"{top}/{path}"


async def _file(db: Database, root: str, *folders: str) -> str:
    asset_id = new_id()
    await db.execute(
        "INSERT INTO assets (id, identity, media_type, container, size_bytes, added_at)"
        " VALUES (?, ?, 'video', 'mp4', 1, 0)",
        (asset_id, f"digest-{asset_id}"),
    )
    for folder in folders:
        await db.execute(
            "INSERT INTO asset_locations"
            " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
            " VALUES (?, ?, ?, ?, ?, 'f.mp4', 0, 0)",
            (new_id(), asset_id, root, folder, f"{folder}/{asset_id}"),
        )
    return asset_id


async def _shared_folder(db: Database, access: Repository, guest: Viewer) -> None:
    await access.grant(ObjectType.FOLDER, "one/a", guest.id, Effect.SHARE)


async def _shared_library(db: Database, access: Repository, guest: Viewer) -> None:
    root = await db.fetch_one("SELECT id FROM library_roots WHERE name = 'one'")
    assert root is not None
    await access.grant(ObjectType.ROOT, str(root["id"]), guest.id, Effect.SHARE)
    await access.grant(ObjectType.FOLDER, "one/b", guest.id, Effect.RESTRICT)


async def _shared_everything(db: Database, access: Repository, guest: Viewer) -> None:
    await access.grant(ObjectType.GLOBAL, None, guest.id, Effect.SHARE)
    two = await db.fetch_one("SELECT id FROM library_roots WHERE name = 'two'")
    assert two is not None
    await access.grant(ObjectType.ROOT, str(two["id"]), guest.id, Effect.RESTRICT)
    await access.grant(ObjectType.FOLDER, "one/b", guest.id, Effect.RESTRICT)


_SHARES: dict[str, Callable[[Database, Repository, Viewer], Awaitable[None]]] = {
    "a folder": _shared_folder,
    "a library": _shared_library,
    "everything": _shared_everything,
}


async def _library(db: Database) -> dict[str, str]:
    """`a`, and below it `a/x`, `a/y` and `a/y/x`, in the library that is shared, beside `b` that
    is not, and a second library; `x` is then a name of two folders of theirs."""
    roots = {name: await _root(db, name) for name in ("one", "two")}
    for path in ("a", "a/x", "a/y", "a/y/x", "b", "b/z"):
        await _folder(db, roots["one"], "one", path)
        await _file(db, roots["one"], f"one/{path}")
    await _folder(db, roots["two"], "two", "c")
    await _file(db, roots["two"], "two/c")
    for marker in ("visibility_by_media", "visibility_by_column", "visibility_by_link_place"):
        # A marker's own table, one of the three named here.
        # nosemgrep: sift-no-string-built-sql
        await db.execute(f"UPDATE {marker} SET done = 1")  # noqa: S608
    return roots


async def _more_kept(db: Database, roots: dict[str, str]) -> None:
    """Folders and files the guest is not shown: some of their own folders' names among them, in
    their own spelling and another, and a file of theirs with a copy in none."""
    for path in ("b/x", "b/Y", "b/a", *(f"b/n{n}" for n in range(12)), "b/x/deep"):
        await _folder(db, roots["one"], "one", path)
        await _file(db, roots["one"], f"one/{path}")
    for path in ("x", "x/y", "a"):
        await _folder(db, roots["two"], "two", path)
        await _file(db, roots["two"], f"two/{path}")


async def _reads(db: Database, viewer: Viewer) -> dict[str, tuple[int, object]]:
    """The steps and answer of each read of the folders a viewer may see."""
    counted = Counted(db.path)
    access = Repository(cast(Any, counted), cast(Any, None))
    root = await db.fetch_one("SELECT id FROM library_roots WHERE name = 'one'")
    assert root is not None
    asked: dict[str, Callable[[], Awaitable[object]]] = {
        "every folder": lambda: access.visible_folders(viewer),
        "a library's": lambda: access.visible_folders(viewer, root_id=str(root["id"])),
        "the first level": lambda: access.visible_folders(viewer, top_level=True),
        "a level": lambda: access.visible_folders(viewer, parent_id="one/a"),
        "a kept level": lambda: access.visible_folders(viewer, parent_id="one/b"),
        "one": lambda: access.get_folder(viewer, "one/a/y"),
        "several": lambda: access.visible_folders_of(viewer, ["one/a", "one/a/x", "one/b"]),
        "on a path": lambda: access.visible_folders_on(viewer, [(str(root["id"]), "a/y/x")]),
        "a name searched": lambda: access.folder_names_counted(
            viewer, {"x": ["one/a/x", "one/a/y/x"], "y": ["one/a/y"]}
        ),
    }
    for name, asset_filter in _FILTERS.items():
        asked[f"the column under {name}"] = lambda under=asset_filter: access.facet_counts(  # type: ignore[misc]
            viewer, "in", asset_filter=under
        )
    found: dict[str, tuple[int, object]] = {}
    try:
        for name, read in asked.items():
            began = counted.steps
            said = await read()
            found[name] = (counted.steps - began, said)
    finally:
        counted.connection.close()
    return found


@pytest.mark.parametrize("share", sorted(_SHARES))
async def test_a_guests_folders_cost_and_say_the_same_whatever_is_kept_from_them(
    access: Repository, actors: Actors, temp_db: Database, share: str
) -> None:
    roots = await _library(temp_db)
    await _SHARES[share](temp_db, access, actors.guest)
    before = await _reads(temp_db, actors.guest)
    admin = await _reads(temp_db, actors.admin)
    theirs = {"one/a", "one/a/x", "one/a/y", "one/a/y/x"}
    shown = {folder.id for folder in cast(Any, before["every folder"][1])}
    assert shown == (theirs if share == "a folder" else theirs | {"one/"})

    await _more_kept(temp_db, roots)
    after = await _reads(temp_db, actors.guest)
    assert {
        name: (before[name], after[name]) for name in before if before[name] != after[name]
    } == {}
    assert (await _reads(temp_db, actors.admin))["every folder"] != admin["every folder"]


@pytest.mark.parametrize("spelled", ["x", "X"])
async def test_a_name_borne_by_a_kept_folder_counts_only_the_folders_they_are_shown(
    access: Repository, actors: Actors, temp_db: Database, spelled: str
) -> None:
    """A file shared by itself sits in a kept folder of the name: the count kept by that name takes
    it in, and what choosing the name finds does not."""
    roots = await _library(temp_db)
    await _shared_folder(temp_db, access, actors.guest)
    kept = await _folder(temp_db, roots["two"], "two", spelled)
    apart = await _file(temp_db, roots["two"], kept)
    await access.grant(ObjectType.ITEM, apart, actors.guest.id, Effect.SHARE)
    for asset_filter in _FILTERS.values():
        column = await access.facet_counts(actors.guest, "in", asset_filter=asset_filter)
        counts = {one.value: one.count for one in column}
        scoped = AssetFilter(
            where=AllOf((asset_filter.where, Where("folder", (0,)))),
            folder_scope=(("one/a/x", "one/a/y/x"),),
        )
        wall = await access.visible_assets(actors.guest, limit=1, asset_filter=scoped)
        assert counts["x"] == wall.total == 2
        assert counts["a"] == 4


async def test_a_name_a_guest_is_shown_in_two_spellings_counts_the_folders_of_both(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    roots = await _library(temp_db)
    await _shared_folder(temp_db, access, actors.guest)
    await _file(temp_db, roots["one"], await _folder(temp_db, roots["one"], "one", "a/X"))
    for asset_filter in _FILTERS.values():
        column = await access.facet_counts(actors.guest, "in", asset_filter=asset_filter)
        assert [one.count for one in column if one.value.casefold() == "x"] == [3]


async def test_a_library_with_no_row_for_its_own_top_is_read_from_its_first_folders(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    root = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'r', '/r', 0)",
        (root,),
    )
    await temp_db.execute(_FOLDER, ("first", root, None, "first", "first"))
    await temp_db.execute(_FOLDER, ("below", root, "first", "first/below", "below"))
    await access.grant(ObjectType.ROOT, root, actors.guest.id, Effect.SHARE)
    shown = await access.visible_folders(actors.guest)
    assert [folder.id for folder in shown] == ["first", "below"]


_KEPT_BELOW: dict[str, tuple[list[tuple[ObjectType, str, Effect]], str | None, set[str]]] = {
    "a restrict in the middle of the tree": (
        [(ObjectType.ROOT, "one", Effect.SHARE), (ObjectType.FOLDER, "one/a/y", Effect.RESTRICT)],
        None,
        {"one/", "one/a", "one/a/x", "one/b", "one/b/z"},
    ),
    "a restrict on a library's own folder": (
        [(ObjectType.ROOT, "one", Effect.SHARE), (ObjectType.FOLDER, "one/", Effect.RESTRICT)],
        None,
        set(),
    ),
    "a restrict on the library": (
        [(ObjectType.FOLDER, "one/a", Effect.SHARE), (ObjectType.ROOT, "one", Effect.RESTRICT)],
        None,
        set(),
    ),
    "everything restricted": (
        [(ObjectType.FOLDER, "one/a", Effect.SHARE), (ObjectType.GLOBAL, "", Effect.RESTRICT)],
        None,
        set(),
    ),
    "a share under a restrict": (
        [
            (ObjectType.ROOT, "one", Effect.SHARE),
            (ObjectType.FOLDER, "one/a", Effect.RESTRICT),
            (ObjectType.FOLDER, "one/a/y", Effect.SHARE),
        ],
        None,
        {"one/", "one/b", "one/b/z"},
    ),
    "a share and a restrict on one folder": (
        [
            (ObjectType.GLOBAL, "", Effect.SHARE),
            (ObjectType.ROOT, "two", Effect.RESTRICT),
            (ObjectType.FOLDER, "one/a", Effect.SHARE),
            (ObjectType.FOLDER, "one/a", Effect.RESTRICT),
        ],
        None,
        {"one/", "one/b", "one/b/z"},
    ),
    "a folder of theirs in their Hidden": (
        [(ObjectType.ROOT, "one", Effect.SHARE)],
        "one/a/y",
        {"one/", "one/a", "one/a/x", "one/b", "one/b/z"},
    ),
}


@pytest.mark.parametrize("kept", sorted(_KEPT_BELOW))
async def test_what_is_kept_below_a_share_stays_kept(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    kept: str,
) -> None:
    """Every folder, each library's, the first level and every level: the folders named here, and
    the same rows, Hidden shown or not, as the rules asked of every folder there is."""
    roots = await _library(temp_db)
    grants, hidden, shown = _KEPT_BELOW[kept]
    for kind, thing, effect in grants:
        on = roots[thing] if kind is ObjectType.ROOT else thing or None
        await access.grant(kind, on, actors.guest.id, effect)
    if hidden is not None:
        await hide(temp_db, "folder", hidden, actors.guest.id)
    folders = [str(row["id"]) for row in await temp_db.fetch_all("SELECT id FROM folders")]

    async def every_read() -> list[list[Folder]]:
        said = []
        for viewer in (actors.guest, replace(actors.guest, show_hidden=True)):
            said += [
                await access.visible_folders(viewer),
                await access.visible_folders(viewer, top_level=True),
            ]
            said += [await access.visible_folders(viewer, root_id=one) for one in roots.values()]
            said += [await access.visible_folders(viewer, parent_id=one) for one in folders]
        return said

    read = await every_read()
    assert {folder.id for folder in read[0]} == shown
    with monkeypatch.context() as patched:
        patched.setattr(core, "visible_folders_query", lambda **_: _VISIBLE_FOLDERS)
        assert read == await every_read()


async def test_a_folder_whose_place_is_not_known_is_not_shown(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    """A folder under a parent of another library has no place of its own."""
    roots = await _library(temp_db)
    await _shared_library(temp_db, access, actors.guest)
    await temp_db.execute(_FOLDER, ("stray", roots["two"], "one/a", "stray", "stray"))
    shown = {folder.id for folder in await access.visible_folders(actors.guest)}
    assert shown == {"one/", "one/a", "one/a/x", "one/a/y", "one/a/y/x"}


@pytest.mark.parametrize("seed", range(6))
async def test_the_folders_read_from_the_grants_are_the_rules_own(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    seed: int,
) -> None:
    """Over trees, shares, restricts and hidden folders drawn at random, every question answers
    what the rules asked of every folder there is answer."""
    draw = random.Random(seed)
    paths: dict[str, list[str]] = {}
    roots = {name: await _root(temp_db, name) for name in ("one", "two", "three")}
    for name, root in roots.items():
        paths[name] = [""]
        for n in range(9):
            above = draw.choice(paths[name])
            path = f"{above}/{n}" if above else str(n)
            await _folder(temp_db, root, name, path)
            paths[name].append(path)
    folders = [f"{name}/{path}" for name, held in paths.items() for path in held]
    for effect, how_many in ((Effect.SHARE, 4), (Effect.RESTRICT, 4)):
        for folder in draw.sample(folders, how_many):
            await access.grant(ObjectType.FOLDER, folder, actors.guest.id, effect)
    for name, effect in (("one", Effect.SHARE), ("two", Effect.RESTRICT)):
        if draw.random() < 0.6:
            await access.grant(ObjectType.ROOT, roots[name], actors.guest.id, effect)
    if draw.random() < 0.5:
        await access.grant(ObjectType.GLOBAL, None, actors.guest.id, Effect.SHARE)
    await hide(temp_db, "folder", draw.choice(folders), actors.guest.id)

    async def every_read() -> list[object]:
        said: list[object] = [
            await access.visible_folders(actors.guest),
            await access.visible_folders(actors.guest, top_level=True),
            await access.visible_folders_of(actors.guest, folders),
            await access.visible_folders_on(
                actors.guest, [(roots[name], held[-1]) for name, held in paths.items()]
            ),
        ]
        said += [
            await access.visible_folders(actors.guest, root_id=root) for root in roots.values()
        ]
        said += [await access.visible_folders(actors.guest, parent_id=one) for one in folders]
        return said

    read = await every_read()
    with monkeypatch.context() as patched:
        patched.setattr(core, "visible_folders_query", lambda **_: _VISIBLE_FOLDERS)
        assert read == await every_read()


async def test_a_guests_column_is_cut_after_the_names_kept_from_them_are_dropped(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    """Names they are not shown hold more files than theirs: the limit still fills with theirs."""
    roots = await _library(temp_db)
    await _shared_folder(temp_db, access, actors.guest)
    for n in range(6):
        kept = await _folder(temp_db, roots["one"], "one", f"b/u{n}")
        for _ in range(5):
            await _file(temp_db, roots["one"], kept)
    for asset_filter in _FILTERS.values():
        column = await access.facet_counts(actors.guest, "in", asset_filter=asset_filter, limit=3)
        assert {one.value: one.count for one in column} == {"a": 4, "x": 2, "y": 2}
