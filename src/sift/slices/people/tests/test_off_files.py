# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking a person off files is one decision with the faces naming them there: one receipt, one
line, and one Undo that puts every row back as it stood."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import ledger
from sift.kernel.access import Repository
from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.attribution import FacesUnnamed
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.kernel.vocabulary import OFF_FILES_QUEUE
from sift.kernel.workbench import DOER, Named, Recorded, Reversal
from sift.slices.people import off_files, service_files
from sift.slices.people.off_files import GONE_SAID, OffFiles
from sift.slices.people.service import PeopleService
from sift.slices.people.tests.conftest import (
    Library,
    assign,
    db_path,
    make_person,
    read,
    sign_in,
    write,
)
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import World, create_user, hide
from sift.testing.writes import Writes, some_files

pytestmark = [pytest.mark.integration]

ADA = "Ada Lovelace"

#: Every table a removal writes, in an order two reads can be compared by.
_WRITTEN = {
    "asset_people": "asset_id, person_id",
    "asset_person_refusals": "asset_id, person_id",
    "face_asset_people": "asset_id, person_id",
    "face_tracks": "id",
    "face_confirmations": "id",
    "face_references": "id",
    "face_rejections": "track_id",
    "face_rejected": "id",
    "face_scans": "asset_id",
    "undo_rows": "receipt_id, seq",
}


_GIVER = {"confirmed": "person", "matched": "sift"}


def _face(
    client: TestClient, asset_id: str, person: str, *, word: str = "confirmed", claimed: bool = True
) -> str:
    """One face naming somebody, with all a confirmation leaves: its memory, picture and claim."""
    track, other = new_id(), new_id()
    rows: list[tuple[str, tuple[object, ...]]] = [
        (
            "INSERT OR IGNORE INTO face_scans (asset_id, status, depth, coverage, frames_sampled,"
            " track_count, identified_count, detector, recognizer, settings_digest, scanned_at)"
            " VALUES (?, 'all_identified', 'fast', 1.0, 1, 1, 1, 'finder', 'reader', 'abcd', 0)",
            (asset_id,),
        ),
        (
            "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
            " person_id, confidence, attribution, attributed_at, created_at, named_by)"
            " VALUES (?, ?, 0, 0, 1, 0.8, ?, 0.9, ?, 5, 0, ?)",
            # Who gave the name, as the faces' own writes record it.
            (track, asset_id, person, word, _GIVER.get(word)),
        ),
        (
            "INSERT INTO face_detections (id, track_id, timestamp_ms, box_x, box_y, box_w, box_h,"
            " score, quality, crop_path, crop_digest, embedding, created_at)"
            " VALUES (?, ?, 0, 0, 0, 64, 64, 0.9, 0.8, 'detected/a.jpg', ?, ?, 0)",
            (other, track, track, track.encode()),
        ),
        (
            "INSERT INTO face_references (id, person_id, crop_path, crop_digest, embedding, quality,"
            " origin, recognizer, track_id, asset_id, created_at)"
            " VALUES (?, ?, 'references/a.jpg', ?, ?, 0.8, 'confirmed', 'reader', ?, ?, 7)",
            (new_id(), person, track, track.encode(), track, asset_id),
        ),
    ]
    if word == "confirmed":
        rows.append(
            (
                "INSERT INTO face_confirmations (id, asset_id, person_id, embedding, recognizer,"
                " created_at) VALUES (?, ?, ?, ?, 'reader', 6)",
                (new_id(), asset_id, person, track.encode()),
            )
        )
    if claimed:
        rows += [
            (
                "INSERT OR IGNORE INTO asset_people (asset_id, person_id, decided_at)"
                " VALUES (?, ?, 4)",
                (asset_id, person),
            ),
            (
                "INSERT OR IGNORE INTO face_asset_people (asset_id, person_id, created_at)"
                " VALUES (?, ?, 4)",
                (asset_id, person),
            ),
        ]
    write(db_path(client), rows)
    return track


def _standing(client: TestClient) -> dict[str, list[dict[str, object]]]:
    """All of it over one connection, since opening the database is what a read here costs."""

    async def run() -> dict[str, list[dict[str, object]]]:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            return {
                table: [
                    dict(row)
                    for row in await database.fetch_all(
                        f"SELECT * FROM {table} ORDER BY {order}"  # noqa: S608  # nosemgrep: sift-no-string-built-sql
                    )
                ]
                for table, order in _WRITTEN.items()
            }
        finally:
            await database.close()

    return asyncio.run(run())


def _count(client: TestClient, table: str) -> int:
    return len(read(db_path(client), f"SELECT 1 FROM {table}"))  # noqa: S608


def _undo(client: TestClient, receipt: str) -> bool:
    answer = client.post(f"/api/workbench/decisions/{receipt}/undo", json={})
    assert answer.status_code == 200, answer.text
    return bool(answer.json()["undone"])


@pytest.mark.parametrize("claimed", [True, False], ids=["put on by the face", "put on by hand"])
def test_the_face_named_as_her_goes_with_the_file_and_undo_puts_everything_back(
    client: TestClient, library: Library, claimed: bool
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    track = _face(client, library.shared, ada, claimed=claimed)
    if not claimed:
        assign(client, [library.shared], [ada])
    before = _standing(client)

    done = assign(client, [library.shared], [ada], add=False).json()

    assert (done["changed"], done["faces"]) == (1, 1)
    assert client.get(f"/api/assets/{library.shared}/people").json() == []
    after = _standing(client)
    assert after["face_confirmations"] == after["face_references"] == []
    assert after["asset_people"] == after["face_asset_people"] == []
    [face] = after["face_tracks"]
    assert (face["person_id"], face["attribution"], face["confidence"]) == (None, None, None)
    # Refused, and remembered by what the face looks like, so a rescan keeps the answer.
    [refused] = after["face_rejections"]
    assert (refused["track_id"], refused["person_id"]) == (track, ada)
    [remembered] = after["face_rejected"]
    assert (remembered["embedding"], remembered["recognizer"]) == (track.encode(), "reader")
    [scan] = after["face_scans"]
    assert (scan["status"], scan["identified_count"]) == ("none_identified", 0)

    assert _undo(client, done["decision_ids"][0])

    assert _standing(client) == before


def test_the_line_names_the_person_and_the_file_once(client: TestClient, library: Library) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    _face(client, library.shared, ada)
    assign(client, [library.shared], [ada], add=False)

    told = client.get("/api/ledger").json()["items"]
    lines = [one for one in told if "removed" in "".join(piece["text"] for piece in one["pieces"])]

    [line] = lines
    assert "".join(piece["text"] for piece in line["pieces"]) == (
        "You removed Ada Lovelace from shared.mp4"
    )
    linked = {piece["kind"]: piece["id"] for piece in line["pieces"] if piece["id"]}
    assert linked == {"person": ada, "asset": library.shared}


def test_a_file_with_no_face_of_her_comes_back_as_it_was(
    client: TestClient, library: Library
) -> None:
    """A name a folder gave keeps where it came from, and another person's face is left alone."""
    sign_in(client)
    ada, bryn = make_person(client, ADA), make_person(client, "Bryn Calloway")
    _face(client, library.shared, bryn)
    write(
        db_path(client),
        [
            (
                "INSERT INTO asset_people (asset_id, person_id, source, decided_at)"
                " VALUES (?, ?, 'folder', 9)",
                (library.shared, ada),
            )
        ],
    )
    before = _standing(client)

    done = assign(client, [library.shared], [ada], add=False).json()

    assert (done["changed"], done["faces"], len(done["decision_ids"])) == (1, 0, 1)
    after = _standing(client)
    assert after["face_tracks"] == before["face_tracks"]
    assert after["face_references"] == before["face_references"]
    assert _undo(client, done["decision_ids"][0])
    assert _standing(client) == before


def _third(client: TestClient, library: Library) -> str:
    third = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename,"
                " added_at) VALUES (?, 'digest-third', 'video', 1, 'third.mp4', 0)",
                (third,),
            ),
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " first_seen_at, last_seen_at)"
                " VALUES (?, ?, ?, ?, 'clips/third.mp4', 'third.mp4', 0, 0)",
                (new_id(), third, library.root, library.folder),
            ),
        ],
    )
    return third


def test_a_selection_is_one_decision_with_only_the_faces_it_holds(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    files = [library.shared, library.private, _third(client, library)]
    _face(client, library.private, ada)
    assign(client, files, [ada])
    before = _standing(client)

    done = assign(client, files, [ada], add=False).json()

    assert (done["changed"], done["faces"], done["only"]) == (3, 1, None)
    [receipt] = done["decision_ids"]
    [row] = read(db_path(client), "SELECT title FROM workbench_decisions WHERE id = ?", (receipt,))
    assert row["title"] == "You removed Ada Lovelace from 3 files"
    assert _count(client, "asset_people") == 0
    assert _undo(client, receipt)
    assert _standing(client) == before


def test_a_name_remembered_with_no_face_left_goes_with_a_receipt_and_comes_back(
    client: TestClient, library: Library
) -> None:
    """What a scan that found no face leaves: the name remembered for her, and nothing else."""
    sign_in(client)
    ada = make_person(client, ADA)
    _face(client, library.shared, ada)
    write(
        db_path(client),
        [
            ("DELETE FROM face_tracks", ()),
            ("DELETE FROM asset_people", ()),
            ("DELETE FROM face_asset_people", ()),
        ],
    )
    before = _standing(client)
    assert len(before["face_confirmations"]) == 1

    done = assign(client, [library.shared], [ada], add=False).json()

    assert done["changed"] == 1
    assert _standing(client)["face_confirmations"] == []
    assert _undo(client, done["decision_ids"][0])
    assert _standing(client)["face_confirmations"] == before["face_confirmations"]


def test_taking_off_somebody_who_is_on_none_of_them_writes_no_receipt(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)

    done = assign(client, [library.shared], [ada], add=False).json()

    assert (done["changed"], done["decision_ids"]) == (0, [])


def test_the_card_counts_her_faces_for_an_admin_and_never_for_a_guest(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    ada, bryn = make_person(client, ADA), make_person(client, "Bryn Calloway")
    _face(client, library.shared, ada)
    _face(client, library.shared, ada, word="matched")
    _face(client, library.shared, bryn, word="suggested", claimed=False)
    assign(client, [library.shared], [bryn])

    def faces() -> dict[str, int]:
        cards = client.get(f"/api/assets/{library.shared}/people").json()
        return {card["id"]: card["named_faces"] for card in cards}

    # A question is not a name, so it is not counted.
    assert faces() == {ada: 2, bryn: 0}
    guest = sign_in(client, "guest")
    write(
        db_path(client),
        [
            (
                "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect,"
                " created_at) VALUES (?, 'item', ?, ?, 'share', 0)",
                (new_id(), library.shared, guest),
            )
        ],
    )
    assert set(faces().values()) <= {0}


def test_a_guest_can_neither_take_her_off_nor_undo_it(client: TestClient, library: Library) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    _face(client, library.shared, ada)
    before = _standing(client)

    sign_in(client, "guest")
    assert assign(client, [library.shared], [ada], add=False).status_code == 403
    assert _standing(client) == before

    sign_in(client, who="two")
    [receipt] = assign(client, [library.shared], [ada], add=False).json()["decision_ids"]
    gone = _standing(client)
    sign_in(client, "guest")
    assert client.post(f"/api/workbench/decisions/{receipt}/undo", json={}).status_code == 403
    assert _standing(client) == gone


def test_a_face_answered_since_keeps_that_answer(client: TestClient, library: Library) -> None:
    sign_in(client)
    ada, bryn = make_person(client, ADA), make_person(client, "Bryn Calloway")
    track = _face(client, library.shared, ada, claimed=False)
    assign(client, [library.shared], [ada])
    [receipt] = assign(client, [library.shared], [ada], add=False).json()["decision_ids"]
    write(
        db_path(client),
        [
            (
                "UPDATE face_tracks SET person_id = ?, attribution = 'confirmed' WHERE id = ?",
                (bryn, track),
            )
        ],
    )

    assert _undo(client, receipt)

    [face] = _standing(client)["face_tracks"]
    assert face["person_id"] == bryn
    assert _count(client, "face_references") == 0
    on = {str(row["person_id"]) for row in _standing(client)["asset_people"]}
    assert ada in on


def test_an_older_undo_leaves_a_newer_removal_standing(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    _face(client, library.shared, ada)
    [older] = assign(client, [library.shared], [ada], add=False).json()["decision_ids"]
    write(db_path(client), [("UPDATE asset_person_refusals SET refused_at = refused_at + 60", ())])
    before = _standing(client)

    assert not _undo(client, older)

    assert _standing(client) == before


# --- the service itself, for what no route reaches ------------------------------------------------


class _NoFaces:
    """A file's faces where there are none, counting what is asked after the write."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def named_in(self, asset_id: str) -> dict[str, int]:
        return {}

    async def unname_on(self, *_: object) -> FacesUnnamed:
        return FacesUnnamed()

    async def name_again_on(self, *_: object, **__: object) -> tuple[int, int]:
        return 0, 0

    async def settled(self, asset_ids: object) -> None:
        self.calls.append("settled")

    async def pictures_back(self, person_id: str, starters: object) -> None:
        self.calls.append("pictures")


class _Told:
    def __init__(self) -> None:
        self.files: list[str] = []

    async def __call__(self, files: object) -> None:
        assert isinstance(files, list)
        self.files += files


async def _built(
    temp_db: Database, access: Repository, told: _Told
) -> tuple[OffFiles, WorkbenchStore, Viewer, str]:
    admin = await create_user(temp_db, Role.ADMIN)
    person = await PeopleService(temp_db, access).create_person(admin, ADA, notes=None)
    ledger = WorkbenchStore(temp_db)
    off = OffFiles(temp_db, access, faces=_NoFaces(), recorder=ledger, touched=told)
    return off, ledger, admin, person.id


async def test_a_run_cut_between_pages_leaves_what_it_took_on_its_receipt(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_files, "PAGE_FIRST", 2)
    monkeypatch.setattr(service_files, "PAGE_MOST", 2)
    monkeypatch.setattr(service_files, "PRESS_HOLD_TARGET_MS", 60_000)
    told = _Told()
    off, ledger, admin, ada = await _built(temp_db, access, told)
    files = await some_files(temp_db, 7)
    # She is on none of the first page, whose refusals the receipt of the next still carries.
    await PeopleService(temp_db, access).assign(files[2:], [ada], actor=Actor.user(admin.id))
    writes = Writes(temp_db, monkeypatch)
    writes.fail_at = 3

    with pytest.raises(RuntimeError):
        await off.take_off(admin, ada, ADA, files)

    writes.fail_at = 0
    assert told.files == files[2:4]
    [line], _total = await ledger.recent(limit=1, offset=0)
    assert (line.queue, line.title) == (OFF_FILES_QUEUE, "You removed Ada Lovelace from 2 files")
    assert await off.reverse(admin, line.id, line.payload) is True
    assert await temp_db.fetch_all("SELECT 1 FROM asset_person_refusals") == []

    whole = await off.take_off(admin, ada, ADA, files)
    assert len(whole.files) == 5
    kept = await temp_db.fetch_all(
        "SELECT 1 FROM undo_rows WHERE receipt_id = ?", (whole.decision_id,)
    )
    assert len(kept) == 7 + 5
    receipt = await ledger.decision(whole.decision_id)
    assert receipt is not None and receipt.title == "You removed Ada Lovelace from 5 files"
    assert await off.reverse(admin, receipt.id, receipt.payload) is True
    on = await temp_db.fetch_all("SELECT asset_id FROM asset_people")
    assert {str(row["asset_id"]) for row in on} == set(files[2:])


async def test_a_receipt_taken_back_while_the_press_runs_is_left_and_another_begun(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def taken_back_first(connection: Connection, receipt: str, **more: Any) -> bool:
        await connection.execute(
            "UPDATE workbench_decisions SET reversed_at = 1 WHERE id = ?", (receipt,)
        )
        return await ledger.extend_receipt(connection, receipt, **more)

    monkeypatch.setattr(service_files, "PAGE_FIRST", 2)
    monkeypatch.setattr(service_files, "PAGE_MOST", 2)
    monkeypatch.setattr(off_files, "extend_receipt", taken_back_first)
    off, receipts, admin, ada = await _built(temp_db, access, _Told())
    files = await some_files(temp_db, 4)
    await PeopleService(temp_db, access).assign(files, [ada], actor=Actor.user(admin.id))

    done = await off.take_off(admin, ada, ADA, files)

    assert done.files == files
    last = await receipts.decision(done.decision_id)
    assert last is not None and last.title == "You removed Ada Lovelace from 2 files"
    begun = await temp_db.fetch_all("SELECT DISTINCT receipt_id FROM undo_rows")
    assert len(begun) == 2


async def test_an_undo_after_the_person_was_deleted_says_why_nothing_goes_back(
    temp_db: Database, access: Repository
) -> None:
    off, ledger, admin, ada = await _built(temp_db, access, _Told())
    [file] = await some_files(temp_db, 1)
    await PeopleService(temp_db, access).assign([file], [ada], actor=Actor.user(admin.id))
    done = await off.take_off(admin, ada, ADA, [file])
    receipt = await ledger.decision(done.decision_id)
    assert receipt is not None
    async with temp_db.write() as connection:
        await connection.execute("DELETE FROM people WHERE id = ?", (ada,))

    answered = await off.reverse(admin, receipt.id, receipt.payload)

    assert answered == Reversal(put_back=0, of=1, said=GONE_SAID)
    assert await temp_db.fetch_all("SELECT 1 FROM asset_people") == []


async def test_an_undo_while_the_person_is_in_a_locked_hidden_moves_nothing_and_says_nothing(
    temp_db: Database, access: Repository
) -> None:
    told = _Told()
    off, ledger, admin, ada = await _built(temp_db, access, told)
    [file] = await some_files(temp_db, 1)
    await PeopleService(temp_db, access).assign([file], [ada], actor=Actor.user(admin.id))
    done = await off.take_off(admin, ada, ADA, [file])
    receipt = await ledger.decision(done.decision_id)
    assert receipt is not None
    await hide(temp_db, "person", ada, admin.id)
    told.files.clear()

    # A bare no: a sentence here would tell of somebody the reader is not shown.
    assert await off.reverse(admin, receipt.id, receipt.payload) is False
    assert await temp_db.fetch_all("SELECT 1 FROM asset_people") == []
    assert told.files == []

    # Nothing was used up: with Hidden open the same undo puts her back.
    opened = replace(admin, show_hidden=True)
    assert await off.reverse(opened, receipt.id, receipt.payload) is True
    [row] = await temp_db.fetch_all("SELECT asset_id FROM asset_people")
    assert row["asset_id"] == file


async def test_a_file_in_hidden_is_counted_and_never_named(
    temp_db: Database, access: Repository, world: World
) -> None:
    off, ledger, admin, ada = await _built(temp_db, access, _Told())
    await PeopleService(temp_db, access).assign([world.solo], [ada], actor=Actor.user(admin.id))

    done = await off.take_off(admin, ada, ADA, [world.solo], unnamed=(world.solo,))

    receipt = await ledger.decision(done.decision_id)
    assert receipt is not None and receipt.title == "You removed Ada Lovelace from 1 file"

    await off.reverse(admin, receipt.id, receipt.payload)
    shown = await off.take_off(admin, ada, ADA, [world.solo])
    receipt = await ledger.decision(shown.decision_id)
    assert receipt is not None and not receipt.title.endswith("1 file")


async def test_an_earlier_removal_is_remembered_from_when_it_was(
    temp_db: Database, access: Repository
) -> None:
    off, ledger, admin, ada = await _built(temp_db, access, _Told())
    [file] = await some_files(temp_db, 1)
    await PeopleService(temp_db, access).assign([file], [ada], actor=Actor.user(admin.id))
    await temp_db.execute(
        "INSERT INTO asset_person_refusals (asset_id, person_id, refused_at) VALUES (?, ?, 33)",
        (file, ada),
    )
    done = await off.take_off(admin, ada, ADA, [file])
    receipt = await ledger.decision(done.decision_id)
    assert receipt is not None

    assert await off.reverse(admin, receipt.id, receipt.payload) is True

    [row] = await temp_db.fetch_all("SELECT refused_at FROM asset_person_refusals")
    assert row["refused_at"] == 33


async def test_undo_passes_over_a_file_that_has_gone(temp_db: Database, access: Repository) -> None:
    off, ledger, admin, ada = await _built(temp_db, access, _Told())
    files = await some_files(temp_db, 2)
    await PeopleService(temp_db, access).assign(files, [ada], actor=Actor.user(admin.id))
    done = await off.take_off(admin, ada, ADA, files)
    await temp_db.execute("DELETE FROM assets WHERE id = ?", (files[0],))
    receipt = await ledger.decision(done.decision_id)
    assert receipt is not None

    assert await off.reverse(admin, receipt.id, receipt.payload) is True

    on = await temp_db.fetch_all("SELECT asset_id FROM asset_people")
    assert [row["asset_id"] for row in on] == files[1:]


async def test_undo_with_nobody_to_put_back_moves_nothing(
    temp_db: Database, access: Repository
) -> None:
    told = _Told()
    off, _ledger, admin, ada = await _built(temp_db, access, told)

    gone = await off.reverse(admin, new_id(), json.dumps({"person_id": new_id()}))
    assert gone == Reversal(put_back=0, of=1, said=GONE_SAID)
    assert await off.reverse(admin, new_id(), json.dumps({"person_id": ada})) is False
    assert told.files == []


async def test_a_decision_draws_the_files_its_reader_may_see(
    temp_db: Database, access: Repository, world: World
) -> None:
    off, _ledger, admin, _ada = await _built(temp_db, access, _Told())

    drawn = await off.pictures_of(admin, json.dumps({"files": [world.solo, new_id()]}))

    assert [(one.id, one.href) for one in drawn] == [(world.solo, f"/asset/{world.solo}")]


def _recorded(subjects: tuple[object, ...], faces: int = 0) -> Recorded:
    return Recorded(
        id="r",
        queue=OFF_FILES_QUEUE,
        payload=json.dumps({"faces_answered": [{}] * faces} if faces else {}),
        title="",
        detail="",
        decided_at=0,
        subjects=subjects,  # type: ignore[arg-type]
    )


@pytest.mark.parametrize(
    ("files", "faces", "where", "more"),
    [
        (1, 0, None, ("Undo puts ", " on the file again. ")),
        (1, 1, None, ("The name was also cleared from 1 face in the file. Undo puts ", " on the file and on the face again. ")),
        (3, 2, "3 files", ("The name was also cleared from 2 faces in the files. Undo puts ", " on the files and on the faces again. ")),
    ],
)  # fmt: skip
async def test_the_line_and_what_undo_does_agree_with_the_count(
    temp_db: Database,
    access: Repository,
    files: int,
    faces: int,
    where: str | None,
    more: tuple[str, str],
) -> None:
    from sift.kernel.vocabulary import Subject

    off, *_ = await _built(temp_db, access, _Told())
    her = Subject(kind="person", id="p", name=ADA)
    held = tuple(Subject(kind="asset", id=f"a{at}", name=f"{at}.mp4") for at in range(files))

    said = off.worded(_recorded((her, *held), faces))

    ada = Named(kind="person", id="p", recorded=ADA)
    place = where or Named(kind="asset", id="a0", recorded="0.mp4")
    assert said is not None
    assert said.said == (DOER, " removed ", ada, " from ", place)
    assert said.more == (
        more[0],
        ada,
        more[1] + "No files are changed or deleted.",
    )
    assert off.worded(_recorded(held)) is None
    assert off.worded(_recorded((her,))) is None


def test_her_file_is_never_moved(client: TestClient, library: Library) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    _face(client, library.shared, ada)
    kept: Path = library.path_of("shared")
    before = kept.read_bytes()

    assign(client, [library.shared], [ada], add=False)

    assert kept.read_bytes() == before
