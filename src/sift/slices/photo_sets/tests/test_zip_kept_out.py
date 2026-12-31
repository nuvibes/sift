# SPDX-License-Identifier: AGPL-3.0-or-later
"""A ZIP file whose Photo Set somebody took away, by Undo or Delete, is not made into one again by
the next scan, wherever its folder moves; creating one from it by hand lets it in."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.kernel.photo_sets import MIN_PICTURES
from sift.kernel.wiring import part_of_app
from sift.slices.photo_sets import SERVICE
from sift.slices.photo_sets.derive import set_from_archive
from sift.slices.photo_sets.kept_out import ZipFile, is_kept_out, keep_out_on
from sift.slices.photo_sets.schema import initialize_photo_set_undo
from sift.slices.photo_sets.service import PhotoSetService
from sift.slices.photo_sets.tests.conftest import Shoot, db_path, read, sign_in, write
from sift.slices.photo_sets.tests.test_created_from_zips import ROUTE, _zip
from sift.slices.photo_sets.tests.test_derive import _with_a_database, derive_archive

pytestmark = [pytest.mark.integration]

BEACH = "shoot/beach.zip"


def _scan(
    client: TestClient, shoot: Shoot, pictures: list[str], rel_path: str = BEACH
) -> str | None:
    """The ZIP file offered as every scan offers one it meets."""
    return derive_archive(client, pictures, root_id=shoot.root, rel_path=rel_path, name="beach")


def _by_hand(client: TestClient, shoot: Shoot) -> dict[str, Any]:
    chosen = {"zips": [{"folder_id": shoot.folder, "name": "beach.zip"}]}
    pressed: dict[str, Any] = client.post(ROUTE, json=chosen).json()
    return pressed


def test_an_undone_zip_is_not_created_again_by_a_scan_until_a_person_does(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    pictures = _zip(client, shoot, "beach.zip", MIN_PICTURES)
    pressed = _by_hand(client, shoot)
    undone = client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo").json()
    assert undone["put_back"] == 1

    assert _scan(client, shoot, pictures) is None
    assert read(db_path(client), "SELECT id FROM photo_sets") == []

    again = _by_hand(client, shoot)
    [made] = again["created"]
    assert read(db_path(client), "SELECT zip_name FROM photo_set_kept_out") == []
    assert _scan(client, shoot, pictures) == made["id"]


def test_a_deleted_zip_set_stays_deleted_and_another_zip_of_that_name_does_not(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    pictures = _zip(client, shoot, "beach.zip", MIN_PICTURES)
    made = _scan(client, shoot, pictures)
    assert made is not None

    assert client.delete(f"/api/photo-sets/{made}").status_code == 204

    assert _scan(client, shoot, pictures) is None
    # The same file name in a folder of its own is another ZIP file.
    write(
        db_path(client),
        [
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES ('f-pier', ?, NULL, 'pier', 'pier')",
                (shoot.root,),
            )
        ],
    )
    pier = _zip(client, replace(shoot, folder="f-pier"), "pier.zip", MIN_PICTURES)
    write(
        db_path(client),
        [
            (
                "UPDATE asset_locations SET archive_rel_path = 'pier/beach.zip',"
                " rel_path = 'pier/beach.zip/' || filename WHERE folder_id = 'f-pier'",
                (),
            )
        ],
    )
    assert _scan(client, shoot, pier, "pier/beach.zip") is not None


def test_a_zip_kept_out_stays_out_when_its_folder_moves(client: TestClient, shoot: Shoot) -> None:
    me = sign_in(client, "admin")
    pictures = _zip(client, shoot, "beach.zip", MIN_PICTURES)
    pressed = _by_hand(client, shoot)
    client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo")
    write(
        db_path(client),
        [
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES ('f-root', ?, NULL, '', '')",
                (shoot.root,),
            )
        ],
    )
    app = client.app
    assert isinstance(app, FastAPI)
    library = app.state.library

    async def move() -> None:
        folder = await library.get_folder(shoot.folder)
        assert await library.move_folder(folder, "summer", actor=Actor.user(me)) is not None

    client.portal.call(move)  # type: ignore[union-attr]

    assert _scan(client, shoot, pictures, "summer/beach.zip") is None


def test_a_scan_that_meets_a_zip_kept_out_writes_nothing(client: TestClient, shoot: Shoot) -> None:
    """Every scan offers it again, so each scan would hold the one writer for every such ZIP file."""
    sign_in(client, "admin")
    pictures = _zip(client, shoot, "beach.zip", MIN_PICTURES)
    pressed = _by_hand(client, shoot)
    client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo")
    writes: list[str] = []

    async def scan(content: ContentStore, service: PhotoSetService) -> str | None:
        write = service.database.write

        def counted() -> Any:
            writes.append("write")
            return write()

        service.database.write = counted  # type: ignore[method-assign]
        return await set_from_archive(
            pictures,
            root_id=shoot.root,
            rel_path=BEACH,
            name="beach",
            content=content,
            service=service,
        )

    assert _with_a_database(client, scan) is None
    assert writes == []


def test_a_zip_with_no_file_in_the_library_is_not_kept_out(
    client: TestClient, shoot: Shoot
) -> None:
    """One of the same name was; this one lies where the library holds nothing."""
    sign_in(client, "admin")
    _zip(client, shoot, "beach.zip", MIN_PICTURES)
    pressed = _by_hand(client, shoot)
    client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo")

    async def asked(content: ContentStore, service: PhotoSetService) -> str:
        return str(await is_kept_out(service.database, content, shoot.root, "winter/beach.zip"))

    assert _with_a_database(client, asked) == "False"


def test_a_set_sift_dissolves_keeps_no_zip_out(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    pictures = _zip(client, shoot, "beach.zip", MIN_PICTURES)
    made = _scan(client, shoot, pictures)
    app = client.app
    assert isinstance(app, FastAPI)

    async def dissolve() -> None:
        actor = Actor.sift("photo_set_floor")
        await part_of_app(app, SERVICE).delete(str(made), actor=actor, under_floor=MIN_PICTURES)

    client.portal.call(dissolve)  # type: ignore[union-attr]

    assert _scan(client, shoot, pictures) is not None


async def test_the_step_comes_to_a_library_from_before_it(temp_db: Database) -> None:
    """Twice is once."""
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE photo_set_kept_out")
        for _ in range(2):
            await initialize_photo_set_undo(connection, 4)
    rows = await temp_db.fetch_all("SELECT name FROM sqlite_master", ())
    names = {str(row["name"]) for row in rows}
    assert "photo_set_kept_out" in names


async def test_a_zip_kept_out_before_its_place_was_stored_stays_out(temp_db: Database) -> None:
    """The step makes the table again, without the tie that took a row away with its folder."""
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE photo_set_kept_out")
        await connection.execute(
            "CREATE TABLE photo_set_kept_out (zip_name TEXT NOT NULL, folder_id TEXT NOT NULL"
            " REFERENCES folders(id) ON DELETE CASCADE, kept_at INTEGER NOT NULL,"
            " PRIMARY KEY (zip_name, folder_id))"
        )
        await connection.execute(
            "CREATE INDEX ix_photo_set_kept_out_folder ON photo_set_kept_out(folder_id)"
        )
        await connection.execute("PRAGMA defer_foreign_keys = ON")
        await connection.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES ('r', 'a', 'a', 0)"
        )
        await connection.execute(
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
            " VALUES ('f', 'r', NULL, '', '')"
        )
        await connection.execute("INSERT INTO photo_set_kept_out VALUES ('beach.zip', 'f', 5)")
        for _ in range(2):
            await initialize_photo_set_undo(connection, 6)
    kept = "SELECT zip_name, folder_id, kept_at, place FROM photo_set_kept_out"
    assert [tuple(row) for row in await temp_db.fetch_all(kept, ())] == [
        ("beach.zip", "f", 5, None)
    ]
    await temp_db.execute("DELETE FROM folders WHERE id = 'f'", ())
    assert len(await temp_db.fetch_all(kept, ())) == 1


def test_a_scan_never_ties_a_zip_to_a_set_being_deleted(client: TestClient, shoot: Shoot) -> None:
    me = sign_in(client, "admin")
    pictures = _zip(client, shoot, "beach.zip", MIN_PICTURES)
    going = _scan(client, shoot, pictures)
    app = client.app
    assert isinstance(app, FastAPI)
    sets = part_of_app(app, SERVICE)

    async def begin() -> None:
        async with sets.database.write() as connection:
            await sets.begin_delete_on(connection, str(going), actor=Actor.user(me))

    client.portal.call(begin)  # type: ignore[union-attr]

    assert _scan(client, shoot, pictures) not in (None, going)


@pytest.mark.parametrize("orphan", [False, True], ids=["created", "tied to a set it had"])
def test_an_undo_after_the_scan_asked_still_keeps_the_zip_out(
    client: TestClient, shoot: Shoot, orphan: bool
) -> None:
    """The scan has asked and been told yes when the Undo lands; its write asks again."""
    sign_in(client, "admin")
    pictures = _zip(client, shoot, "beach.zip", MIN_PICTURES)
    if orphan:
        assert _scan(client, shoot, pictures) is not None
        write(
            db_path(client),
            [("UPDATE photo_sets SET archive_root_id = NULL, archive_rel_path = NULL", ())],
        )
    before = read(db_path(client), "SELECT id, archive_rel_path FROM photo_sets")

    async def scan(content: ContentStore, service: PhotoSetService) -> str | None:
        chosen = content.stills_among

        async def then_the_undo(asset_ids: Sequence[str]) -> list[str]:
            async with service.database.write() as connection:
                await keep_out_on(connection, ZipFile(shoot.folder, "beach.zip"))
            return await chosen(asset_ids)

        content.stills_among = then_the_undo  # type: ignore[method-assign]
        return await set_from_archive(
            pictures,
            root_id=shoot.root,
            rel_path=BEACH,
            name="beach",
            content=content,
            service=service,
        )

    assert _with_a_database(client, scan) is None
    assert read(db_path(client), "SELECT id, archive_rel_path FROM photo_sets") == before


@pytest.mark.parametrize("back", [True, False], ids=["the same place", "another place"])
def test_a_zip_kept_out_stays_out_when_its_library_folder_is_removed_and_added_again(
    client: TestClient, shoot: Shoot, back: bool
) -> None:
    """Added again it is a new library folder, known by its place: a ZIP file of that name in
    another place is offered as any is."""
    me = sign_in(client, "admin")
    _zip(client, shoot, "beach.zip", MIN_PICTURES)
    pressed = _by_hand(client, shoot)
    client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo")
    kept = "SELECT zip_name FROM photo_set_kept_out"
    assert [row["zip_name"] for row in read(db_path(client), kept)] == ["beach.zip"]
    where = "SELECT abs_path FROM library_roots WHERE id = ?"
    (was,) = read(db_path(client), where, (shoot.root,))
    place = str(was["abs_path"]) if back else str(Path(str(was["abs_path"])) / "elsewhere")
    app = client.app
    assert isinstance(app, FastAPI)

    async def removed() -> None:
        await app.state.library.delete_root(shoot.root, actor=Actor.user(me))

    client.portal.call(removed)  # type: ignore[union-attr]

    assert [row["zip_name"] for row in read(db_path(client), kept)] == ["beach.zip"]
    write(
        db_path(client),
        [
            ("UPDATE assets SET identity = 'was-' || id", ()),
            (
                "INSERT INTO library_roots (id, name, abs_path, created_at)"
                " VALUES ('again', 'a', ?, 0)",
                (place,),
            ),
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES ('f-again', 'again', NULL, 'shoot', 'shoot')",
                (),
            ),
        ],
    )
    again = replace(shoot, root="again", folder="f-again")
    pictures = _zip(client, again, "beach.zip", MIN_PICTURES)
    assert (_scan(client, again, pictures) is None) is back
    if back:
        folder = "SELECT folder_id FROM photo_set_kept_out"
        assert [row["folder_id"] for row in read(db_path(client), folder)] == ["f-again"]


def test_a_zip_whose_folder_left_the_library_has_its_set_deleted_and_nothing_kept_out(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    _zip(client, shoot, "beach.zip", MIN_PICTURES)
    [made] = _by_hand(client, shoot)["created"]
    app = client.app
    assert isinstance(app, FastAPI)
    library = app.state.library

    async def forgotten() -> None:
        assert await library.remove_folder(shoot.folder)

    client.portal.call(forgotten)  # type: ignore[union-attr]
    # The pictures are still recorded in the ZIP file, in no folder.
    held = read(
        db_path(client),
        "SELECT DISTINCT folder_id FROM asset_locations WHERE archive_rel_path = ?",
        (BEACH,),
    )
    assert held == [{"folder_id": None}]

    assert client.delete(f"/api/photo-sets/{made['id']}").status_code == 204

    assert read(db_path(client), "SELECT id FROM photo_sets") == []
    assert read(db_path(client), "SELECT zip_name FROM photo_set_kept_out") == []


async def test_a_zip_none_of_whose_files_is_in_the_library_is_kept_out_by_nobody(
    temp_db: Database, content_store: ContentStore
) -> None:
    await temp_db.initialize_schema()
    await temp_db.execute(
        "INSERT INTO photo_set_kept_out (zip_name, folder_id, kept_at) VALUES ('beach.zip', 'f', 5)"
    )
    assert await is_kept_out(temp_db, content_store, "r", "summer/beach.zip") is False
