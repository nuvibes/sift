# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removing a facial fingerprints file over HTTP: only what it brought goes, its History line puts
it back, and the pictures an Undo needs are left alone in between."""

from __future__ import annotations

import json
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.config import Settings, get_settings
from sift.kernel.db import Database
from sift.kernel.tidy import Resources
from sift.kernel.workbench import DOER, Recorded, Worded
from sift.slices.faces.service_pack_removal import (
    PACK_REMOVED_QUEUE,
    TAKEN_IN_AGAIN,
    RemovedPackRecords,
)
from sift.slices.faces.store_pack_removal import PICTURE
from sift.slices.faces.tests import test_routes
from sift.slices.faces.tests.test_routes import _INSERT_PERSON, db_path, sign_in, write
from sift.slices.faces.tidy import LeftoverFacePictures

pytestmark = pytest.mark.integration

app = test_routes.app
client = test_routes.client

_PACK = (
    "INSERT INTO face_packs (id, name, version, recognizer, dimension, digest, installed_at)"
    " VALUES (?, ?, '2', 'r', 2, ?, ?)"
)
_ENTRY = (
    "INSERT INTO pack_entries (id, pack_id, name, claimed_person_id, created_at)"
    " VALUES (?, ?, ?, ?, 0)"
)
_FACE = (
    "INSERT INTO pack_entry_faces (id, entry_id, crop_path, crop_digest, embedding, quality,"
    " recognizer) VALUES (?, ?, ?, ?, X'0000803F', 0.9, 'r')"
)
_REFERENCE = (
    "INSERT INTO face_references (id, person_id, crop_path, crop_digest, embedding, quality,"
    " origin, pack_id, recognizer, track_id, created_at)"
    " VALUES (?, ?, ?, ?, X'0000803F', 0.9, ?, ?, 'r', ?, 0)"
)


def read_rows(path: Path, sql: str, params: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
    with sqlite3.connect(path) as connection:  # nosemgrep: sift-no-database-driver-outside-kernel
        return list(connection.execute(sql, params))


def _faces_root(client: TestClient) -> Path:
    return get_settings().data_dir / "faces"


def _held(client: TestClient) -> None:
    """Studio Faces brought Wren two faces and holds Cass waiting; Second Faces gave Wren one of
    the same pictures; Wren confirmed a third here; a swap and the folders' row stand apart."""
    root = _faces_root(client)
    for picture in ("references/r1/r1.jpg", "packs/f1/f1.jpg"):
        (root / picture).parent.mkdir(parents=True, exist_ok=True)
        (root / picture).write_bytes(b"picture")
    write(
        db_path(client),
        [
            (_PACK, ("pk", "Studio Faces", "d1", 2000)),
            (_PACK, ("pk2", "Second Faces", "d2", 1000)),
            (_PACK, ("sw", "swap one two", "d3", 3000)),
            (_PACK, ("fo", "Folders you imported", "d4", 4000)),
            (_INSERT_PERSON, ("p1", "Wren Halloway")),
            (_INSERT_PERSON, ("p2", "Ilse Marrow")),
            (_ENTRY, ("e1", "pk", "Cass Ivory", None)),
            (_ENTRY, ("e2", "pk", "Wren Halloway", "p1")),
            (_ENTRY, ("e9", "pk2", "Wren Halloway", "p1")),
            (_FACE, ("f1", "e1", "packs/f1/f1.jpg", "a")),
            *((_FACE, (f"f{digest}", "e2", None, digest)) for digest in ("d1", "d2", "d3", "d4")),
            (_FACE, ("f9", "e9", None, "d2")),
            # Brought by Studio Faces alone: goes.
            (_REFERENCE, ("r1", "p1", "references/r1/r1.jpg", "d1", "pack", None, None)),
            # Second Faces gave Wren the same picture: stays.
            (_REFERENCE, ("r2", "p1", None, "d2", "pack", None, None)),
            # Confirmed on a face here as well: stays.
            (_REFERENCE, ("r3", "p1", None, "d3", "pack", None, "t1")),
            # Written with the file's id: goes, unless a confirmation holds it too.
            (_REFERENCE, ("r4", "p2", None, "x1", "pack", "pk", None)),
            (_REFERENCE, ("r5", "p2", None, "x2", "pack", "pk", "t2")),
            # Ilse's own, of a picture Studio Faces also holds for Wren: never its business.
            (_REFERENCE, ("r6", "p2", None, "d1", "confirmed", None, None)),
            # Wren's own, added here, of a picture Studio Faces also holds for her: stays.
            (_REFERENCE, ("r7", "p1", None, "d4", "added", None, None)),
        ],
    )


def _references(client: TestClient) -> list[tuple[object, ...]]:
    return read_rows(db_path(client), "SELECT id, pack_id FROM face_references ORDER BY id")


def test_the_list_holds_each_file_with_what_removing_it_takes_out(client: TestClient) -> None:
    """Never a swap's or the folders' standing row: those are not a file anybody imported."""
    sign_in(client, "admin")
    _held(client)

    answer = client.get("/api/faces/packs")

    assert answer.status_code == 200, answer.text
    assert [
        (one["id"], one["name"], one["waiting"], one["faces"]) for one in answer.json()["items"]
    ] == [("pk", "Studio Faces", 1, 2), ("pk2", "Second Faces", 0, 0)]


def test_removing_a_file_takes_out_only_what_it_brought(client: TestClient) -> None:
    sign_in(client, "admin")
    _held(client)

    answer = client.delete("/api/faces/packs/pk")

    assert answer.status_code == 200, answer.text
    assert (answer.json()["faces"], answer.json()["waiting"]) == (2, 1)
    assert _references(client) == [
        ("r2", None),
        ("r3", None),
        ("r5", None),
        ("r6", None),
        ("r7", None),
    ]
    assert read_rows(db_path(client), "SELECT id FROM pack_entries ORDER BY id") == [("e9",)]
    assert read_rows(db_path(client), "SELECT id FROM face_packs ORDER BY id") == [
        ("fo",),
        ("pk2",),
        ("sw",),
    ]
    # Kept for the Undo, on disk.
    root = _faces_root(client)
    assert (root / "references/r1/r1.jpg").is_file()
    assert (root / "packs/f1/f1.jpg").is_file()
    # Gone already, and never a swap's or the folders' row.
    for gone in ("pk", "sw", "fo"):
        assert client.delete(f"/api/faces/packs/{gone}").status_code == 404


def test_the_history_line_says_what_went_and_its_undo_puts_it_all_back(client: TestClient) -> None:
    sign_in(client, "admin")
    _held(client)
    before = read_rows(db_path(client), "SELECT * FROM face_references ORDER BY id")
    entries = read_rows(db_path(client), "SELECT * FROM pack_entries ORDER BY id")
    faces = read_rows(db_path(client), "SELECT * FROM pack_entry_faces ORDER BY id")
    decision = client.delete("/api/faces/packs/pk").json()["decision_id"]

    (line,) = client.get("/api/ledger", params={"decisions": True}).json()["items"]
    assert [one["text"] for one in line["pieces"]] == [
        "You removed the facial fingerprints file Studio Faces"
    ]
    assert read_rows(
        db_path(client),
        "SELECT subject_id FROM workbench_decision_subjects WHERE decision_id = ? ORDER BY 1",
        (decision,),
    ) == [("p1",), ("p2",)]

    undo = client.post(f"/api/workbench/decisions/{decision}/undo")

    assert (undo.status_code, undo.json()["undone"]) == (200, True), undo.text
    assert read_rows(db_path(client), "SELECT * FROM face_references ORDER BY id") == before
    assert read_rows(db_path(client), "SELECT * FROM pack_entries ORDER BY id") == entries
    assert read_rows(db_path(client), "SELECT * FROM pack_entry_faces ORDER BY id") == faces
    assert read_rows(db_path(client), "SELECT COUNT(*) FROM undo_rows") == [(0,)]


def test_an_undo_after_the_file_was_imported_again_puts_nothing_back(client: TestClient) -> None:
    sign_in(client, "admin")
    _held(client)
    decision = client.delete("/api/faces/packs/pk").json()["decision_id"]
    write(db_path(client), [(_PACK, ("pk-again", "studio faces", "d9", 5000))])

    undo = client.post(f"/api/workbench/decisions/{decision}/undo")

    assert undo.status_code == 200, undo.text
    assert (undo.json()["undone"], undo.json()["said"]) == (False, TAKEN_IN_AGAIN)
    assert read_rows(db_path(client), "SELECT id FROM face_references WHERE id = 'r1'") == []


def test_an_undo_passes_over_a_kept_row_it_cannot_read(client: TestClient) -> None:
    sign_in(client, "admin")
    _held(client)
    before = read_rows(db_path(client), "SELECT * FROM face_references ORDER BY id")
    decision = client.delete("/api/faces/packs/pk").json()["decision_id"]
    unreadable = json.dumps({"table": "face_references", "row": None})
    write(
        db_path(client),
        [
            (
                "INSERT INTO undo_rows (receipt_id, seq, row) VALUES (?, 1000, ?)",
                (decision, unreadable),
            )
        ],
    )

    undo = client.post(f"/api/workbench/decisions/{decision}/undo")

    assert (undo.status_code, undo.json()["undone"]) == (200, True), undo.text
    assert read_rows(db_path(client), "SELECT * FROM face_references ORDER BY id") == before


def test_an_undo_with_nothing_kept_puts_nothing_back_and_blames_no_newer_file(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    _held(client)
    decision = client.delete("/api/faces/packs/pk").json()["decision_id"]
    write(db_path(client), [("DELETE FROM undo_rows WHERE receipt_id = ?", (decision,))])

    undo = client.post(f"/api/workbench/decisions/{decision}/undo")

    assert undo.status_code == 200, undo.text
    assert undo.json()["undone"] is False
    assert undo.json()["said"] != TAKEN_IN_AGAIN
    assert read_rows(db_path(client), "SELECT id FROM face_packs WHERE id = 'pk'") == []


def _worded(payload: dict[str, object]) -> Worded | None:
    records = RemovedPackRecords(None)  # type: ignore[arg-type]
    return records.worded(
        Recorded(
            id="01R",
            queue=PACK_REMOVED_QUEUE,
            payload=json.dumps(payload),
            title="",
            detail="",
            decided_at=0,
        )
    )


def test_a_removal_that_took_nothing_else_says_only_that_the_file_went() -> None:
    assert _worded({"file": "Studio Faces", "faces": 0, "waiting": 0}) == Worded(
        said=(DOER, " removed the facial fingerprints file Studio Faces")
    )
    # Without its counts there is nothing to word it from.
    assert _worded({"file": "Studio Faces", "faces": 2}) is None


def test_a_guest_can_neither_list_nor_remove_a_file(client: TestClient) -> None:
    sign_in(client, "guest")
    assert client.get("/api/faces/packs").status_code == 403
    assert client.delete("/api/faces/packs/pk").status_code == 403


async def test_the_tidy_leaves_a_picture_an_undo_holds(
    temp_db: Database, settings: Settings
) -> None:
    await temp_db.initialize_schema()
    held = settings.data_dir / "faces" / "references" / "ab" / "abc.jpg"
    held.parent.mkdir(parents=True)
    held.write_bytes(b"picture")
    loose = held.with_name("abd.jpg")
    loose.write_bytes(b"picture")
    await temp_db.execute(
        "INSERT INTO undo_rows (receipt_id, seq, row) VALUES ('d1', 0, json_object(?, ?))",
        (PICTURE, "references/ab/abc.jpg"),
    )

    assert await LeftoverFacePictures(Resources(database=temp_db, settings=settings)).run() == 1

    assert held.is_file()
    assert not loose.exists()
