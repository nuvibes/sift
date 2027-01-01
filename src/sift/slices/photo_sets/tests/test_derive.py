# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Repository
from sift.kernel.content import ContentStore
from sift.kernel.db import Database, IntegrityError
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.kernel.photo_sets import MIN_PICTURES
from sift.kernel.vocabulary import VIA_ARCHIVE
from sift.slices.photo_sets.derive import (
    set_from_archive,
    set_from_post,
    set_from_stash_library,
)
from sift.slices.photo_sets.service import _BY_ARCHIVE, PhotoSetService
from sift.slices.photo_sets.tests.conftest import Shoot, db_path, read, write

pytestmark = [pytest.mark.integration]

Runner = Callable[[ContentStore, PhotoSetService], Awaitable[str | None]]

_EPOCH = 1_700_000_000

_INSERT_ASSET = """
INSERT INTO assets (id, identity, media_type, size_bytes, original_filename, added_at)
VALUES (?, ?, ?, 10, ?, ?)
"""
_INSERT_LOCATION = """
INSERT INTO asset_locations
    (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
"""


def put(
    client: TestClient, shoot: Shoot, name: str, kind: str, *, folder: str | None = None
) -> str:
    asset_id = new_id()
    write(
        db_path(client),
        [
            (_INSERT_ASSET, (asset_id, f"digest-{name}", kind, name, _EPOCH)),
            (
                _INSERT_LOCATION,
                (
                    new_id(),
                    asset_id,
                    shoot.root,
                    folder or shoot.folder,
                    f"shoot/{name}",
                    name,
                    _EPOCH,
                    _EPOCH,
                ),
            ),
        ],
    )
    return asset_id


def derive_archive(
    client: TestClient,
    asset_ids: list[str],
    *,
    root_id: str,
    rel_path: str = "galleries/100200.zip",
    name: str = "100200",
) -> str | None:

    async def run(content: ContentStore, service: PhotoSetService) -> str | None:
        return await set_from_archive(
            asset_ids,
            root_id=root_id,
            rel_path=rel_path,
            name=name,
            content=content,
            service=service,
        )

    return _with_a_database(client, run)


def _with_a_database(client: TestClient, run: Runner) -> str | None:
    settings = client.app.state.settings  # type: ignore[attr-defined]

    async def go() -> str | None:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            content = ContentStore(database, settings)
            service = PhotoSetService(database, Repository(database, content))
            return await run(content, service)
        finally:
            await database.close()

    return asyncio.run(go())


def test_a_derived_run_of_pictures_becomes_a_set_in_the_order_it_was_handed_in(
    client: TestClient, shoot: Shoot
) -> None:
    arrived = [put(client, shoot, f"{index:03}.jpg", "image") for index in range(MIN_PICTURES + 1)]
    arrived.reverse()

    made = _derive_stash(client, arrived, name="summer")
    assert made is not None
    members = [
        str(row["asset_id"])
        for row in read(
            db_path(client),
            "SELECT asset_id FROM photo_set_items WHERE photo_set_id = ? ORDER BY position",
            (made,),
        )
    ]
    assert members == arrived


def test_a_derived_set_is_an_ordinary_set_on_the_wall(client: TestClient, shoot: Shoot) -> None:
    from sift.slices.photo_sets.tests.conftest import sign_in

    sign_in(client)
    arrived = [put(client, shoot, f"{index:03}.jpg", "image") for index in range(MIN_PICTURES)]
    made = _derive_stash(client, arrived, name="summer")

    wall = client.get("/api/photo-sets").json()
    assert [one["id"] for one in wall["items"]] == [made]
    assert wall["items"][0]["name"] == "summer"
    assert wall["items"][0]["origin"] == "stash_library"
    assert client.get(f"/api/photo-sets/{made}").json()["item_count"] == MIN_PICTURES


def test_an_archive_of_pictures_becomes_a_set(client: TestClient, shoot: Shoot) -> None:
    pictures = [put(client, shoot, f"1{n:02d}.jpg", "image") for n in range(MIN_PICTURES)]

    made = derive_archive(client, pictures, root_id=shoot.root)

    assert made is not None
    sets = read(db_path(client), "SELECT * FROM photo_sets", ())
    assert len(sets) == 1
    assert sets[0]["origin"] == "archive"
    assert sets[0]["archive_root_id"] == shoot.root
    assert sets[0]["archive_rel_path"] == "galleries/100200.zip"
    assert sets[0]["cover_asset_id"] == pictures[0]


def test_scanning_one_archive_twice_leaves_one_set(client: TestClient, shoot: Shoot) -> None:
    pictures = [put(client, shoot, f"2{n:02d}.jpg", "image") for n in range(MIN_PICTURES)]

    first = derive_archive(client, pictures, root_id=shoot.root)
    second = derive_archive(client, pictures, root_id=shoot.root)

    assert first == second
    assert len(read(db_path(client), "SELECT * FROM photo_sets", ())) == 1
    assert len(read(db_path(client), "SELECT * FROM photo_set_items", ())) == MIN_PICTURES


def test_a_rescan_that_found_more_pictures_fills_the_set_it_already_made(
    client: TestClient, shoot: Shoot
) -> None:
    pictures = [put(client, shoot, f"3{n:02d}.jpg", "image") for n in range(MIN_PICTURES)]
    first = derive_archive(client, pictures, root_id=shoot.root)

    pictures.append(put(client, shoot, "3ZZ.jpg", "image"))
    second = derive_archive(client, pictures, root_id=shoot.root)

    assert first == second
    assert len(read(db_path(client), "SELECT * FROM photo_sets", ())) == 1
    assert len(read(db_path(client), "SELECT * FROM photo_set_items", ())) == MIN_PICTURES + 1


def test_the_same_path_in_two_libraries_is_two_shoots(client: TestClient, shoot: Shoot) -> None:
    other_root = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
                (other_root, "second", "/libraries/second", _EPOCH),
            )
        ],
    )
    here = [put(client, shoot, f"4{n:02d}.jpg", "image") for n in range(MIN_PICTURES)]
    elsewhere = [put(client, shoot, f"5{n:02d}.jpg", "image") for n in range(MIN_PICTURES)]

    first = derive_archive(client, here, root_id=shoot.root)
    second = derive_archive(client, elsewhere, root_id=other_root)

    assert first != second
    assert len(read(db_path(client), "SELECT * FROM photo_sets", ())) == 2


def test_one_video_in_the_archive_refuses_the_whole_thing(client: TestClient, shoot: Shoot) -> None:
    mixed = [put(client, shoot, f"6{n:02d}.jpg", "image") for n in range(MIN_PICTURES)]
    mixed.append(put(client, shoot, "6ZZ.mp4", "video"))

    assert derive_archive(client, mixed, root_id=shoot.root) is None
    assert read(db_path(client), "SELECT * FROM photo_sets", ()) == []


def test_two_pictures_in_an_archive_are_not_a_shoot(client: TestClient, shoot: Shoot) -> None:
    pair = [put(client, shoot, f"7{n:02d}.jpg", "image") for n in range(MIN_PICTURES - 1)]

    assert derive_archive(client, pair, root_id=shoot.root) is None
    assert read(db_path(client), "SELECT * FROM photo_sets", ()) == []


def _derive_stash(client: TestClient, asset_ids: list[str], name: str = "a gallery") -> str | None:
    async def run(content: ContentStore, service: PhotoSetService) -> str | None:
        return await set_from_stash_library(asset_ids, name=name, content=content, service=service)

    return _with_a_database(client, run)


def _derive_post(
    client: TestClient, asset_ids: list[str], name: str = "quietharbour"
) -> str | None:
    async def run(content: ContentStore, service: PhotoSetService) -> str | None:
        made = await set_from_post(asset_ids, name=name, content=content, service=service)
        return None if made is None else f"{made.id} {made.name}"

    return _with_a_database(client, run)


def test_one_posts_pictures_become_a_set_read_from_their_names(
    client: TestClient, shoot: Shoot
) -> None:
    pictures = [put(client, shoot, f"{index:03}.jpg", "image") for index in range(MIN_PICTURES)]

    made = _derive_post(client, pictures, name="quietharbour")

    assert made is not None
    [row] = read(db_path(client), "SELECT * FROM photo_sets", ())
    assert made == f"{row['id']} quietharbour"
    assert (row["origin"], row["origin_url"]) == ("filename", None)


def test_a_post_with_a_video_in_it_makes_no_set(client: TestClient, shoot: Shoot) -> None:
    pictures = [put(client, shoot, f"{index:03}.jpg", "image") for index in range(MIN_PICTURES)]
    pictures.append(put(client, shoot, "clip.mp4", "video"))

    assert _derive_post(client, pictures) is None
    assert read(db_path(client), "SELECT * FROM photo_sets", ()) == []


def test_an_archive_added_back_finds_its_set_rather_than_making_a_second(
    client: TestClient, shoot: Shoot
) -> None:
    pictures = [put(client, shoot, f"8{n:02d}.jpg", "image") for n in range(MIN_PICTURES)]
    made = derive_archive(client, pictures, root_id=shoot.root)
    other = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
                (other, "library again", "/libraries/again", _EPOCH),
            ),
            ("UPDATE photo_sets SET archive_root_id = NULL", ()),
        ],
    )

    again = derive_archive(client, pictures, root_id=other)

    assert again == made
    [row] = read(db_path(client), "SELECT * FROM photo_sets", ())
    assert row["archive_root_id"] == other


def test_an_archive_holding_a_few_of_an_old_sets_pictures_does_not_take_it_over(
    client: TestClient, shoot: Shoot
) -> None:
    pictures = [put(client, shoot, f"6{n:02d}.jpg", "image") for n in range(MIN_PICTURES)]
    made = derive_archive(client, pictures, root_id=shoot.root)
    other = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
                (other, "library again", "/libraries/again", _EPOCH),
            ),
            ("UPDATE photo_sets SET archive_root_id = NULL", ()),
        ],
    )
    newer = [put(client, shoot, f"7{n:02d}.jpg", "image") for n in range(MIN_PICTURES + 1)]

    again = derive_archive(client, [*pictures[:2], *newer], root_id=other)

    assert again is not None and again != made
    assert len(read(db_path(client), "SELECT * FROM photo_sets", ())) == 2


def test_a_grouping_that_loses_the_race_to_make_an_archives_set_takes_the_winners(
    client: TestClient, shoot: Shoot
) -> None:
    pictures = [put(client, shoot, f"5{n:02d}.jpg", "image") for n in range(MIN_PICTURES)]
    where = (shoot.root, "galleries/race.zip")

    async def race(content: ContentStore, service: PhotoSetService) -> str | None:
        looked = service._db.fetch_one

        async def nothing_yet(sql: str, params: tuple[object, ...]) -> object:
            if sql is _BY_ARCHIVE and not getattr(nothing_yet, "won", False):
                nothing_yet.won = True  # type: ignore[attr-defined]
                await service.create(
                    "winner", origin="archive", archive_root_id=where[0], archive_rel_path=where[1]
                )
                return None
            return await looked(sql, params)

        service._db.fetch_one = nothing_yet  # type: ignore[method-assign, assignment]
        return await set_from_archive(
            pictures,
            root_id=where[0],
            rel_path=where[1],
            name="race",
            content=content,
            service=service,
        )

    made = _with_a_database(client, race)
    sets = read(db_path(client), "SELECT id, name FROM photo_sets", ())
    assert len(sets) == 1 and sets[0]["name"] == "winner" and made == sets[0]["id"]


def test_an_archive_grouped_after_a_stash_import_takes_the_set_the_import_made(
    client: TestClient, shoot: Shoot
) -> None:
    pictures = [put(client, shoot, f"9{n:02d}.jpg", "image") for n in range(MIN_PICTURES)]

    async def imported(content: ContentStore, service: PhotoSetService) -> str | None:
        return await set_from_stash_library(
            pictures, name="harbor", content=content, service=service
        )

    made = _with_a_database(client, imported)
    grouped = derive_archive(client, pictures, root_id=shoot.root, rel_path="harbor.zip")

    assert grouped == made
    [row] = read(db_path(client), "SELECT * FROM photo_sets", ())
    assert row["origin"] == "stash_library"
    assert (row["archive_root_id"], row["archive_rel_path"]) == (shoot.root, "harbor.zip")


def test_the_set_holding_a_grouping_is_one_with_every_picture_where_they_are_most_of_it(
    client: TestClient, shoot: Shoot
) -> None:

    answers: list[str | None] = []

    async def run(content: ContentStore, service: PhotoSetService) -> str | None:
        made = await service.create("three")
        pictures = [shoot.first, shoot.second, shoot.clip]
        await service.add(made.id, pictures, actor=Actor.sift(VIA_ARCHIVE))
        answers.append(await service.holding([shoot.first, shoot.second, shoot.first]))
        answers.append(await service.holding([shoot.first]))
        answers.append(await service.holding([shoot.first, new_id()]))
        answers.append(await service.holding([]))
        return made.id

    made = _with_a_database(client, run)

    assert answers == [made, None, None, None]


def test_a_refusal_that_is_not_another_grouping_s_set_is_not_swallowed(
    client: TestClient, shoot: Shoot
) -> None:

    async def run(content: ContentStore, service: PhotoSetService) -> str | None:
        with pytest.raises(IntegrityError, match="FOREIGN KEY"):
            await service._made_once(new_id(), "gone.zip", "gone", [], [])
        return None

    _with_a_database(client, run)


def test_a_grouping_too_small_makes_no_set(client: TestClient, shoot: Shoot) -> None:
    few = [put(client, shoot, f"{index:03}.jpg", "image") for index in range(MIN_PICTURES - 1)]

    assert _derive_post(client, few) is None
    assert _derive_stash(client, few) is None
    assert read(db_path(client), "SELECT * FROM photo_sets", ()) == []

    assert _derive_post(client, [*few, put(client, shoot, "last.jpg", "image")]) is not None
