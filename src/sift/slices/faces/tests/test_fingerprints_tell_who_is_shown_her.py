# SPDX-License-Identifier: AGPL-3.0-or-later
"""A facial fingerprint given to a person or taken back, and a face's cover taken off her, change
her record: whoever is shown her is told, whichever files it named."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

import sift.slices.workbench.schema  # noqa: F401 (its tables hold the receipts)
from sift.kernel import changes
from sift.kernel.access import Effect, ObjectType, Repository, Role
from sift.kernel.changes import About, ChangeBus
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.slices.faces.receipts import FINGERPRINTS_QUEUE
from sift.slices.faces.service import FaceService
from sift.slices.faces.service_fingerprints import FingerprintRecords
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import make_person, person_vector
from sift.slices.faces.tests.test_packs import a_pack
from sift.slices.faces.tests.test_people_from_files import _faces, _her_own
from sift.slices.faces.tests.test_store import record
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration


@pytest.fixture
async def bus() -> AsyncIterator[ChangeBus]:
    listening = ChangeBus()
    changes.listens(listening)
    try:
        yield listening
    finally:
        changes.listens(None)


async def _another_of_hers(db: Database, beside: str, person_id: str) -> str:
    """One more file of hers, in the folder `beside` sits in, with no face of anybody's."""
    place = await db.fetch_one(
        "SELECT root_id, folder_id FROM asset_locations WHERE asset_id = ?", (beside,)
    )
    assert place is not None
    asset_id = new_id()
    await db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 0)",
        (asset_id, f"digest-{asset_id}"),
    )
    await db.execute(
        "INSERT INTO asset_locations"
        " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, ?, ?, 'other.mp4', 0, 0)",
        (new_id(), asset_id, place["root_id"], place["folder_id"], asset_id),
    )
    await db.execute(
        "INSERT INTO asset_people (asset_id, person_id, source, decided_at)"
        " VALUES (?, ?, 'folder', 0)",
        (asset_id, person_id),
    )
    return asset_id


async def test_a_guest_shown_her_is_told_of_a_fingerprint_given_and_taken_back(
    service: FaceService,
    store: Store,
    temp_db: Database,
    access: Repository,
    clip: Ingested,
    bus: ChangeBus,
) -> None:
    """The faces named are on a file the guest is not shown: only the person they are shown
    changed, by the name the fingerprint added and then took away."""
    written = WorkbenchStore(temp_db)
    service._recorder = written
    tamsin = await make_person(temp_db, "Tamsin")
    await _her_own(store, tamsin, person_vector(0))
    await _faces(store, clip.asset.id, [person_vector(0)])
    await service.rematch()
    shown = (await create_user(temp_db, Role.GUEST)).id
    stranger = (await create_user(temp_db, Role.GUEST)).id
    other = await _another_of_hers(temp_db, clip.asset.id, tamsin)
    await access.grant(ObjectType.ITEM, other, shown, Effect.SHARE)
    await service.import_pack(a_pack(people=["Tamsin Vale"]))
    guest, nobody = bus.subscribe(shown), bus.subscribe(stranger)

    for press in ("given", "taken back"):
        guest.take(as_admin=False), nobody.take(as_admin=False)
        if press == "given":
            await service.recognize_from_fingerprints()
            assert await store.aliases_of(tamsin) != []
        else:
            receipts, _total = await written.recent(limit=10, offset=0)
            (receipt,) = [one for one in receipts if one.queue == FINGERPRINTS_QUEUE]
            admin = await create_user(temp_db, Role.ADMIN)
            await FingerprintRecords(service).reverse(admin, receipt.id, receipt.payload)
            assert await store.aliases_of(tamsin) == []

        assert guest.take(as_admin=False).about == (About.LIBRARY,), press
        assert nobody.take(as_admin=False).about == (), press


async def test_a_guest_shown_her_is_told_of_a_cover_taken_back(
    store: Store, temp_db: Database, access: Repository, clip: Ingested, bus: ChangeBus
) -> None:
    """The face that gave the cover is on a file the guest is not shown."""
    tamsin = await make_person(temp_db, "Tamsin")
    tracks = await record(store, clip.asset.id, count=1)
    await temp_db.execute(
        "UPDATE people SET cover_asset_id = ?, cover_track_id = ? WHERE id = ?",
        (clip.asset.id, tracks[0], tamsin),
    )
    shown = (await create_user(temp_db, Role.GUEST)).id
    stranger = (await create_user(temp_db, Role.GUEST)).id
    other = await _another_of_hers(temp_db, clip.asset.id, tamsin)
    await access.grant(ObjectType.ITEM, other, shown, Effect.SHARE)
    guest, nobody = bus.subscribe(shown), bus.subscribe(stranger)
    guest.take(as_admin=False), nobody.take(as_admin=False)

    assert await store.take_back_a_cover(tamsin, tracks[0], actor=Actor.sift("faces")) is True

    assert guest.take(as_admin=False).about == (About.LIBRARY,)
    assert nobody.take(as_admin=False).about == ()
