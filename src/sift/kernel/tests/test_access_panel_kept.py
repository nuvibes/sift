# SPDX-License-Identifier: AGPL-3.0-or-later
"""Panel columns read off kept counts: a Has row behind a shut vault's placeholders, Usernames, and
Created by. Each is the answer the files' own grouping gives, for every viewer, and flat: more files
cost it nothing more."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

import sift.slices.download.schema
import sift.slices.media_edit.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.access.constraints import NO_FILTER, AssetFilter, Not, Where
from sift.kernel.access.repository import facet_column, read_file_facets
from sift.kernel.access.repository.asset_facets import STORED_COLUMNS
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_access_absent_columns_locked import _library
from sift.testing.fixtures import Actors, counts_caught_up, hide, plain_files
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

_HAS = ["tags", "people", "collections", "sites"]
_VIDEOS = AssetFilter(where=Where("media_type", ("video",)))
_IMAGES = AssetFilter(where=Where("media_type", ("image",)))

_PRODUCED = "INSERT INTO produced_files (id, asset_id, operation, produced_at) VALUES (?, ?, ?, 0)"
_DOWNLOADED = (
    "INSERT INTO downloads (id, asset_id, created_at, url, url_hash, state)"
    " VALUES (?, ?, ?, 'https://site.invalid/a', 'h', 'done')"
)


def _locked(actors: Actors) -> Viewer:
    return replace(actors.admin, concealment=Concealment.PLACEHOLDER)


def _ways(actors: Actors) -> list[Viewer]:
    return [
        actors.admin,
        _locked(actors),
        replace(actors.admin, show_hidden=True),
        actors.guest,
    ]


async def test_a_has_row_behind_placeholders_is_the_walks_own(
    access: Repository, actors: Actors, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a name of each kind hidden in turn, over every file, one kind and the hidden alone."""
    ids = await _library(temp_db, plain=20)
    viewer = _locked(actors)
    column = read_file_facets.FileFacets._column
    kept = {"rows": 0}

    async def as_kept(*args: Any, **kwargs: Any) -> Any:
        one = await column(*args, **kwargs)
        kept["rows"] += one.has_kept
        return one

    async def as_walked(*args: Any, **kwargs: Any) -> Any:
        return replace(await column(*args, **kwargs), has_kept=False)

    async def read(by: Any, asked: AssetFilter, hidden_only: bool) -> Any:
        with monkeypatch.context() as patched:
            patched.setattr(read_file_facets.FileFacets, "_column", by)
            return await access.facet_columns(
                viewer, _HAS, asset_filter=asked, hidden_only=hidden_only, limit=50
            )

    async def carrying() -> dict[str, int]:
        columns = await read(as_kept, NO_FILTER, False)
        return {facet: columns[facet][0].count for facet in _HAS}

    before = await carrying()
    hiding = (
        ("tag", "tag_a"),
        ("person", "person_b"),
        ("collection", "coll_a"),
        ("site", "site_b"),
    )
    for kind, thing in hiding:
        await hide(temp_db, kind, ids[thing], actors.admin.id)
        for asked in (NO_FILTER, _VIDEOS, _IMAGES):
            for hidden_only in (False, True):
                assert await read(as_kept, asked, hidden_only) == await read(
                    as_walked, asked, hidden_only
                ), (kind, asked, hidden_only)
    after = await carrying()
    assert all(after[facet] < before[facet] for facet in _HAS), (before, after)
    assert kept["rows"] > 0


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


async def test_sites_a_guest_hid_and_is_not_shown_cost_what_one_does(
    access: Repository, actors: Actors, temp_db: Database, tmp_path: Path
) -> None:
    ids = await _library(temp_db, plain=20)
    await access.grant(ObjectType.ROOT, ids["root"], actors.guest.id, Effect.SHARE)
    unshown = [new_id() for _ in range(30)]
    async with temp_db.write() as connection:
        for at, site in enumerate(unshown):
            await connection.execute(
                "INSERT INTO sites (id, name) VALUES (?, ?)", (site, f"Quay {at}")
            )
    guest = replace(actors.guest, concealment=Concealment.PLACEHOLDER)
    question = (tmp_path / "test.sqlite3", guest, ["media", "sites", "usernames"], NO_FILTER)
    await hide(temp_db, "site", unshown[0], guest.id)
    one = await asyncio.to_thread(_panel_steps, *question)
    for site in unshown[1:]:
        await hide(temp_db, "site", site, guest.id)
    assert await asyncio.to_thread(_panel_steps, *question) == one


@pytest.mark.parametrize("asked", [NO_FILTER, _IMAGES], ids=["every file", "images"])
async def test_the_panel_behind_placeholders_is_flat(
    actors: Actors, temp_db: Database, tmp_path: Path, asked: AssetFilter
) -> None:
    ids = await _library(temp_db, plain=100)
    await hide(temp_db, "tag", ids["tag_a"], actors.admin.id)
    await hide(temp_db, "site", ids["site_b"], actors.admin.id)
    path = tmp_path / "test.sqlite3"
    question = (path, _locked(actors), ["media", "tags", "people", "in", "sites"], asked)
    small = await asyncio.to_thread(_panel_steps, *question)
    await plain_files(temp_db, ids["f1"], 400)
    large = await asyncio.to_thread(_panel_steps, *question)
    assert large == small, f"{small} steps with 112 files, {large} with 512"


async def test_a_column_read_from_its_links_lists_their_files_first(
    actors: Actors, temp_db: Database, tmp_path: Path
) -> None:
    """Under images, the few files in a collection are listed from it, not looked for in every
    image, whatever the planner is told about the tables: here while the counts kept per kind,
    which read no file, are not yet whole."""
    ids = await _library(temp_db, plain=100)
    await temp_db.execute("UPDATE visibility_by_link SET upto = '', done = 0")
    async with temp_db.write() as c:
        await c.execute("ANALYZE")
        await c.execute("DELETE FROM sqlite_stat1 WHERE tbl IN ('collection_items', 'collections')")
        await c.execute(
            "INSERT INTO sqlite_stat1 (tbl, idx, stat) VALUES"
            " ('collection_items', 'ix_collection_items_asset', '900000 1')"
        )
    path = tmp_path / "test.sqlite3"
    question = (path, actors.admin, ["collections"], _IMAGES)
    small = await asyncio.to_thread(_panel_steps, *question)
    await plain_files(temp_db, ids["f1"], 400)
    large = await asyncio.to_thread(_panel_steps, *question)
    assert large == small, f"{small} steps with 112 files, {large} with 512"


async def test_usernames_are_read_off_their_counts(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The walk's own answer for every viewer, one name on two Sites told apart only by case a
    single row that counts a file under both once; with a Site hidden, and under No tags."""
    ids = await _library(temp_db, plain=100)
    await access.grant(ObjectType.ROOT, ids["root"], actors.guest.id, Effect.SHARE)
    # The first of each pair on files with no tag, the second on a tagged one alone: whichever
    # spelling the row takes, the tagged file is taken off it under No tags.
    twins = (
        ("TIDEWATER100", ("file1", "file2", "file15", "file16")),
        ("Reef", ("file13", "file14")),
        ("REEF", ("file1",)),
        ("SHOAL", ("file13", "file14")),
        ("shoal", ("file1",)),
    )
    async with temp_db.write() as c:
        for n, (name, files) in enumerate(twins):
            twin = new_id()
            await c.execute(
                "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)",
                (twin, ids["site_a" if n % 2 else "site_b"], name),
            )
            for file in files:
                await c.execute(
                    "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
                    (ids[file], twin),
                )

    async def read(viewer: Viewer, asked: AssetFilter, hidden_only: bool) -> list[tuple[str, int]]:
        columns = await access.facet_columns(
            viewer, ["usernames"], asset_filter=asked, hidden_only=hidden_only, limit=50
        )
        return [(one.value.lower(), one.count) for one in columns["usernames"]]

    lacking = AssetFilter(where=Not(Where("has_tags")))
    for hide_one in (False, True):
        if hide_one:
            await hide(temp_db, "site", ids["site_b"], actors.admin.id)
        for viewer in _ways(actors):
            for asked in (NO_FILTER, lacking):
                for hidden_only in (False, True):
                    stored = await read(viewer, asked, hidden_only)
                    with monkeypatch.context() as walked:
                        walked.delitem(STORED_COLUMNS, "usernames")
                        assert stored == await read(viewer, asked, hidden_only), (viewer, asked)
    found = dict(await read(actors.guest, NO_FILTER, False))
    assert set(found) == {"tidewater100", "gull100", "reef", "shoal"}
    question = (tmp_path / "test.sqlite3", actors.admin, ["usernames"], NO_FILTER)
    small = await asyncio.to_thread(_panel_steps, *question)
    await plain_files(temp_db, ids["f1"], 400)
    # More files under one name move its count, not what the column reads.
    async with temp_db.write() as c:
        await c.execute(
            "INSERT INTO asset_usernames (asset_id, username_id) SELECT id, ? FROM assets"
            " WHERE identity LIKE 'plain-%'",
            (ids["user_b"],),
        )
    await counts_caught_up(temp_db)
    large = await asyncio.to_thread(_panel_steps, *question)
    assert large == small, f"{small} steps with 112 files, {large} with 512"


async def test_who_made_a_file_is_the_walks_own_answer(
    access: Repository, actors: Actors, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file made each way, and one whose download began long after it was imported."""
    ids = await _library(temp_db, plain=20)
    await access.grant(ObjectType.ROOT, ids["root"], actors.guest.id, Effect.SHARE)
    await hide(temp_db, "tag", ids["tag_a"], actors.admin.id)
    async with temp_db.write() as c:
        for file, operation in (("file0", "compress"), ("file9", "trim")):
            await c.execute(_PRODUCED, (new_id(), ids[file], operation))
        for file, began in (("file2", 0), ("file13", 1), ("file14", 9_000)):
            await c.execute(_DOWNLOADED, (new_id(), ids[file], began))
        decision = new_id()
        await c.execute(
            "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
            " actor_kind, actor_id) VALUES (?, 'ledger', '', '', '{}', 0, 'added', 'sift', 'swap')",
            (decision,),
        )
        await c.execute(
            "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
            " VALUES (?, 'asset', ?)",
            (decision, ids["file15"]),
        )
    for viewer in _ways(actors):
        for asked in (NO_FILTER, _VIDEOS):
            for hidden_only in (False, True):
                told = {"asset_filter": asked, "hidden_only": hidden_only}
                listed = await access.facet_columns(viewer, ["created"], **cast(Any, told))
                with monkeypatch.context() as walked:
                    walked.setattr(facet_column, "_MARKED_REST", {})
                    assert listed == await access.facet_columns(
                        viewer, ["created"], **cast(Any, told)
                    ), (viewer, asked, hidden_only)
    every = await access.facet_counts(_locked(actors), "created")
    assert {one.value: one.count for one in every} == {
        "compress": 1,
        "edit": 1,
        "swap": 1,
        "download": 2,
        "library": 27,
    }


async def test_view_status_groups_only_the_files_part_way_through(
    actors: Actors, temp_db: Database, tmp_path: Path
) -> None:
    ids = await _library(temp_db, plain=20)
    question = (tmp_path / "test.sqlite3", actors.admin, ["viewed"], AssetFilter(resume_min_ms=1))
    small = await asyncio.to_thread(_panel_steps, *question)
    await plain_files(temp_db, ids["f1"], 400)
    async with temp_db.write() as c:
        await c.execute(
            "INSERT INTO asset_user_state (asset_id, user_id, last_viewed_at, updated_at)"
            " SELECT id, ?, 1, 0 FROM assets WHERE identity LIKE 'plain-%'",
            (actors.admin.id,),
        )
    large = await asyncio.to_thread(_panel_steps, *question)
    # Each opened file's own row is asked for a place to go back to; its file is not read.
    assert large - small < 8 * 400, f"{small} steps with none opened, {large} with 400"


async def test_a_guests_columns_of_links_share_one_walk(
    access: Repository, actors: Actors, temp_db: Database, tmp_path: Path
) -> None:
    """A guest is read from their own files whatever a column links to, so once for them all: here
    while the counts per kind that answer these two are not yet whole."""
    ids = await _library(temp_db, plain=20)
    await temp_db.execute("UPDATE visibility_by_link SET upto = '', done = 0")
    await access.grant(ObjectType.ROOT, ids["root"], actors.guest.id, Effect.SHARE)
    counted = Counted(tmp_path / "test.sqlite3")
    try:
        columns = await FileReads(cast(Any, counted), cast(Any, None)).facet_columns(
            actors.guest, ["tags", "collections"], asset_filter=_IMAGES
        )
    finally:
        counted.connection.close()
    assert columns["tags"] and columns["collections"]
    walks = [text for text in counted.texts if "viewer_assets v" in text]
    assert len(walks) == 1, walks
