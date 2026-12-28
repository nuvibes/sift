# SPDX-License-Identifier: AGPL-3.0-or-later
"""A group clearly somebody's is named without asking, by a pass, with an Undo that lasts."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

# For its side effect: registering the table the ledger is written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.workbench import Reversal
from sift.slices.faces import jobs, tuning
from sift.slices.faces.models import Attribution
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.queue import IdentifiedRecords
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import make_person, unit
from sift.slices.faces.tests.test_groups_may_be import (  # noqa: F401 (fixtures, by name)
    admin,
    axis,
    cards,
    clip,
    group,
    library,
    recognizer_of,
    toward,
)
from sift.slices.workbench.store import Decision
from sift.slices.workbench.store import Store as WorkbenchStore

pytestmark = pytest.mark.integration


async def known(
    store: Store,
    service: FaceService,
    person_id: str,
    *,
    on: int = 0,
    many: int = tuning.STRONG_REFERENCES,
    origin: FaceOrigin = FaceOrigin.CONFIRMED,
) -> None:
    """Give somebody `many` pictures on one axis."""
    for at in range(many):
        await store.add_reference(
            person_id,
            vector=unit(axis(on)),
            quality=0.9,
            crop=b"\xff\xd8\xff picture %d of " % at + person_id.encode(),
            origin=origin,
            recognizer=await recognizer_of(service),
            pixels=200,
        )


async def _receipts(temp_db: Database) -> list[Decision]:
    found, _total = await WorkbenchStore(temp_db).recent(limit=20, offset=0)
    return found


async def _undo(service: FaceService, temp_db: Database, admin: Viewer, one: Decision) -> bool:  # noqa: F811
    """As the record takes a decision back: claimed first, then put back."""
    assert await WorkbenchStore(temp_db).mark_reversed(one.id)
    return bool(await IdentifiedRecords(service).reverse(admin, one.id, one.payload))


async def _people(store: Store, faces: list[str]) -> list[str | None]:
    found = await store.tracks(faces)
    return [found[one].person_id for one in faces]


async def test_every_face_of_her_clear_groups_is_named_on_one_receipt(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
) -> None:
    service._recorder = WorkbenchStore(temp_db)
    ada = await make_person(temp_db, "Ada Lovelace")
    await known(store, service, ada)
    _one, first = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)
    _two, second = await group(temp_db, store, service, clip.asset.id, toward(a0=0.52), 4, settings)
    _far, asked = await group(temp_db, store, service, clip.asset.id, toward(a0=0.48), 3, settings)
    await store.reject(second[0], ada)
    named = [*first, *second[1:]]

    assert await service.name_clear_groups() == len(named)

    found = await store.tracks(named)
    assert {(one.person_id, one.attribution, one.confidence) for one in found.values()} == {
        (ada, Attribution.MATCHED, None)
    }
    assert await _people(store, [second[0], *asked]) == [None] * 4
    assert await store.reference_count(ada) == tuning.STRONG_REFERENCES
    [receipt] = await _receipts(temp_db)
    assert receipt.user_id is None
    assert receipt.title == (
        "Sift named 6 faces as Ada Lovelace from groups that looked like Ada Lovelace"
    )
    assert sorted(json.loads(receipt.payload)["track_ids"]) == sorted(named)
    assert await service.name_clear_groups() == 0


async def test_each_group_goes_to_its_closest_person_with_a_receipt_each(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
) -> None:
    service._recorder = WorkbenchStore(temp_db)
    ada = await make_person(temp_db, "Ada Lovelace")
    bryn = await make_person(temp_db, "Bryn Calloway")
    await known(store, service, ada)
    await known(store, service, bryn, on=1)
    _a, hers = await group(
        temp_db, store, service, clip.asset.id, toward(a0=0.7, a1=0.55), 3, settings
    )
    _b, his = await group(
        temp_db, store, service, clip.asset.id, toward(a0=0.55, a1=0.7), 3, settings
    )

    assert await service.name_clear_groups() == 6

    assert await _people(store, [*hers, *his]) == [ada] * 3 + [bryn] * 3
    assert len(await _receipts(temp_db)) == 2


async def test_undo_puts_the_faces_back_to_nobody_and_the_next_pass_only_asks(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    service._recorder = WorkbenchStore(temp_db)
    ada = await make_person(temp_db, "Ada Lovelace")
    await known(store, service, ada)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 4, settings)
    await service.name_clear_groups()
    await store.drop_empty_piles()
    [receipt] = await _receipts(temp_db)

    assert await _undo(service, temp_db, admin, receipt)

    assert await _people(store, faces) == [None] * 4
    assert await service.name_clear_groups() == 0
    assert await _people(store, faces) == [None] * 4
    [card] = await cards(service, admin)
    assert (card.id, card.size) == (ada, 4)


async def test_undo_says_how_many_faces_are_unnamed_again(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    service._recorder = WorkbenchStore(temp_db)
    ada = await make_person(temp_db, "Ada Lovelace")
    await known(store, service, ada)
    await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 4, settings)
    await service.name_clear_groups()
    [receipt] = await _receipts(temp_db)
    assert await WorkbenchStore(temp_db).mark_reversed(receipt.id)

    undone = await IdentifiedRecords(service).reverse(admin, receipt.id, receipt.payload)

    assert isinstance(undone, Reversal)
    assert (undone.put_back, undone.of, undone.said) == (1, 1, "4 faces are unnamed again")


async def test_a_group_whose_yes_was_undone_is_only_asked_about(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    service._recorder = WorkbenchStore(temp_db)
    ada = await make_person(temp_db, "Ada Lovelace")
    await known(store, service, ada)
    pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 4, settings)
    await service.confirm_groups(admin, ada, [pile], faces[:1])
    [receipt] = await _receipts(temp_db)
    assert await _undo(service, temp_db, admin, receipt)

    assert await service.name_clear_groups() == 0

    assert await _people(store, faces) == [None] * 4


@pytest.mark.parametrize(
    ("many", "origin"),
    [(tuning.STRONG_REFERENCES - 1, FaceOrigin.CONFIRMED), (12, FaceOrigin.SEED)],
    ids=["too few pictures", "starters alone"],
)
async def test_somebody_not_well_known_is_only_asked_about(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    many: int,
    origin: FaceOrigin,
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    await known(store, service, ada, many=many, origin=origin)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)

    assert await service.name_clear_groups() == 0

    assert await _people(store, faces) == [None] * 3
    assert [card.id for card in await cards(service, admin)] == [ada]


async def test_a_group_mostly_refused_as_her_is_left_alone(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    await known(store, service, ada)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)
    for track_id in faces[:2]:
        await store.reject(track_id, ada)

    assert await service.name_clear_groups() == 0

    assert await _people(store, faces) == [None] * 3


async def test_a_folder_answered_as_somebody_else_holds_no_group_back(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    bryn = await make_person(temp_db, "Bryn Calloway")
    await known(store, service, ada)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)
    row = await temp_db.fetch_one(
        "SELECT root_id FROM asset_locations WHERE asset_id = ?", (clip.asset.id,)
    )
    assert row is not None
    folder = new_id()
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, NULL, ?, ?)",
        (folder, row["root_id"], folder, folder),
    )
    await temp_db.execute(
        "UPDATE asset_locations SET folder_id = ? WHERE asset_id = ?", (folder, clip.asset.id)
    )
    await temp_db.execute(
        "INSERT INTO folder_people (folder_id, person_id, created_at) VALUES (?, ?, 0)",
        (folder, bryn),
    )

    assert await service.name_clear_groups() == 3

    assert await _people(store, faces) == [ada] * 3


async def test_somebody_another_person_looks_like_is_only_asked_about(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    bryn = await make_person(temp_db, "Bryn Calloway")
    await known(store, service, ada)
    await known(store, service, bryn)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)

    assert await service.name_clear_groups() == 0

    assert await _people(store, faces) == [None] * 3


async def test_names_resting_on_pictures_an_undo_removed_go_with_them(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
) -> None:
    service._recorder = WorkbenchStore(temp_db)
    ada = await make_person(temp_db, "Ada Lovelace")
    await known(store, service, ada)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)
    await service.name_clear_groups()
    [receipt] = await _receipts(temp_db)
    pictures = await store.own_reference_ids(ada)
    await store.remove_references_by_id(ada, pictures)

    taken, count = await service.take_back_recognitions(ada, pictures, since=receipt.id)

    assert (taken, count) == ([receipt.id], 3)
    assert await _people(store, faces) == [None] * 3


async def test_the_rematch_task_names_clear_groups_and_asks_for_the_grouping(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    await known(store, service, ada)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.52), 3, settings)

    async def matched_nobody(*, run: str | None = None) -> int:
        return 0

    asked: list[bool] = []

    async def grouping(_queue: Any, *, delay: int = 0, full: bool = False) -> None:
        asked.append(full)

    async def progress(_share: float) -> None:
        return None

    # One face at a time finds nobody here: what is left is the groups.
    monkeypatch.setattr(service, "rematch", matched_nobody)
    monkeypatch.setattr(jobs, "ask_for_grouping", grouping)
    service._recorder = WorkbenchStore(temp_db)
    context: Any = SimpleNamespace(
        payload={}, queue=None, set_progress=progress, job=SimpleNamespace(id="this-pass")
    )

    await jobs.rematch(context, service=service)

    assert await _people(store, faces) == [ada] * 3
    assert asked == [False]
    [receipt] = await _receipts(temp_db)
    assert json.loads(receipt.payload)["run"] == "this-pass"
