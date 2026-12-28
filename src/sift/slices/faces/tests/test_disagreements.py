# SPDX-License-Identifier: AGPL-3.0-or-later
"""A No over files a pass filed for somebody, with the receipt that puts every file back as it was,
the Undo of a naming that took another name off, and the People known from starter pictures alone."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import sift.slices.stash_boxes.schema
import sift.slices.suggestions.schema
import sift.slices.workbench.schema  # noqa: F401 (the receipts' table, for the No's receipt)
from sift.kernel.access import Repository, Role, Viewer, refused_for
from sift.kernel.db import IN_MARKS_MOST, Connection, Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.kernel.vocabulary import DISAGREEMENTS_QUEUE
from sift.slices.faces import recognize, service_identified, store_removals
from sift.slices.faces.models import Attribution, NamedBy, StartersShow
from sift.slices.faces.queue import DisagreementsRecords, IdentifiedRecords
from sift.slices.faces.service import FaceService
from sift.slices.faces.service_disagreements import (
    filed_rows,
)
from sift.slices.faces.store import FiledOff, Store
from sift.slices.faces.tests import test_routes as routes
from sift.slices.faces.tests.conftest import RecordingReindexer, person_vector
from sift.slices.faces.tests.test_routes import (
    Scene,
    db_path,
    sign_in,
    turn_on,
    write,
)
from sift.slices.faces.weights import pairing
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user, hide
from sift.testing.writes import Writes, count_of, pages, some_files

pytestmark = pytest.mark.integration

app = routes.app
client = routes.client
scene = routes.scene

ROOT = "01HX00000000000000000ROOT9"
FOLDER = "01HX0000000000000000FLDR9"
WREN = "01HX000000000000000WREN01"
RASHA = "01HX00000000000000RASHA01"


@pytest.fixture
async def admin(temp_db: Database, access: Repository) -> Viewer:
    return await create_user(temp_db, Role.ADMIN)


@pytest.fixture
async def library(temp_db: Database, service: FaceService) -> Database:
    """One folder everybody's files sit in, and the two people the rows are about, each with one
    picture of her own the recognizer can compare with."""
    recognizer = (await service.configuration()).recognizer
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'Media', ?, 0)",
        (ROOT, "/library/media"),
    )
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) "
        "VALUES (?, ?, NULL, '', 'Media')",
        (FOLDER, ROOT),
    )
    for index, (person_id, name) in enumerate(((WREN, "Wren Halloway"), (RASHA, "Rasha Emberlin"))):
        await temp_db.execute(
            "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (person_id, name)
        )
        await temp_db.execute(
            "INSERT INTO face_references "
            "(id, person_id, crop_path, crop_digest, embedding, quality, origin, recognizer, "
            "created_at) VALUES (?, ?, 'crop.jpg', ?, ?, 1.0, 'confirmed', ?, 0)",
            (new_id(), person_id, f"ref-{index}", recognize.pack(person_vector(index)), recognizer),
        )
    return temp_db


async def _filed(
    temp_db: Database,
    service: FaceService,
    person_id: str,
    vector: tuple[float, ...] | None,
    *,
    source: str = "folder",
) -> tuple[str, str]:
    """A file a pass filed under her, with one face described by `vector`. For one of this file's
    two people the face is Sift's name for the other one, since a disagreement is a face named as
    somebody else; for anybody else (another file's fixture borrowing this helper) the face is
    nobody's, which is what a stash-box's question is about."""
    other = {WREN: RASHA, RASHA: WREN}.get(person_id)
    recognizer = (await service.configuration()).recognizer
    asset, track = new_id(), new_id()
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'image', 0)",
        (asset, f"digest-{asset}"),
    )
    await temp_db.execute(
        "INSERT INTO asset_locations "
        "(id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at) "
        "VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
        (f"loc-{asset}", asset, ROOT, FOLDER, f"{asset}.jpg", f"{asset}.jpg"),
    )
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id, source, decided_at) VALUES (?, ?, ?, 7)",
        (asset, person_id, source),
    )
    await temp_db.execute(
        "INSERT INTO face_scans (asset_id, status, depth, coverage, frames_sampled, track_count, "
        "identified_count, detector, recognizer, settings_digest, scanned_at) "
        "VALUES (?, 'none_identified', 'fast', 1.0, 1, 1, 0, 'det', ?, 'digest', 0)",
        (asset, recognizer),
    )
    await temp_db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, "
        "pile_id, person_id, confidence, attribution, created_at) "
        "VALUES (?, ?, 0, 0, 1, 1.0, NULL, ?, ?, ?, 0)",
        (track, asset, other, None if other is None else 0.8, None if other is None else "matched"),
    )
    if vector is not None:
        await temp_db.execute(
            "INSERT INTO face_detections (id, track_id, timestamp_ms, box_x, box_y, box_w, "
            "box_h, score, quality, crop_path, crop_digest, embedding, created_at) "
            "VALUES (?, ?, 0, 0, 0, 100, 100, 0.9, 0.9, 'c.jpg', ?, ?, 0)",
            (new_id(), track, f"crop-{track}", recognize.pack(vector)),
        )
    return asset, track


async def _named_instead(
    library: Database, service: FaceService, store: Store, viewer: Viewer, track: str
) -> tuple[str, dict[str, Any]]:
    """The face named Wren over the name it had, and the receipt that holds the name before."""
    service._recorder = WorkbenchStore(library)
    was = (await store.tracks([track]))[track]
    assert was.person_id is not None and was.attribution is not None
    await service.reject(track, was.person_id)
    run = await service.confirm_answered([track], WREN, viewer=viewer)
    receipt = await library.fetch_one(
        "SELECT payload FROM workbench_decisions WHERE id = ?", (run.decision_id,)
    )
    assert receipt is not None
    held = [was.person_id, was.attribution.value, was.confidence, was.attributed_at, was.named_by]
    return run.decision_id, {**json.loads(receipt["payload"]), "named_before": {track: held}}


async def test_a_no_takes_her_off_and_its_undo_puts_each_row_back_as_it_was(
    library: Database, service: FaceService, store: Store, admin: Viewer
) -> None:
    """The No writes its own receipt, and the queue's Undo restores the filing whole: the same
    word for where it came from, the same moment, and no refusal left behind."""
    written = WorkbenchStore(library)
    service._recorder = written
    first, _ = await _filed(library, service, WREN, None)
    second, _ = await _filed(library, service, WREN, None)
    other, _ = await _filed(library, service, RASHA, None)

    run = await service.take_off_showing_others(admin, WREN, [first, second])

    assert run.changed == 2
    assert run.decision_id
    left = await library.fetch_all("SELECT asset_id FROM asset_people ORDER BY asset_id")
    assert [row["asset_id"] for row in left] == [other]
    refused = await library.fetch_all(
        "SELECT asset_id FROM asset_person_refusals WHERE person_id = ?", (WREN,)
    )
    assert {row["asset_id"] for row in refused} == {first, second}

    receipt = await library.fetch_one(
        "SELECT queue, payload FROM workbench_decisions WHERE id = ?", (run.decision_id,)
    )
    assert receipt is not None
    assert receipt["queue"] == DISAGREEMENTS_QUEUE
    assert await DisagreementsRecords(service).reverse(admin, run.decision_id, receipt["payload"])

    back = await library.fetch_all(
        "SELECT asset_id, source, decided_at FROM asset_people WHERE person_id = ? "
        "ORDER BY asset_id",
        (WREN,),
    )
    assert [(row["asset_id"], row["source"], row["decided_at"]) for row in back] == sorted(
        [(first, "folder", 7), (second, "folder", 7)]
    )
    assert (
        await library.fetch_all(
            "SELECT asset_id FROM asset_person_refusals WHERE person_id = ?", (WREN,)
        )
        == []
    )
    assert not await DisagreementsRecords(service).reverse(admin, run.decision_id, "not json")


async def test_a_no_and_its_undo_leave_the_stash_box_on_the_filing(
    library: Database, service: FaceService, admin: Viewer
) -> None:
    """The box a filing names is part of the row the Undo puts back, so the file's History
    still says which box added her once the No is taken back."""
    service._recorder = WorkbenchStore(library)
    asset, _ = await _filed(library, service, WREN, None, source="stash_box")
    await library.execute(
        "UPDATE asset_people SET box_id = 'box-north' WHERE asset_id = ? AND person_id = ?",
        (asset, WREN),
    )

    run = await service.take_off_showing_others(admin, WREN, [asset])
    receipt = await library.fetch_one(
        "SELECT payload FROM workbench_decisions WHERE id = ?", (run.decision_id,)
    )
    assert receipt is not None
    assert await DisagreementsRecords(service).reverse(admin, run.decision_id, receipt["payload"])

    back = await library.fetch_one(
        "SELECT source, decided_at, box_id FROM asset_people WHERE asset_id = ? AND person_id = ?",
        (asset, WREN),
    )
    assert back is not None
    assert (back["source"], back["decided_at"], back["box_id"]) == ("stash_box", 7, "box-north")


async def test_the_undo_of_a_yes_names_the_face_as_who_it_was_named_before(
    library: Database, service: FaceService, store: Store, admin: Viewer
) -> None:
    """A Yes takes the other name off the face, refused, to give it hers; its Undo takes hers off
    and puts the other name back as it was, the refusal forgotten."""
    _asset, track = await _filed(library, service, WREN, None)
    async with library.write() as connection:
        await connection.execute("UPDATE face_tracks SET attributed_at = 1000, named_by = 'person'")
    before = (await store.tracks([track]))[track]
    assert before.attributed_at == 1000

    decision, payload = await _named_instead(library, service, store, admin, track)
    named = (await store.tracks([track]))[track]
    assert (named.person_id, named.attribution) == (WREN, Attribution.CONFIRMED)

    assert await IdentifiedRecords(service).reverse(admin, decision, json.dumps(payload))

    back = (await store.tracks([track]))[track]
    assert (back.person_id, back.attribution) == (RASHA, Attribution.MATCHED)
    assert back.confidence == 0.8
    assert (back.attributed_at, back.named_by) == (before.attributed_at, NamedBy.PERSON)
    assert await store.rejections() == {}


async def test_an_undo_puts_back_the_names_it_can_read_and_passes_over_the_rest(
    library: Database, service: FaceService, store: Store, admin: Viewer
) -> None:
    """A receipt whose list of earlier names holds one this build cannot read still names the face
    it can as who it was."""
    _asset, track = await _filed(library, service, WREN, None)
    decision, payload = await _named_instead(library, service, store, admin, track)
    payload["named_before"]["t-unread"] = [RASHA, "matched"]

    assert await IdentifiedRecords(service).reverse(admin, decision, json.dumps(payload))

    back = (await store.tracks([track]))[track]
    assert (back.person_id, back.attribution) == (RASHA, Attribution.MATCHED)


async def test_the_undo_of_a_receipt_from_before_times_were_kept_still_names_the_face(
    library: Database, service: FaceService, store: Store, admin: Viewer
) -> None:
    """Such a receipt holds who, how and how surely, and no time."""
    _asset, track = await _filed(library, service, WREN, None)
    decision, payload = await _named_instead(library, service, store, admin, track)
    payload["named_before"] = {one: was[:3] for one, was in payload["named_before"].items()}

    assert await IdentifiedRecords(service).reverse(admin, decision, json.dumps(payload))

    back = (await store.tracks([track]))[track]
    assert (back.person_id, back.attribution) == (RASHA, Attribution.MATCHED)
    assert back.confidence == 0.8


class Receipts:
    """A caller's receipt: the files it held after each write that took any off."""

    def __init__(self) -> None:
        self.held: list[list[str]] = []

    async def on_page(
        self, _connection: Connection, so_far: Sequence[FiledOff], _page: Sequence[FiledOff]
    ) -> None:
        self.held.append([row.asset_id for row in so_far])


async def test_only_a_passs_filing_is_taken_off(library: Database, store: Store) -> None:
    """A name somebody put on by hand is not what a No about a pass's filing is about."""
    await library.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES ('a1', 'd1', 'image', 0)"
    )
    await library.execute(
        "INSERT INTO asset_people (asset_id, person_id, source, decided_at) "
        "VALUES ('a1', ?, NULL, 3)",
        (WREN,),
    )

    receipts = Receipts()
    assert await store.take_filed_off(WREN, ["a1"], receipt=receipts.on_page) == []
    assert await store.take_filed_off(WREN, [], receipt=receipts.on_page) == []
    assert receipts.held == [], "a receipt for nothing taken off"
    assert await store.put_filed_back(WREN, []) == []
    assert await store.put_filed_back(WREN, [FiledOff("gone", "folder", 1)]) == []


async def test_a_page_of_more_files_than_are_written_out_as_marks_is_taken_off(
    library: Database, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fast disk grows the page past the marks one statement writes out."""
    files = await some_files(library, IN_MARKS_MOST + 1)
    async with library.write() as connection:
        await connection.executemany(
            "INSERT INTO asset_people (asset_id, person_id, source, decided_at) "
            "VALUES (?, ?, 'folder', 3)",
            [(one, WREN) for one in files],
        )
    whole = len(files)
    monkeypatch.setattr(
        store_removals, "PagePacer", lambda _first, **_more: PagePacer(whole, most=whole)
    )

    receipts = Receipts()
    taken = await store.take_filed_off(WREN, files, receipt=receipts.on_page)

    assert len(taken) == whole
    assert receipts.held == [[row.asset_id for row in taken]]


async def test_a_no_and_its_undo_take_the_writer_a_page_at_a_time_and_a_stop_loses_nothing(
    library: Database, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each page is taken off, and remembered as refused, in its own write; a stop between two
    leaves the rest filed, and her own files never half taken off."""
    files = await some_files(library, 5)
    async with library.write() as connection:
        await connection.executemany(
            "INSERT INTO asset_people (asset_id, person_id, source, decided_at) "
            "VALUES (?, ?, 'folder', 3)",
            [(one, WREN) for one in files],
        )
    # The same pages however slow the disk: a slow write would shrink the next one.
    monkeypatch.setattr(
        store_removals, "PagePacer", lambda _first, **_more: PagePacer(2, most=2, least=2)
    )
    writes = Writes(library, monkeypatch)
    writes.fail_at = 2

    receipts = Receipts()
    with pytest.raises(RuntimeError):
        await store.take_filed_off(WREN, files, receipt=receipts.on_page)

    filed = "SELECT COUNT(*) AS n FROM asset_people WHERE person_id = ?"
    assert await count_of(library, filed, (WREN,)) == 3
    assert await refused_for(library, WREN, files) == set(files[:2])
    writes.fail_at = 0
    assert receipts.held[0] == files[:2]
    receipts = Receipts()
    taken = await store.take_filed_off(WREN, files, receipt=receipts.on_page)
    assert len(taken) == 3
    assert receipts.held[-1] == files[2:]
    # All five are gone through again, two to a write.
    assert writes.opened == 2 + pages(5, 2)
    before = writes.opened
    assert len(await store.put_filed_back(WREN, taken)) == 3
    assert writes.opened == before + pages(3, 2)
    assert await count_of(library, filed, (WREN,)) == 3


async def test_a_no_cut_short_keeps_a_receipt_for_the_files_it_reached(
    library: Database,
    service: FaceService,
    admin: Viewer,
    reindexer: RecordingReindexer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A No that stops between two pages has still taken her off the first: those files get
    their receipt, so its Undo is there, and the search index is told of them."""
    service._recorder = WorkbenchStore(library)
    files = [(await _filed(library, service, WREN, None))[0] for _ in range(3)]
    monkeypatch.setattr(store_removals, "FILED_FIRST", 1)
    writes = Writes(library, monkeypatch)
    writes.fail_at = 2

    with pytest.raises(RuntimeError):
        await service.take_off_showing_others(admin, WREN, files)

    refused = await library.fetch_all(
        "SELECT asset_id FROM asset_person_refusals WHERE person_id = ?", (WREN,)
    )
    assert len(refused) == 1
    receipts = await library.fetch_all(
        "SELECT id, payload FROM workbench_decisions WHERE queue = ?", (DISAGREEMENTS_QUEUE,)
    )
    assert len(receipts) == 1
    # The receipt holds the moment on its refusal rows: History matches the two by it.
    moments = await library.fetch_all(
        "SELECT refused_at FROM asset_person_refusals WHERE person_id = ?", (WREN,)
    )
    assert json.loads(receipts[0]["payload"])["at"] == moments[0]["refused_at"]
    assert reindexer.bulk_calls == [(refused[0]["asset_id"],)]
    writes.fail_at = 0
    assert await DisagreementsRecords(service).reverse(
        admin, receipts[0]["id"], receipts[0]["payload"]
    )
    filed = "SELECT COUNT(*) AS n FROM asset_people WHERE person_id = ?"
    assert await count_of(library, filed, (WREN,)) == 3


async def test_a_no_stopped_dead_after_its_first_page_has_its_receipt_already(
    library: Database,
    service: FaceService,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sift killed between two pages runs nothing after: every file taken off is on the receipt
    as the library stands, written in the very write that took it off, and a later page adds to
    the same receipt."""
    service._recorder = WorkbenchStore(library)
    files = [(await _filed(library, service, WREN, None))[0] for _ in range(3)]
    monkeypatch.setattr(store_removals, "FILED_FIRST", 1)
    real = library.write

    def dead(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("Sift is gone")

    first = library.write

    @contextlib.asynccontextmanager
    async def once(*args: Any, **kwargs: Any) -> Any:
        # The first write lands; Sift is gone before the next one, its own receipt included.
        monkeypatch.setattr(library, "write", dead)
        async with first(*args, **kwargs) as connection:
            yield connection

    monkeypatch.setattr(library, "write", once)
    with pytest.raises(RuntimeError):
        await service.take_off_showing_others(admin, WREN, files)
    monkeypatch.setattr(library, "write", real)

    refused = await library.fetch_all(
        "SELECT asset_id FROM asset_person_refusals WHERE person_id = ?", (WREN,)
    )
    receipts = await library.fetch_all(
        "SELECT id, title, payload FROM workbench_decisions WHERE queue = ?", (DISAGREEMENTS_QUEUE,)
    )
    assert len(refused) == 1 and len(receipts) == 1
    said = filed_rows(receipts[0]["payload"])
    assert said is not None
    assert [row.asset_id for row in said[1]] == [refused[0]["asset_id"]]

    # Answered again whole: the two left are a receipt of their own, grown a page at a time.
    await service.take_off_showing_others(admin, WREN, files)
    receipts = await library.fetch_all(
        "SELECT title, payload FROM workbench_decisions WHERE queue = ? ORDER BY id",
        (DISAGREEMENTS_QUEUE,),
    )
    assert len(receipts) == 2 and receipts[1]["title"].endswith("from 2 files")
    grown = filed_rows(receipts[1]["payload"])
    assert grown is not None and len(grown[1]) == 2


async def test_an_undo_that_puts_nothing_back_tells_the_search_index_nothing(
    library: Database, service: FaceService, reindexer: RecordingReindexer
) -> None:
    """Every file the No took off has gone since: nothing changed, so the index is not asked to
    read anything again, and the queue's Undo says nothing moved."""
    assert await service.put_filed_back(WREN, [FiledOff("gone", "folder", 1)]) == 0
    assert reindexer.bulk_calls == []


def test_a_receipt_this_build_cannot_read_is_not_put_back() -> None:
    assert filed_rows('{"person_id": "p"}') is None
    assert filed_rows('{"person_id": "p", "files": [["a", "folder", null]]}') == (
        "p",
        [FiledOff("a", "folder", None)],
    )
    assert filed_rows('{"person_id": "p", "files": [["a", "stash_box", 7, "box-north"]]}') == (
        "p",
        [FiledOff("a", "stash_box", 7, "box-north")],
    )
    assert filed_rows('{"person_id": "p", "files": [["a"]]}') is None


# --- People Sift can recognize from starter pictures alone, set apart --------------------------------


async def test_the_people_known_from_starter_pictures_alone_are_set_apart(
    library: Database, service: FaceService, store: Store, admin: Viewer
) -> None:
    """Only them, or everybody else, narrowed before the page is taken, with both counts."""
    await library.execute(
        "UPDATE face_references SET origin = 'seed' WHERE person_id = ?", (RASHA,)
    )
    for person_id in (WREN, RASHA):
        _asset, track = await _filed(library, service, person_id, None)
        await store.attribute(track, person_id, confidence=0.9, attribution=Attribution.MATCHED)

    everybody, all_of_them = await service.identified_people(admin)
    only, only_total = await service.identified_people(admin, starters=StartersShow.ONLY)
    rest, rest_total = await service.identified_people(admin, starters=StartersShow.WITHOUT)

    assert all_of_them == 2
    assert {card.person_id for card in everybody} == {WREN, RASHA}
    assert ([card.person_id for card in only], only_total) == ([RASHA], 1)
    assert ([card.person_id for card in rest], rest_total) == ([WREN], 1)
    assert await service.starters_apart(admin) == (1, 1)
    assert await service.position_of_identified(admin, WREN, starters=StartersShow.ONLY) is None
    assert await service.position_of_identified(admin, WREN, starters=StartersShow.WITHOUT) == 0


async def test_a_page_of_cards_reads_its_faces_marks_and_best_once_for_the_page(
    library: Database,
    service: FaceService,
    store: Store,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each card's moments, reference marks and best percentage: one read for the page, not one
    per card."""
    for person_id in (WREN, RASHA):
        _asset, track = await _filed(library, service, person_id, None)
        await store.attribute(track, person_id, confidence=0.9, attribution=Attribution.MATCHED)
    asked: Counter[str] = Counter()
    for name in ("picture_moments", "reference_tracks", "surest_matched"):
        real = getattr(store, name)

        async def counted(*args: Any, _real: Any = real, _name: str = name, **kw: Any) -> Any:
            asked[_name] += 1
            return await _real(*args, **kw)

        monkeypatch.setattr(store, name, counted)

    cards, total = await service.identified_people(admin)

    assert total == 2
    assert [card.surest for card in cards] == [0.9, 0.9]
    assert asked == {"picture_moments": 1, "reference_tracks": 1}


async def test_a_cards_best_reads_on_past_a_first_page_kept_from_this_viewer(
    library: Database,
    service: FaceService,
    store: Store,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A card whose surest faces are all on files kept from this viewer reads on to the first match
    it may see, never a face somebody confirmed, and says nothing where it may see none."""
    monkeypatch.setattr(service_identified, "_SUREST_STEP", 1)
    hidden, track = await _filed(library, service, WREN, None)
    await store.attribute(track, WREN, confidence=0.9, attribution=Attribution.MATCHED)
    _shown, track = await _filed(library, service, WREN, None)
    await store.attribute(track, WREN, confidence=0.7, attribution=Attribution.MATCHED)
    _agreed, track = await _filed(library, service, WREN, None)
    await store.attribute(track, WREN, confidence=1.0, attribution=Attribution.CONFIRMED)
    lone, track = await _filed(library, service, RASHA, None)
    await store.attribute(track, RASHA, confidence=0.8, attribution=Attribution.MATCHED)
    for asset in (hidden, lone):
        await hide(library, "asset", asset, admin.id)

    cards, _total = await service.identified_people(admin)

    assert [card.surest for card in cards if card.person_id == WREN] == [0.7]
    assert await service._surest(admin, RASHA) is None


# --- the routes ----------------------------------------------------------------------------------


async def _filed_as(path: Path) -> list[tuple[str, str, str | None]]:
    """Who is on which file and by what word, off the running application's database."""
    database = Database(path, readers=1)
    await database.connect()
    try:
        rows = await database.fetch_all("SELECT asset_id, person_id, source FROM asset_people")
        return [(row["asset_id"], row["person_id"], row["source"]) for row in rows]
    finally:
        await database.close()


def test_a_receipt_of_a_no_is_undone_on_history_and_its_queue_is_no_card(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    write(
        db_path(client),
        [
            (
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at) "
                "VALUES ('d1', ?, 'You removed Ada Lovelace from 1 file', '', ?, 0)",
                (
                    DISAGREEMENTS_QUEUE,
                    json.dumps(
                        {"person_id": scene.person, "files": [[scene.asset, "folder", 7, None]]}
                    ),
                ),
            )
        ],
    )

    board = [one["name"] for one in client.get("/api/workbench").json()["queues"]]
    undone = client.post("/api/workbench/decisions/d1/undo")

    assert "faces" in board and "disagreements" not in board
    assert undone.status_code == 200
    assert asyncio.run(_filed_as(db_path(client))) == [(scene.asset, scene.person, "folder")]


def test_the_wall_sets_the_starter_pictures_apart_and_counts_both(
    client: TestClient, scene: Scene
) -> None:
    """`starters` narrows the People Sift can recognize wall; the page counts both halves either way."""
    turn_on(client)
    sign_in(client, "admin")
    scene.attribute(client, how="matched")
    write(
        db_path(client),
        [
            (
                "INSERT INTO face_references "
                "(id, person_id, crop_path, crop_digest, embedding, quality, origin, recognizer, "
                "created_at) VALUES (?, ?, 'crop.jpg', 'digest', x'00000000', 1.0, 'seed', ?, 0)",
                (new_id(), scene.person, pairing("accurate")[1].revision),
            )
        ],
    )

    only = client.get("/api/faces/identified/people", params={"starters": "only"}).json()
    rest = client.get("/api/faces/identified/people", params={"starters": "without"}).json()

    assert [card["person_id"] for card in only["people"]] == [scene.person]
    assert rest["people"] == []
    assert (
        (only["starters_only"], only["others"]) == (rest["starters_only"], rest["others"]) == (1, 0)
    )
    assert client.get("/api/faces/identified/people", params={"starters": "x"}).status_code == 422
