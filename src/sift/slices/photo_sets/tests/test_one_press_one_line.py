# SPDX-License-Identifier: AGPL-3.0-or-later
"""One press that creates many Photo Sets is one History line, however its sets were filled."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access.history_press_totals import (
    PRESS_TOTALS_DIFFERENCES,
    TOTALS_DIFFERENCES,
)
from sift.kernel.access.history_presses import PRESS_DIFFERENCES
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.photo_sets.schema import initialize_photo_set_undo
from sift.slices.photo_sets.tests.conftest import (
    Shoot,
    contents,
    db_path,
    edit_items,
    read,
    sign_in,
    write,
)
from sift.slices.photo_sets.tests.test_created_from_zips import _zip

pytestmark = [pytest.mark.integration]

ROUTE = "/api/photo-sets/from-folders"
FOLDERS = 50


def _folders(client: TestClient, shoot: Shoot, count: int) -> list[str]:
    """`count` folders of two stills each: more than the press puts in itself."""
    made: list[str] = []
    statements: list[tuple[str, tuple[object, ...]]] = []
    for number in range(count):
        folder, name = new_id(), f"day {number:02d}"
        made.append(folder)
        statements.append(
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, ?, NULL, ?, ?)",
                (folder, shoot.root, name, name),
            )
        )
        for at in range(2):
            asset = new_id()
            statements.append(
                (
                    "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename,"
                    " added_at) VALUES (?, ?, 'image', 1, ?, 0)",
                    (asset, f"digest-{number}-{at}", f"{at}.jpg"),
                )
            )
            statements.append(
                (
                    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                    " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                    (new_id(), asset, shoot.root, folder, f"{name}/{at}.jpg", f"{at}.jpg"),
                )
            )
    write(db_path(client), statements)
    return made


def _filled(path: Path, *, within: float = 60.0) -> None:
    until = time.monotonic() + within
    while time.monotonic() < until:
        if not read(path, "SELECT 1 FROM photo_set_filling WHERE done < total"):
            return
        time.sleep(0.1)
    raise AssertionError("the sets were never filled")


def _said(line: dict[str, object]) -> str:
    pieces = line["pieces"]
    assert isinstance(pieces, list)
    return "".join(str(piece["text"]) for piece in pieces)


def test_fifty_folders_in_one_press_are_one_history_line(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    folders = _folders(client, shoot, FOLDERS)

    pressed = client.post(ROUTE, json={"folder_ids": folders}).json()
    assert len(pressed["created"]) == FOLDERS
    _filled(db_path(client))

    page = client.get("/api/ledger", params={"limit": 100}).json()
    lines = [_said(one) for one in page["items"]]
    assert lines == [f"You created {FOLDERS} Photo Sets from folders"], lines
    # What the press did is under its line: the sets, and the files put in them.
    [line] = page["items"]
    assert [group["words"] for group in line["detail"]] == [
        f"{FOLDERS} Photo Sets",
        f"{FOLDERS * 2} files",
    ]
    assert (line["folded"], line["files"], page["total"]) == (1, None, 1)
    # The record's own checks: every act in a press, every press summed right.
    for check in (PRESS_DIFFERENCES, TOTALS_DIFFERENCES, PRESS_TOTALS_DIFFERENCES):
        assert read(db_path(client), check) == []


def _ledger(client: TestClient, **narrowed: object) -> list[str]:
    page = client.get("/api/ledger", params={"limit": 100, **narrowed}).json()
    return [_said(one) for one in page["items"]]


def test_a_zip_made_into_a_set_is_one_history_line(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    _zip(client, shoot, "three-pictures.zip", 3)

    pressed = client.post(
        ROUTE, json={"zips": [{"folder_id": shoot.folder, "name": "three-pictures.zip"}]}
    )

    assert pressed.status_code == 200, pressed.text
    assert _ledger(client) == ["You created the Photo Set three-pictures from a ZIP file"]
    page = client.get("/api/ledger", params={"limit": 100}).json()
    assert [group["words"] for group in page["items"][0]["detail"]] == ["3 files"]
    # Narrowed to the decisions, to Photo Sets or to files, the acts under it are still no lines.
    assert _ledger(client, decisions=True) == [
        "You created the Photo Set three-pictures from a ZIP file"
    ]
    assert _ledger(client, kind="photo_set") == []
    assert _ledger(client, kind="asset") == []
    assert _ledger(client, verb="linked") == []


def test_a_file_and_its_set_still_say_the_file_was_added(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    pictures = _zip(client, shoot, "kept.zip", 2)
    made = client.post(ROUTE, json={"zips": [{"folder_id": shoot.folder, "name": "kept.zip"}]})
    set_id = made.json()["created"][0]["id"]

    file_lines = client.get(f"/api/assets/{pictures[0]}/history").json()["items"]
    set_lines = client.get(f"/api/photo-sets/{set_id}/history").json()

    assert "You added this file to kept" in [one["what"] for one in file_lines]
    assert "You added 2 files to this Photo Set" in [one["what"] for one in set_lines]


def test_undo_takes_the_sets_back_and_history_says_the_press_once(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    folders = _folders(client, shoot, 3)
    pressed = client.post(ROUTE, json={"folder_ids": folders}).json()
    _filled(db_path(client))

    undone = client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo").json()

    assert (undone["put_back"], undone["of"]) == (3, 3)
    assert read(db_path(client), "SELECT id FROM photo_sets") == []
    page = client.get("/api/ledger", params={"limit": 100}).json()
    [line] = page["items"]
    assert _said(line) == "You created 3 Photo Sets from folders"
    assert line["receipt"]["reversed_at"] is not None


def test_files_added_by_hand_afterwards_are_a_line_of_their_own(
    client: TestClient, shoot: Shoot
) -> None:
    """Only the press's own acts are under its receipt: what somebody does to the set next is
    not, though it is the same act on the same set within the minute."""
    sign_in(client, "admin")
    [folder] = _folders(client, shoot, 1)
    set_id = client.post(ROUTE, json={"folder_ids": [folder]}).json()["created"][0]["id"]
    assert len(contents(client, set_id)) == 2

    assert edit_items(client, set_id, shoot.pictures).status_code == 200

    assert _ledger(client) == [
        "You added 2 files to the Photo Set day 00",
        "You created the Photo Set day 00 from a folder",
    ]


def test_a_press_of_many_files_pages_them_under_its_line(client: TestClient, shoot: Shoot) -> None:
    """A set filled behind the press: its files are under the press's line all the same, the
    first page listed and the rest paged from the line."""
    sign_in(client, "admin")
    pictures = _zip(client, shoot, "many.zip", 130)

    pressed = client.post(ROUTE, json={"zips": [{"folder_id": shoot.folder, "name": "many.zip"}]})
    _filled(db_path(client))

    receipt = pressed.json()["receipt"]
    kept = read(db_path(client), "SELECT receipt_id FROM photo_set_filling")
    assert [one["receipt_id"] for one in kept] == [receipt]
    [line] = client.get("/api/ledger", params={"limit": 100}).json()["items"]
    assert _said(line) == "You created the Photo Set many from a ZIP file"
    assert [group["words"] for group in line["detail"]] == ["100 of 130 files"]
    assert (line["files"], line["folded"]) == (130, 1)
    rest = client.get(f"/api/ledger/{receipt}/files", params={"offset": 100}).json()
    listed = {one["id"] for one in line["detail"][0]["entries"]}
    assert (rest["total"], len(rest["items"])) == (130, 30)
    assert listed | {one["id"] for one in rest["items"]} == set(pictures)


def test_a_press_from_before_reads_as_one_line_after_the_step(
    client: TestClient, shoot: Shoot
) -> None:
    """A library at the version before: its presses' acts name no receipt and a filling row
    keeps none. The step writes both from what the receipts and the filling rows hold."""
    sign_in(client, "admin")
    folders = _folders(client, shoot, 20)
    receipt = client.post(ROUTE, json={"folder_ids": folders}).json()["receipt"]
    _filled(db_path(client))
    path = db_path(client)
    write(
        path,
        [
            ("UPDATE workbench_decisions SET under = NULL", ()),
            ("ALTER TABLE photo_set_filling DROP COLUMN receipt_id", ()),
        ],
    )
    assert len(_ledger(client)) == 21

    async def run() -> None:
        database = Database(path, readers=1)
        await database.connect()
        try:
            for _ in range(2):
                async with database.write() as connection:
                    await initialize_photo_set_undo(connection, 3)
        finally:
            await database.close()

    asyncio.run(run())
    kept = read(path, "SELECT DISTINCT receipt_id FROM photo_set_filling")
    assert [one["receipt_id"] for one in kept] == [receipt]
    assert _ledger(client) == ["You created 20 Photo Sets from folders"]
    for check in (PRESS_DIFFERENCES, TOTALS_DIFFERENCES, PRESS_TOTALS_DIFFERENCES):
        assert read(path, check) == []
