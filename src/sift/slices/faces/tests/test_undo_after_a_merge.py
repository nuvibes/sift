# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a merge of people does to their faces: every one is counted and moves, and an Undo about
somebody merged away since reaches the one kept, though its receipt names who the faces were of."""

from __future__ import annotations

import json

import pytest

# For its side effect: registering the table the ledger is written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.faces.models import AskedBy, Attribution
from sift.slices.faces.queue import DisagreementsRecords, IdentifiedRecords, _about_now
from sift.slices.faces.receipts import FINGERPRINTS_QUEUE
from sift.slices.faces.service import FaceService
from sift.slices.faces.service_fingerprints import FingerprintRecords
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import make_person, person_vector
from sift.slices.faces.tests.test_clear_groups import known
from sift.slices.faces.tests.test_groups_may_be import (  # noqa: F401 (fixtures, by name)
    admin,
    clip,
    group,
    library,
    toward,
)
from sift.slices.faces.tests.test_packs import a_pack
from sift.slices.faces.tests.test_people_from_files import _faces, _her_own
from sift.slices.people import merge
from sift.slices.workbench.store import Decision
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration


async def _merge(temp_db: Database, access: Repository, going: str, keeping: str) -> None:
    done = await merge.merge_many(
        temp_db,
        access,
        losing=[going],
        keeping=keeping,
        actor=Actor.user((await create_user(temp_db, Role.ADMIN)).id),
    )
    assert done is not None


async def _receipt(temp_db: Database, queue: str = "identified") -> Decision:
    receipts, _total = await WorkbenchStore(temp_db).recent(limit=20, offset=0)
    (receipt,) = [one for one in receipts if one.queue == queue]
    return receipt


async def _who(store: Store, faces: list[str]) -> set[tuple[str | None, Attribution | None]]:
    return {(one.person_id, one.attribution) for one in (await store.tracks(faces)).values()}


@pytest.fixture
async def ada(service: FaceService, store: Store, temp_db: Database) -> str:
    service._recorder = WorkbenchStore(temp_db)
    person = await make_person(temp_db, "Ada Lovelace")
    await known(store, service, person)
    return person


async def test_the_faces_a_merge_counts_are_the_faces_it_moves_questions_included(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    access: Repository,
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    kept = await make_person(temp_db, "Bryn Calloway")
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)
    states = (Attribution.CONFIRMED, Attribution.MATCHED, Attribution.SUGGESTED)
    for face, state in zip(faces, states, strict=True):
        await temp_db.execute(
            "UPDATE face_tracks SET person_id = ?, attribution = ? WHERE id = ?",
            (ada, state.value, face),
        )

    weighed = await merge.weigh(temp_db, losing=ada, keeping=kept)
    assert weighed is not None and weighed.faces == 3
    await _merge(temp_db, access, ada, kept)

    assert await _who(store, faces) == {(kept, state) for state in states}


@pytest.mark.parametrize("merges", [1, 2])
async def test_the_undo_of_names_sift_gave_asks_about_the_one_kept(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
    admin: Viewer,  # noqa: F811
    access: Repository,
    merges: int,
) -> None:
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)
    await service.rematch()
    assert await _who(store, faces) == {(ada, Attribution.MATCHED)}
    receipt = await _receipt(temp_db)
    kept = ada
    for name in ("Bryn Calloway", "Esme Wrenfield")[:merges]:
        into = await make_person(temp_db, name)
        await _merge(temp_db, access, kept, into)
        kept = into

    records = IdentifiedRecords(service)
    (picture, *_rest) = await records.pictures_of(admin, receipt.payload)
    assert picture.href is not None and kept in picture.href
    assert await records.reverse(admin, receipt.id, receipt.payload)

    assert await _who(store, faces) == {(kept, Attribution.SUGGESTED)}
    asked = await temp_db.fetch_all(
        "SELECT DISTINCT asked_by FROM face_tracks WHERE id IN (?, ?)", tuple(faces[:2])
    )
    assert [row["asked_by"] for row in asked] == [AskedBy.UNDONE.value]


async def test_the_undo_of_added_fingerprints_takes_them_off_the_one_kept(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    admin: Viewer,  # noqa: F811
    access: Repository,
) -> None:
    service._recorder = WorkbenchStore(temp_db)
    tamsin = await make_person(temp_db, "Tamsin")
    await _her_own(store, tamsin, person_vector(0))
    await _faces(store, clip.asset.id, [person_vector(0)])
    await service.rematch()
    own = len(await store.references(tamsin))
    await service.import_pack(a_pack(people=["Tamsin Vale"]))
    await service.recognize_from_fingerprints()
    assert len(await store.references(tamsin)) > own
    receipt = await _receipt(temp_db, FINGERPRINTS_QUEUE)
    kept = await make_person(temp_db, "Bryn Calloway")
    await _merge(temp_db, access, tamsin, kept)

    undone = await FingerprintRecords(service).reverse(admin, receipt.id, receipt.payload)

    assert not isinstance(undone, bool) and undone.put_back == 1
    assert len(await store.references(kept)) == own


async def test_the_undo_of_a_no_over_filed_files_files_them_for_the_one_kept(
    service: FaceService,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    admin: Viewer,  # noqa: F811
    access: Repository,
) -> None:
    service._recorder = WorkbenchStore(temp_db)
    ada = await make_person(temp_db, "Ada Lovelace")
    kept = await make_person(temp_db, "Bryn Calloway")
    payload = json.dumps({"person_id": ada, "files": [[clip.asset.id, "folder", 5]]})
    await _merge(temp_db, access, ada, kept)

    assert await DisagreementsRecords(service).reverse(admin, "no-1", payload)

    rows = await temp_db.fetch_all(
        "SELECT person_id FROM asset_people WHERE asset_id = ?", (clip.asset.id,)
    )
    assert [row["person_id"] for row in rows] == [kept]


async def test_a_receipt_read_after_a_merge_names_the_one_kept_and_no_longer_says_it_made_them(
    service: FaceService, temp_db: Database, access: Repository
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    esme = await make_person(temp_db, "Esme Wrenfield")
    kept = await make_person(temp_db, "Bryn Calloway")
    was = {"f1": [esme, "matched", 0.7], "f2": "unreadable"}
    receipt = {"person_id": ada, "made_person": True, "named_before": was}
    assert await _about_now(service, receipt) == receipt

    await _merge(temp_db, access, esme, kept)
    read = await _about_now(service, receipt)
    assert read["person_id"] == ada and read["made_person"] is True
    assert read["named_before"] == {"f1": [kept, "matched", 0.7]}

    # The press made Ada, not the one she went into, whom its Undo must never remove.
    await _merge(temp_db, access, ada, kept)
    assert await _about_now(service, receipt) == {
        "person_id": kept,
        "named_before": {"f1": [kept, "matched", 0.7]},
    }
    # Nothing to put back, and no merge: the receipt stays as written.
    assert await _about_now(service, {"person_id": kept}) == {"person_id": kept}
    assert await _about_now(service, {"person_id": ada}) == {"person_id": kept}
