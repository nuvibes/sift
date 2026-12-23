# SPDX-License-Identifier: AGPL-3.0-or-later
"""The columns few files have a value in (Duration, Failed, Sharing status, Network) list those
files first, and a guest whose files carry nothing of a dimension is not walked for its column:
the same answers the walk of every file gives, for every viewer, whatever the library's size."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.access.constraints import NO_FILTER, AssetFilter, Where
from sift.kernel.access.repository import read_file_facets
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_access_absent_columns_locked import _library
from sift.testing.fixtures import Actors, hide, plain_files
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

_LISTED = ["duration", "left_out", "sharing", "network"]
_VIDEOS = AssetFilter(where=Where("media_type", ("video",)))
_IMAGES = AssetFilter(where=Where("media_type", ("image",)))


async def _carried(db: Database, access: Repository, actors: Actors, plain: int) -> dict[str, str]:
    """A library where a few files have a length, a product that gave up on them, a decision of
    their own, and a Site within a network or the network itself."""
    ids = await _library(db, plain=plain)
    network, own = new_id(), new_id()
    async with db.write() as c:
        await c.execute("UPDATE assets SET duration_ms = NULL")
        for file, length in (("file0", 30_000), ("file1", 90_000), ("file2", 90_000)):
            await c.execute("UPDATE assets SET duration_ms = ? WHERE id = ?", (length, ids[file]))
        for file, product, transient in (
            ("file1", "faces", 0),
            ("file2", "faces", 0),
            ("file2", "previews", 0),
            ("file3", "faces", 1),
            ("file4", "probe", 0),
        ):
            await c.execute(
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, ?, 'x', 'x', ?, 0)",
                (ids[file], product, transient),
            )
        await c.execute(
            "INSERT INTO sites (id, name, created_at) VALUES (?, 'Harborlight', 0)", (network,)
        )
        await c.execute("UPDATE sites SET parent_id = ? WHERE id = ?", (network, ids["site_a"]))
        await c.execute(
            "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, 'tern', 0)",
            (own, network),
        )
        await c.execute(
            "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
            (ids["file0"], own),
        )
    await access.grant(ObjectType.ROOT, ids["root"], actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.ITEM, ids["file1"], actors.guest.id, Effect.RESTRICT)
    await access.grant(ObjectType.ITEM, ids["file2"], actors.guest.id, Effect.SHARE)
    return ids | {"network": network}


async def test_the_listed_columns_answer_as_the_walk_for_every_viewer(
    access: Repository, actors: Actors, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = await _carried(temp_db, access, actors, plain=20)
    await hide(temp_db, "asset", ids["file2"], actors.admin.id)
    viewers = (
        actors.admin,
        replace(actors.admin, concealment=Concealment.PLACEHOLDER),
        replace(actors.admin, show_hidden=True),
        actors.guest,
    )
    linked = {k: v for k, v in read_file_facets._ONLY_LINKED.items() if k not in _LISTED}
    for hide_network in (False, True):
        if hide_network:
            await hide(temp_db, "site", ids["network"], actors.admin.id)
        for viewer in viewers:
            facets = [one for one in _LISTED if viewer.is_admin or one != "sharing"]
            for asked in (NO_FILTER, _VIDEOS, _IMAGES):
                for hidden in (False, True):
                    told: Any = {"asset_filter": asked, "hidden_only": hidden, "limit": 50}
                    listed = await access.facet_columns(viewer, facets, **told)
                    with monkeypatch.context() as walked:
                        walked.setattr(read_file_facets, "_ONLY_LINKED", linked)
                        assert listed == await access.facet_columns(viewer, facets, **told), (
                            viewer,
                            asked,
                            hidden,
                        )
    opened = await access.facet_columns(viewers[2], _LISTED, limit=50)
    said = {facet: {one.value: one.count for one in rows} for facet, rows in opened.items()}
    assert said["duration"] == {"0s..<1m": 1, "1m..<3m": 2}
    assert said["left_out"] == {"faces": 2, "previews": 1}
    assert said["sharing"] == {"shared": 1, "restricted": 1}
    assert list(said["network"]) == [ids["network"]]


def _panel_steps(path: Path, viewer: Viewer, facets: Sequence[str], asked: AssetFilter) -> int:
    stepped = Counted(path)
    try:
        asyncio.run(
            FileReads(cast(Any, stepped), cast(Any, None)).facet_columns(
                viewer, facets, asset_filter=asked, limit=50
            )
        )
        return stepped.steps
    finally:
        stepped.connection.close()


@pytest.mark.parametrize("facet", _LISTED)
async def test_a_listed_column_costs_the_files_with_a_value(
    access: Repository, actors: Actors, temp_db: Database, tmp_path: Path, facet: str
) -> None:
    ids = await _carried(temp_db, access, actors, plain=100)
    question = (tmp_path / "test.sqlite3", actors.admin, [facet], NO_FILTER)
    small = await asyncio.to_thread(_panel_steps, *question)
    await plain_files(temp_db, ids["f1"], 400)
    await temp_db.execute("UPDATE assets SET duration_ms = NULL WHERE identity LIKE 'plain-%'")
    large = await asyncio.to_thread(_panel_steps, *question)
    assert large == small, f"{small} steps with 112 files, {large} with 512"


async def test_a_guest_is_not_walked_for_what_none_of_their_files_carry(
    access: Repository, actors: Actors, temp_db: Database, tmp_path: Path
) -> None:
    """Their images are counted for the No rows, never walked; a tag on one brings the walk."""
    ids = await _library(temp_db, plain=0)
    await access.grant(ObjectType.FOLDER, ids["f1"], actors.guest.id, Effect.SHARE)
    async with temp_db.write() as c:
        for table in ("asset_tags", "collection_items"):
            # The table is one of the two named above.
            # nosemgrep: sift-no-string-built-sql
            await c.execute(f"DELETE FROM {table}")  # noqa: S608
    await plain_files(temp_db, ids["f1"], 40)
    question = (tmp_path / "test.sqlite3", actors.guest, ["tags", "collections"], _IMAGES)
    small = await asyncio.to_thread(_panel_steps, *question)
    await plain_files(temp_db, ids["f1"], 400)
    assert await asyncio.to_thread(_panel_steps, *question) == small

    columns = await access.facet_columns(actors.guest, ["tags"], asset_filter=_IMAGES)
    wall = await access.visible_assets(actors.guest, limit=1, asset_filter=_IMAGES)
    assert [(one.value, one.count) for one in columns["tags"]] == [("none", wall.total)]
    image = wall.items[0].asset.id
    await temp_db.execute(
        "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (image, ids["tag_a"])
    )
    tagged = await access.facet_columns(actors.guest, ["tags"], asset_filter=_IMAGES)
    assert [one.count for one in tagged["tags"]] == [1, wall.total - 1, 1]


async def test_a_guest_whose_only_collection_is_their_own_still_sees_it(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    ids = await _library(temp_db, plain=0)
    await access.grant(ObjectType.ROOT, ids["root"], actors.guest.id, Effect.SHARE)
    own = new_id()
    async with temp_db.write() as c:
        await c.execute("DELETE FROM collection_items")
        await c.execute(
            "INSERT INTO collections (id, name, created_at, owner_id) VALUES (?, 'Mine', 0, ?)",
            (own, actors.guest.id),
        )
        await c.execute(
            "INSERT INTO collection_items (collection_id, asset_id, added_at) VALUES (?, ?, 0)",
            (own, ids["file1"]),
        )
    column = await access.facet_columns(actors.guest, ["collections"], asset_filter=_IMAGES)
    assert ("Mine", 1) in [(one.value, one.count) for one in column["collections"]]
