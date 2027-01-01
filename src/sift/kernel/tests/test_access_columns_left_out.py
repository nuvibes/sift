# SPDX-License-Identifier: AGPL-3.0-or-later
"""The panel under most of a library: a column read as the stored one less the files the question
leaves out, or on the stored count of the files lacking a dimension, is the column the files kept
give, for every viewer, and it costs the files left out, not the library."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access import (
    Effect,
    ObjectType,
    Repository,
    Role,
    Viewer,
    visibility_refill,
)
from sift.kernel.access.constraints import (
    PRESENCE_LINKS,
    AllOf,
    AssetFilter,
    Node,
    Not,
    Where,
)
from sift.kernel.access.repository import read_file_facets, their_facets
from sift.kernel.access.repository.assets import ADMIN_FACETS, FACETS
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.viewer import Concealment
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_access_column_scope import _carry, _file
from sift.kernel.tests.test_visibility_owed_counts import _GRANT, Library, _owing, _paged, _pressed
from sift.kernel.tests.test_visibility_owed_counts import library as owed_library
from sift.testing.fixtures import Actors, hide
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

__all__ = ["owed_library"]

#: True of every file, and no stored count answers it: the same question asked of the files.
_ALWAYS = Where("added_from", (0,))
_MOST = (("image",), ("gif", "image"), ("gif", "image", "video"))
_KINDS: list[Node] = [Where("media_type", kinds) for kinds in _MOST]
_NONE_OF: list[Node] = [Not(Where("has_" + dimension)) for dimension in PRESENCE_LINKS]


async def _library(db: Database, access: Repository, actors: Actors) -> dict[str, str]:
    """Mostly images: some of each kind carry one of everything under one of two names, the guest
    is shown some of both and marked some, and the rest carry nothing."""
    root = new_id()
    await db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'r', '/r', 0)",
        (root,),
    )
    await db.execute("INSERT INTO sites (id, name, created_at) VALUES ('over', 'over', 0)")
    await db.execute(
        "INSERT INTO stash_boxes (id, name, endpoint, slug, created_at)"
        " VALUES ('box', 'box', 'https://box.invalid/graphql', 'box', 0)"
    )
    images = [await _file(db, root, "image") for _ in range(20)]
    videos = [await _file(db, root) for _ in range(6)]
    await _file(db, root, "gif")
    await _carry(db, images[:4] + videos[:2], "wren", actors.admin.id)
    await _carry(db, images[4:8] + videos[2:4], "lark", actors.admin.id)
    for n, asset_id in enumerate(images[2:14] + videos[1:5]):
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
        for user in (actors.admin.id, actors.guest.id) if n % 3 == 0 else ():
            await db.execute(
                "INSERT INTO asset_user_state (asset_id, user_id, favorite, o_count, rating,"
                " last_viewed_at, updated_at) VALUES (?, ?, 1, 2, 4, 5, 0)",
                (asset_id, user),
            )
    # Each kind measured its own way: a still has no length.
    for asset_id in images:
        await db.execute(
            "UPDATE assets SET media_type = 'image', duration_ms = NULL, width = 100, height = 300"
            " WHERE id = ?",
            (asset_id,),
        )
    ids = {"image": images[4], "video": videos[2]}
    for kind, table in (("tag", "tags"), ("person", "people"), ("site", "sites")):
        # The table is one of the three named above.
        # nosemgrep: sift-no-string-built-sql
        rows = await db.fetch_all(f"SELECT id FROM {table} WHERE name = 'lark'")  # noqa: S608
        ids[kind] = str(rows[0]["id"])
    for kind in ("collection", "photo_set", "song"):
        # nosemgrep: sift-no-string-built-sql
        rows = await db.fetch_all(f"SELECT id FROM {kind}s WHERE name = 'lark'")  # noqa: S608
        ids[kind] = str(rows[0]["id"])
    return ids


def _ways(actors: Actors) -> list[Viewer]:
    return [
        one
        for base in (actors.admin, actors.guest)
        for one in (
            base,
            replace(base, show_hidden=True),
            replace(base, concealment=Concealment.PLACEHOLDER),
        )
    ]


async def _agree(
    access: Repository,
    viewer: Viewer,
    facets: Sequence[str],
    asked: Node,
    monkeypatch: pytest.MonkeyPatch,
    *,
    hidden_only: bool = False,
) -> dict[str, Any]:
    """The panel's answer, equal to the one counted from the files kept, each way a file was
    enriched listed over the library or the viewer's files."""
    told = await access.facet_columns(
        viewer, facets, asset_filter=AssetFilter(where=asked), hidden_only=hidden_only, limit=200
    )
    with monkeypatch.context() as patched:
        patched.delitem(their_facets.WALKED_FACETS, "enriched")
        counted = await access.facet_columns(
            viewer,
            facets,
            asset_filter=AssetFilter(where=AllOf((asked, _ALWAYS))),
            hidden_only=hidden_only,
            limit=200,
        )
    for facet in facets:
        assert told[facet] == counted[facet], (viewer.role, viewer.concealment, asked, facet)
    return told


def _heard(monkeypatch: pytest.MonkeyPatch, method: str) -> list[bool]:
    """Whether each call of a reader's method decided for the stored counts."""
    used: list[bool] = []
    decides = getattr(read_file_facets.FileFacets, method)

    async def heard(*args: Any, **kwargs: Any) -> Any:
        found = await decides(*args, **kwargs)
        used.append(found is not None)
        return found

    monkeypatch.setattr(read_file_facets.FileFacets, method, heard)
    return used


@pytest.mark.parametrize("asked", [_KINDS, _NONE_OF], ids=["most kinds", "none of a dimension"])
async def test_every_column_is_the_one_its_files_give(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    asked: list[Node],
) -> None:
    """For an admin and a guest shown some of the files, Hidden shut, open and as locked tiles;
    with nothing hidden, then files, then a thing of every kind."""
    ids = await _library(temp_db, access, actors)
    used = _heard(monkeypatch, "_others" if asked is _KINDS else "_lacking_count")
    hiding = ((), ("image", "video"), tuple(one for one in ids if one not in ("image", "video")))
    for things in hiding:
        for thing in things:
            kind = "asset" if thing in ("image", "video") else thing
            for viewer in (actors.admin, actors.guest):
                await hide(temp_db, kind, ids[thing], viewer.id)
        for viewer in _ways(actors):
            every = [one for one in FACETS if viewer.is_admin or one not in ADMIN_FACETS]
            for question in asked:
                for hidden_only in (False, True):
                    await _agree(
                        access, viewer, every, question, monkeypatch, hidden_only=hidden_only
                    )
        assert any(used), things
        used.clear()


async def test_a_column_asked_alone_is_the_panels(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    await _library(temp_db, access, actors)
    for viewer in _ways(actors):
        for asked in (_KINDS[0], _NONE_OF[0], _ALWAYS):
            question = AssetFilter(where=asked)
            facets = ["enriched", "created", "photo_sets", "orientation"]
            together = await access.facet_columns(viewer, facets, asset_filter=question)
            for facet in facets:
                alone = await access.facet_counts(viewer, facet, asset_filter=question)
                assert alone == together[facet], (viewer.role, asked, facet)


async def test_counts_coming_back_are_not_read_for_files_left_out(
    access: Repository, actors: Actors, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While a viewer's counts refill some read low and others do not: the files answer instead."""
    await _library(temp_db, access, actors)
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    for viewer in (actors.admin, actors.guest):
        refill = "INSERT INTO visibility_refill (after, user_id) VALUES ('', ?)"
        await temp_db.execute(refill, (viewer.id,))
        await temp_db.execute(
            "UPDATE viewer_entity_counts SET permitted = 0, concealed = 0"
            " WHERE user_id = ? AND kind <> 'media'",
            (viewer.id,),
        )
        await _agree(access, viewer, ["orientation", "released"], _KINDS[1], monkeypatch)
        told = await _agree(access, viewer, ["created", "fav"], _NONE_OF[0], monkeypatch)
        assert told["created"], viewer.role


async def test_a_panel_is_exact_while_a_guest_is_owed_a_loss(
    owed_library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A library folder taken from a guest: before any page of it is folded, and after some, no
    column counts a file they no longer see."""
    lib, database, root = owed_library
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    access = Repository(database, ContentStore(database, settings))
    # The one guest it is not shared with already.
    guest = Viewer(id=lib.guests[-1], role=Role.GUEST)
    facets = ("orientation", "photo_sets", "songs", "enriched", "created", "fav", "usernames")
    # Fewer than half are of any one kind here: two together leave the third out.
    asked = (Where("media_type", ("image", "video")), *_NONE_OF[:2])
    grant = new_id()
    await _pressed(database, _GRANT, (grant, "root", root, guest.id, "share"))
    await _paged(database, each=1_000)
    before = [await _agree(access, guest, facets, one, monkeypatch) for one in asked]
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    assert await _owing(database) == {guest.id}
    used = _heard(monkeypatch, "_others")
    assert before != [await _agree(access, guest, facets, one, monkeypatch) for one in asked]
    assert any(used)
    # A page gives back the files another share still shows: right at each, and never too many.
    for _ in range(3):
        assert await visibility_refill.next_page(database)
        for one in asked:
            await _agree(access, guest, facets, one, monkeypatch)


def _panel_steps(path: Path, viewer: Viewer, facets: Sequence[str], asked: Node) -> int:
    stepped = Counted(path)
    try:
        asyncio.run(
            FileReads(cast(Any, stepped), cast(Any, None)).facet_columns(
                viewer, facets, asset_filter=AssetFilter(where=asked), limit=50
            )
        )
        return stepped.steps
    finally:
        stepped.connection.close()


#: What the panel's pages ask that a stored total, or the few files left out, can answer.
_FLAT: dict[str, tuple[Node, tuple[str, ...]]] = {
    "most kinds": (_KINDS[0], ("photo_sets", "songs", "acodec", "orientation", "enriched")),
    "none of a dimension": (
        _NONE_OF[0],
        (
            *("fav", "o_count", "viewed", "loops", "artists", "gender", "age", "pmv", "network"),
            *("photo_sets", "songs", "acodec", "orientation", "enriched", "created"),
        ),
    ),
}


@pytest.mark.parametrize("wall", sorted(_FLAT))
@pytest.mark.parametrize("hidden", [Concealment.FULLY_GONE, Concealment.PLACEHOLDER])
async def test_a_panel_costs_the_files_left_out(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    wall: str,
    hidden: Concealment,
) -> None:
    """Three hundred more images with nothing on them cost it nothing."""
    await _library(temp_db, access, actors)
    root = str((await temp_db.fetch_all("SELECT id FROM library_roots WHERE name = 'r'"))[0]["id"])
    asked, facets = _FLAT[wall]
    for _ in range(100):
        await _file(temp_db, root, "image")
    await temp_db.execute("ANALYZE")
    question = (temp_db.path, replace(actors.admin, concealment=hidden), facets, asked)
    small = await asyncio.to_thread(_panel_steps, *question)
    for _ in range(300):
        await _file(temp_db, root, "image")
    large = await asyncio.to_thread(_panel_steps, *question)
    assert large <= small + 300, f"{small} steps, {large} with 300 more files"


async def test_the_ways_a_file_was_enriched_are_read_from_the_files_kept(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    """Under a filter no count answers, files outside it that a folder named cost nothing."""
    await _library(temp_db, access, actors)
    root = str((await temp_db.fetch_all("SELECT id FROM library_roots WHERE name = 'r'"))[0]["id"])
    person = str((await temp_db.fetch_all("SELECT id FROM people WHERE name = 'wren'"))[0]["id"])
    for viewer in (actors.admin, actors.guest):
        asked = AllOf((Where("orientation", ("landscape",)), _ALWAYS))
        question = (temp_db.path, viewer, ("enriched",), asked)
        others = [await _file(temp_db, root) for _ in range(200)]
        small = await asyncio.to_thread(_panel_steps, *question)
        for asset_id in others:
            await temp_db.execute(
                "INSERT INTO asset_people (asset_id, person_id, source, decided_at)"
                " VALUES (?, ?, 'folder', 0)",
                (asset_id, person),
            )
        large = await asyncio.to_thread(_panel_steps, *question)
        assert large <= small + 100, (viewer.role, small, large)


async def test_a_column_few_links_give_a_value_costs_the_links(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    """Under most kinds, where fewer files carry a value than are left out, those are read."""
    await _library(temp_db, access, actors)
    root = str((await temp_db.fetch_all("SELECT id FROM library_roots WHERE name = 'r'"))[0]["id"])
    for _ in range(100):
        await _file(temp_db, root, "image")
    await temp_db.execute("ANALYZE")
    question = (temp_db.path, actors.admin, ("nationality", "usernames"), _KINDS[0])
    small = await asyncio.to_thread(_panel_steps, *question)
    for _ in range(60):
        await _file(temp_db, root)
    large = await asyncio.to_thread(_panel_steps, *question)
    assert large <= small + 60, (small, large)
