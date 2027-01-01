# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import pytest

from sift.kernel.access import Repository, Viewer, detach_person_on, refuse_person_on
from sift.kernel.db import Database
from sift.slices.suggestions.queue import FiledQueue, FolderQueue
from sift.slices.suggestions.service import SuggestionService
from sift.slices.suggestions.service_base import AUTOMATIC
from sift.slices.suggestions.store import Store
from sift.slices.suggestions.tests.conftest import FakeFaces, FakePreferences, Library
from sift.slices.workbench.store import Decision
from sift.slices.workbench.store import Store as DecisionStore

pytestmark = pytest.mark.integration

JANE = "QMTV/QMTV - Jane Doe - Show 34.mp4"
MARY = "QMTV/QMTV - Mary Roe - Show 35.mp4"

Land = Callable[[str], Awaitable[str]]
Answer = Callable[..., Awaitable[str]]


async def names_on(db: Database, asset_id: str) -> set[str]:
    rows = await db.fetch_all(
        "SELECT p.name FROM asset_people ap JOIN people p ON p.id = ap.person_id"
        " WHERE ap.asset_id = ?",
        (asset_id,),
    )
    return {str(row["name"]) for row in rows}


async def person_id_of(db: Database, name: str) -> str | None:
    row = await db.fetch_one("SELECT id FROM people WHERE name = ?", (name,))
    return None if row is None else str(row["id"])


async def an_hour_passes_since_the_files_came(db: Database) -> None:
    await db.execute("UPDATE asset_locations SET first_seen_at = first_seen_at - 3600")


async def take_off_by_hand(db: Database, asset_id: str, name: str) -> None:
    person_id = await person_id_of(db, name)
    assert person_id is not None
    async with db.write() as connection:
        await detach_person_on(connection, asset_ids=[asset_id], person_id=person_id)
        await refuse_person_on(connection, asset_id=asset_id, person_id=person_id, now=1)


@pytest.fixture
def decisions(temp_db: Database) -> DecisionStore:
    return DecisionStore(temp_db)


@pytest.fixture
def recording(
    store: Store,
    access: Repository,
    faces: FakeFaces,
    preferences: FakePreferences,
    decisions: DecisionStore,
) -> SuggestionService:
    return SuggestionService(
        store=store, access=access, faces=faces, preferences=preferences, recorder=decisions
    )


@pytest.fixture
def land(
    library: Library,
    add_file: Callable[..., Any],
    name_folders: Callable[[], Any],
    recording: SuggestionService,
) -> Land:
    async def one(rel_path: str) -> str:
        added = await add_file(library, rel_path)
        await name_folders()
        await recording.rebuild()
        return str(added.asset.id)

    return one


@pytest.fixture
def answer(recording: SuggestionService, admin: Viewer) -> Answer:
    async def as_a_site(skip: Sequence[str] = ()) -> str:
        claim = (await recording.pending(admin)).items[0]
        applied = await recording.confirm(admin, claim.id, skip=skip)
        return applied.decision_id

    return as_a_site


async def said_by_sift(decisions: DecisionStore) -> list[Decision]:
    found, _ = await decisions.recent(limit=100, offset=0)
    return [one for one in found if json.loads(one.payload).get("kind") == "silent"]


async def test_a_person_taken_off_a_file_stays_off_it(
    land: Land, answer: Answer, temp_db: Database
) -> None:
    jane = await land(JANE)
    await land(MARY)
    await answer()
    assert await names_on(temp_db, jane) == {"Jane Doe"}

    await take_off_by_hand(temp_db, jane, "Jane Doe")
    later = await land("QMTV/QMTV - Jane Doe - Show 36.mp4")

    assert await names_on(temp_db, jane) == set()
    assert await names_on(temp_db, later) == {"Jane Doe"}


async def test_a_name_unticked_in_the_answer_stays_out_of_the_folder(
    land: Land, answer: Answer, temp_db: Database
) -> None:
    await land(JANE)
    mary = await land(MARY)
    await answer(skip=["Mary Roe"])

    another = await land("QMTV/QMTV - Mary Roe - Show 36.mp4")
    await land("QMTV/QMTV - Delphine Ostrow - Show 37.mp4")

    assert await names_on(temp_db, mary) == set()
    assert await names_on(temp_db, another) == set()
    assert await person_id_of(temp_db, "Mary Roe") is None
    assert await person_id_of(temp_db, "Delphine Ostrow") is not None


async def test_undoing_the_answer_forgets_what_was_unticked_in_it(
    land: Land,
    answer: Answer,
    recording: SuggestionService,
    decisions: DecisionStore,
    admin: Viewer,
    temp_db: Database,
) -> None:
    await land(JANE)
    mary = await land(MARY)
    given = await answer(skip=["Mary Roe"])
    receipt = await decisions.decision(given)
    assert receipt is not None
    assert await FolderQueue(recording).reverse(admin, given, receipt.payload)

    await answer()
    await land("QMTV/QMTV - Mary Roe - Show 36.mp4")

    assert await names_on(temp_db, mary) == {"Mary Roe"}


async def test_what_sift_adds_later_has_a_line_and_an_undo_that_holds(
    land: Land,
    answer: Answer,
    recording: SuggestionService,
    decisions: DecisionStore,
    admin: Viewer,
    temp_db: Database,
) -> None:
    await land(JANE)
    await land(MARY)
    await answer()
    later = await land("QMTV/QMTV - Bryn Calloway - Show 36.mp4")

    (line,) = await said_by_sift(decisions)
    assert json.loads(line.payload)["assets"] == [later]
    row = await temp_db.fetch_one("SELECT source FROM asset_people WHERE asset_id = ?", (later,))
    assert row is not None and row["source"] == AUTOMATIC

    assert await FiledQueue(recording).reverse(admin, line.id, line.payload)
    assert await names_on(temp_db, later) == set()
    assert await person_id_of(temp_db, "Bryn Calloway") is None

    again = await land("QMTV/QMTV - Bryn Calloway - Show 37.mp4")
    assert await names_on(temp_db, later) == set()
    assert await names_on(temp_db, again) == set()
    assert await person_id_of(temp_db, "Bryn Calloway") is None


async def test_a_folder_read_again_with_nothing_new_says_nothing(
    land: Land, answer: Answer, decisions: DecisionStore
) -> None:
    await land(JANE)
    await land(MARY)
    await answer()
    await land("QMTV/a holiday.mp4")

    assert await said_by_sift(decisions) == []


@pytest.mark.parametrize("refused_on", ["QMTV", "Shows"])
async def test_a_person_taken_back_from_a_folder_is_not_read_into_it_again(
    land: Land, answer: Answer, store: Store, temp_db: Database, refused_on: str
) -> None:
    await land(f"Shows/{JANE}")
    mary = await land(f"Shows/{MARY}")
    await answer()
    assert await names_on(temp_db, mary) == {"Mary Roe"}
    person_id = await person_id_of(temp_db, "Mary Roe")
    assert person_id is not None
    folder = await temp_db.fetch_one("SELECT id FROM folders WHERE name = ?", (refused_on,))
    assert folder is not None
    async with temp_db.write() as connection:
        await store.refuse_folder_person_on(
            connection, folder_id=str(folder["id"]), person_id=person_id
        )
        await detach_person_on(connection, asset_ids=[mary], person_id=person_id)

    bryn = await land("Shows/QMTV/QMTV - Bryn Calloway - Show 36.mp4")

    assert await names_on(temp_db, bryn) == {"Bryn Calloway"}
    assert await names_on(temp_db, mary) == set()


async def test_a_deleted_person_is_not_made_again_from_an_old_file(
    land: Land, answer: Answer, temp_db: Database
) -> None:
    await land(JANE)
    mary = await land(MARY)
    await answer()
    await an_hour_passes_since_the_files_came(temp_db)
    await temp_db.execute("DELETE FROM people WHERE name = 'Mary Roe'")

    await land("QMTV/QMTV - Delphine Ostrow - Show 37.mp4")

    assert await person_id_of(temp_db, "Mary Roe") is None
    assert await names_on(temp_db, mary) == set()


async def test_a_renamed_person_is_not_doubled_by_an_old_file(
    land: Land, answer: Answer, temp_db: Database
) -> None:
    await land(JANE)
    mary = await land(MARY)
    await answer()
    await an_hour_passes_since_the_files_came(temp_db)
    await temp_db.execute("UPDATE people SET name = 'Somebody Else' WHERE name = 'Mary Roe'")

    await land("QMTV/QMTV - Delphine Ostrow - Show 37.mp4")

    assert await names_on(temp_db, mary) == {"Somebody Else"}
