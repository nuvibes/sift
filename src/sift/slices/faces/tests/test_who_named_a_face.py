# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who gave each name: Sift, or a person, whichever door the name came through."""

from __future__ import annotations

import json

import pytest

# For its side effect: registering the table the receipts are written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Role, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.db import Connection, Database
from sift.slices.faces import schema as faces_schema
from sift.slices.faces.evidence import FaceEvidence
from sift.slices.faces.frames import Frame
from sift.slices.faces.models import Attribution, NamedBy
from sift.slices.faces.names_on_files import NamesOnFiles
from sift.slices.faces.queue import IdentifiedRecords, _givers, _named_before
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests import test_service
from sift.slices.faces.tests.conftest import (
    FakeDetector,
    FakeRecognizer,
    make_person,
    person_vector,
)
from sift.slices.faces.tests.test_clear_groups import known
from sift.slices.faces.tests.test_groups_may_be import group, toward
from sift.slices.faces.tests.test_packs import a_pack
from sift.slices.faces.tests.test_people_from_files import _faces
from sift.slices.faces.tests.test_schema_baseline import _parents
from sift.slices.faces.tests.test_service import Scripted, install_reader
from sift.slices.faces.tests.test_service_review import _one_face_named_by_a_scan
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration

clip = test_service.clip
library = test_service.library

SIFT, PERSON = NamedBy.SIFT, NamedBy.PERSON
CONFIRMED, MATCHED, SUGGESTED = Attribution.CONFIRMED, Attribution.MATCHED, Attribution.SUGGESTED


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, Role.ADMIN)


@pytest.fixture
def written(service: FaceService, temp_db: Database) -> WorkbenchStore:
    record = WorkbenchStore(temp_db)
    service._recorder = record
    return record


async def _stands(store: Store, track: str) -> tuple[Attribution | None, NamedBy | None]:
    found = await store.track(track)
    assert found is not None
    return found.attribution, found.named_by


async def _undo_newest(service: FaceService, written: WorkbenchStore, admin: Viewer) -> None:
    (receipt,), _total = await written.recent(limit=1, offset=0)
    assert await written.mark_reversed(receipt.id)
    assert await IdentifiedRecords(service).reverse(admin, receipt.id, receipt.payload)


async def test_a_scan_a_rematch_and_a_clear_group_are_sifts(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
    settings: Settings,
) -> None:
    await _one_face_named_by_a_scan(service, store, clip, detector, recognizer, person)
    (scanned,) = await store.tracks_of(clip.asset.id)
    assert await _stands(store, scanned.id) == (MATCHED, SIFT)

    ada = await make_person(temp_db, "Wren Halloway")
    await known(store, service, ada, on=3)
    _pile, clear = await group(temp_db, store, service, clip.asset.id, toward(a3=0.8), 3, settings)
    assert await service.name_clear_groups() == 3
    assert [await _stands(store, one) for one in clear] == [(MATCHED, NamedBy.GROUP)] * 3

    _pile, [alone] = await group(
        temp_db, store, service, clip.asset.id, toward(a3=0.9), 1, settings
    )
    assert await service.rematch() >= 1
    assert await _stands(store, alone) == (MATCHED, SIFT)


async def test_a_group_somebody_named_is_theirs_whole_and_an_undo_gives_a_face_its_giver_back(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    settings: Settings,
    admin: Viewer,
    written: WorkbenchStore,
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)
    await known(store, service, ada)

    # The may-be card's Yes: one face pressed, the rest of the group with it.
    assert (await service.confirm_groups(admin, ada, [pile], faces[:1])).changed == 3
    assert await _stands(store, faces[0]) == (CONFIRMED, PERSON)
    assert [await _stands(store, one) for one in faces[1:]] == [(MATCHED, PERSON)] * 2

    await service.confirm_matches(admin, ada, only=[faces[1]])
    assert await _stands(store, faces[1]) == (CONFIRMED, PERSON)
    await _undo_newest(service, written, admin)
    assert await _stands(store, faces[1]) == (MATCHED, PERSON)

    await service.refuse_face(admin, faces[2], ada)
    assert await _stands(store, faces[2]) == (None, None)
    await _undo_newest(service, written, admin)
    assert await _stands(store, faces[2]) == (MATCHED, PERSON)


async def test_a_question_has_no_giver_until_a_yes(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    settings: Settings,
    admin: Viewer,
    written: WorkbenchStore,
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    await known(store, service, ada, many=1)
    _pile, [face] = await group(temp_db, store, service, clip.asset.id, toward(a0=0.5), 1, settings)
    assert await service.rematch() == 1
    assert await _stands(store, face) == (SUGGESTED, None)

    assert (await service.confirm_look_alikes(admin, ada)).changed == 1
    assert await _stands(store, face) == (CONFIRMED, PERSON)
    await _undo_newest(service, written, admin)
    assert await _stands(store, face) == (SUGGESTED, None)


@pytest.mark.parametrize("pressed", [False, True])
async def test_a_fingerprint_a_pass_placed_is_sifts_and_one_somebody_placed_is_theirs(
    service: FaceService, store: Store, clip: Ingested, admin: Viewer, pressed: bool
) -> None:
    await service.import_pack(a_pack(people=["Orla Tennant"]))
    (face,) = await _faces(store, clip.asset.id, [person_vector(0)])
    if pressed:
        (entry,) = await store.unclaimed_entries()
        assert await service.make_person_from_entry(str(entry["id"]), by=admin.id)
    else:
        assert (await service.recognize_from_fingerprints()).made == ["Orla Tennant"]

    assert await _stands(store, face) == (MATCHED, PERSON if pressed else SIFT)


async def test_a_folders_answer_is_a_persons(
    service: FaceService, store: Store, temp_db: Database, clip: Ingested, settings: Settings
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 2, settings)
    evidence = FaceEvidence(
        temp_db,
        preferences=None,
        store=store,
        teacher=service,
        queue=None,  # type: ignore[arg-type]
    )
    async with temp_db.write() as connection:
        assert await evidence.name_group(connection, pile, ada) == 2
    assert [await _stands(store, one) for one in faces] == [(CONFIRMED, PERSON)] * 2
    async with temp_db.write() as connection:
        await evidence.unname_faces(connection, faces)
    assert [await _stands(store, one) for one in faces] == [(None, None)] * 2


async def test_a_name_taken_off_a_file_comes_back_with_its_giver(
    service: FaceService, store: Store, temp_db: Database, clip: Ingested, settings: Settings
) -> None:
    """A record from before the giver was kept says a match was Sift's and a confirmation theirs."""
    ada = await make_person(temp_db, "Ada Lovelace")
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)
    await service.name_with_their_group(faces[:1], ada)
    names = NamesOnFiles(store, queue=None)  # type: ignore[arg-type]
    async with temp_db.write() as connection:
        gone = await names.unname_on(connection, ada, [clip.asset.id])
    assert [await _stands(store, one) for one in faces] == [(None, None)] * 3
    for one in gone.kept:
        if one["table"] == "face_tracks" and one["face"] == faces[2]:
            one["row"].pop("named_by")  # type: ignore[attr-defined]
    async with temp_db.write() as connection:
        await names.name_again_on(connection, ada, gone.kept, claiming=[])

    assert [await _stands(store, one) for one in faces] == [
        (CONFIRMED, PERSON),
        (MATCHED, PERSON),
        (MATCHED, SIFT),
    ]


async def test_a_rescan_that_recognizes_the_face_again_keeps_who_named_it(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    person: str,
) -> None:
    frame = await _one_face_named_by_a_scan(service, store, clip, detector, recognizer, person)
    for giver in (SIFT, PERSON):
        await temp_db.execute("UPDATE face_tracks SET named_by = ?", (giver.value,))
        await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
        await service.scan(clip.asset.id, again=True)
        (now,) = await store.tracks_of(clip.asset.id)
        assert (now.person_id, now.attribution, now.named_by) == (person, MATCHED, giver)


def test_a_receipt_from_before_the_giver_was_kept_still_reads() -> None:
    assert _givers(None) == {}
    assert _givers({"a": "person", "b": ["sift"], "c": None}) == {"a": PERSON}
    held = {
        "a": ["p", "matched", 0.7],
        "b": ["p", "matched", 0.7, 5],
        "c": ["p", "matched", 0.7, 5, "person"],
        "d": ["p", "matched", 0.7, None, None],
    }
    ((person_id, _sures, _states, times, givers),) = _named_before(held)
    assert (person_id, times) == ("p", {"b": 5, "c": 5, "d": None})
    assert givers == {"c": PERSON}


# --- a library from before the word was kept -----------------------------------------------------

_RECORD = (
    "CREATE TABLE workbench_decisions (id TEXT PRIMARY KEY, queue TEXT, user_id TEXT,"
    " payload TEXT, reversed_at INTEGER)",
    "CREATE TABLE workbench_decision_subjects (decision_id TEXT, kind TEXT, subject_id TEXT)",
)


async def _the_two(connection: Connection) -> None:
    await connection.execute("INSERT INTO people (id) VALUES ('p')")
    await connection.execute("INSERT INTO assets (id) VALUES ('a')")


async def _named(connection: Connection, track: str, how: str | None) -> None:
    await connection.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, person_id,"
        " attribution, created_at) VALUES (?, 'a', 0, 0, 1, 1.0, ?, ?, 0)",
        (track, None if how is None else "p", how),
    )


async def _receipt(
    connection: Connection,
    receipt: str,
    payload: str,
    *,
    queue: str = "identified",
    user: str | None = "u",
    about: str = "p",
    undone: int | None = None,
) -> None:
    await connection.execute(
        "INSERT INTO workbench_decisions VALUES (?, ?, ?, ?, ?)",
        (receipt, queue, user, payload, undone),
    )
    await connection.execute(
        "INSERT INTO workbench_decision_subjects VALUES (?, 'person', ?)", (receipt, about)
    )


def _group_named(*faces: str) -> str:
    return json.dumps({"act": "named-groups", "person_id": "merged-away", "matched": list(faces)})


async def test_a_library_before_54_says_who_gave_the_names_it_holds(temp_db: Database) -> None:
    """A confirmation is a person's. A match is a person's where a standing receipt says somebody
    named its group or placed its fingerprint, and Sift's otherwise."""
    async with temp_db.write() as connection:
        await _parents(connection)
        await _the_two(connection)
        await faces_schema.initialize(connection, on_disk=0)
        await connection.execute("ALTER TABLE face_tracks DROP COLUMN named_by")
        for statement in _RECORD:
            await connection.execute(statement)
        states = {
            "confirmed": "confirmed",
            "asked": "suggested",
            "nobody": None,
            **dict.fromkeys(
                ("passed", "grouped", "found-again", "undone", "hers-not", "placed", "by-a-pass"),
                "matched",
            ),
        }
        for track, how in states.items():
            await _named(connection, track, how)
        await connection.execute(
            "INSERT INTO face_successors VALUES ('before', 'found-again', 'a', 0)"
        )
        await _receipt(connection, "r1", _group_named("grouped", "before", "asked"))
        await _receipt(connection, "r2", _group_named("undone"), undone=1)
        await _receipt(connection, "r3", _group_named("hers-not"), about="q")
        await _receipt(connection, "r4", "not json")
        await _receipt(connection, "r5", json.dumps({"act": "agreed", "matched": ["passed"]}))
        for receipt, face, user in (("f1", "placed", "u"), ("f2", "by-a-pass", None)):
            payload = json.dumps({"named": [{"track": face}, "odd"]})
            await _receipt(connection, receipt, payload, queue="fingerprints", user=user)

        await faces_schema.initialize(connection, on_disk=53)
        await faces_schema.initialize(connection, on_disk=53)

        rows = await connection.execute_fetchall("SELECT id, named_by FROM face_tracks")
        with pytest.raises(Exception, match="CHECK"):
            await connection.execute("UPDATE face_tracks SET named_by = 'somebody'")
    assert {str(row[0]): row[1] for row in rows} == {
        "asked": None,
        "nobody": None,
        **dict.fromkeys(("confirmed", "grouped", "found-again", "placed"), "person"),
        **dict.fromkeys(("passed", "undone", "hers-not", "by-a-pass"), "sift"),
    }


async def test_a_library_with_no_record_takes_the_step(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _parents(connection)
        await _the_two(connection)
        await faces_schema.initialize(connection, on_disk=0)
        await connection.execute("ALTER TABLE face_tracks DROP COLUMN named_by")
        await _named(connection, "passed", "matched")
        await faces_schema.initialize(connection, on_disk=53)
        rows = await connection.execute_fetchall("SELECT named_by FROM face_tracks")
    assert [row[0] for row in rows] == ["sift"]
