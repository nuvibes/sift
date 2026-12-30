# SPDX-License-Identifier: AGPL-3.0-or-later
"""Matching while a large merge moves a person's rows a page at a time: the one going is read as
who keeps them, so no pass judges faces already moved without the pictures still to come."""

from __future__ import annotations

import pytest

# For its side effect: registering the table the ledger is written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import merging
from sift.kernel.access.merging import NOBODY, Going
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.slices.faces import tuning
from sift.slices.faces.models import Attribution, NamedBy
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.service import FaceService
from sift.slices.faces.service_base import _HeldGallery
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import make_person
from sift.slices.faces.tests.test_a_rematch_asks_about_names_sift_gave import _named, _unsure
from sift.slices.faces.tests.test_clear_groups import known
from sift.slices.faces.tests.test_groups_may_be import (  # noqa: F401 (fixtures, by name)
    clip,
    group,
    library,
    recognizer_of,
    toward,
)
from sift.slices.workbench.store import Store as WorkbenchStore

pytestmark = pytest.mark.integration


@pytest.fixture
async def ada(service: FaceService, store: Store, temp_db: Database) -> str:
    """Who keeps the rows, known by ten pictures of one look."""
    service._recorder = WorkbenchStore(temp_db)
    person = await make_person(temp_db, "Ada Lovelace")
    await known(store, service, person)
    return person


@pytest.fixture
async def bryn(service: FaceService, store: Store, temp_db: Database) -> str:
    """Who is merged away, known by ten pictures of another look."""
    person = await make_person(temp_db, "Bryn Calloway")
    await known(store, service, person, on=1)
    return person


async def _going(temp_db: Database, losing: str, keeping: str) -> None:
    """The press of a large merge into `keeping`, or of a deletion where that is nobody."""
    async with temp_db.write() as connection:
        await merging.mark(
            connection, "person", [Going(losing, "Bryn Calloway", 1)], keeping=keeping, now=1
        )


async def _whole(service: FaceService, going: _HeldGallery) -> None:
    """A gallery built again in part is the one a whole build makes."""
    service._gallery = None
    fresh = await service._references_for(going.groups, going.recognizer)
    assert going.gallery.people == fresh.gallery.people
    assert going.gallery.vectors.tobytes() == fresh.gallery.vectors.tobytes()
    assert (going.counts, going.going) == (fresh.counts, fresh.going)


async def test_a_name_moved_before_its_pictures_is_not_questioned(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
    bryn: str,
) -> None:
    """Bryn's faces have moved to Ada and Bryn's pictures have not: a question asked now is one no
    later pass takes back."""
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a1=0.95), 3, settings)
    await _named(temp_db, faces, ada, NamedBy.SIFT)
    await _going(temp_db, bryn, ada)

    assert await service.rematch() == 0

    found = await store.tracks(faces)
    assert {(one.person_id, one.attribution) for one in found.values()} == {
        (ada, Attribution.MATCHED)
    }
    assert await _unsure(temp_db) == []


async def test_a_face_like_the_one_going_is_given_to_who_keeps_them_unless_refused(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
    bryn: str,
) -> None:
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a1=0.95), 2, settings)
    await store.reject(faces[0], bryn)
    await _going(temp_db, bryn, ada)

    await service.rematch()

    found = await store.tracks(faces)
    assert [found[one].person_id for one in faces] == [None, ada]


async def test_the_held_gallery_follows_a_merge_from_its_press_to_its_end(
    service: FaceService, store: Store, temp_db: Database, ada: str, bryn: str
) -> None:
    groups, recognizer = tuning.MATCH_GROUPS, await recognizer_of(service)

    async def held() -> _HeldGallery:
        return await service._references_for(groups, recognizer)

    assert (await held()).counts == {ada: 10, bryn: 10}
    await _going(temp_db, bryn, ada)
    pressed = await held()
    assert pressed.counts == {ada: 20}
    await _whole(service, pressed)

    await temp_db.execute(
        "UPDATE face_references SET person_id = ? WHERE id IN "
        "(SELECT id FROM face_references WHERE person_id = ? LIMIT 4)",
        (ada, bryn),
    )
    half = await held()
    assert half.counts == {ada: 20}
    await _whole(service, half)

    # One side's pictures moving builds the part they share again whole.
    await store.add_reference(
        ada,
        vector=toward(a2=0.9),
        quality=0.9,
        crop=b"one more",
        origin=FaceOrigin.CONFIRMED,
        recognizer=recognizer,
    )
    assert (await held()).counts == {ada: 21}
    await temp_db.execute(
        "DELETE FROM face_references WHERE id = "
        "(SELECT MIN(id) FROM face_references WHERE person_id = ?)",
        (bryn,),
    )
    fewer = await held()
    assert fewer.counts == {ada: 20}
    await _whole(service, fewer)

    async with temp_db.write() as connection:
        await merging.let_go(connection, "person", ada)
    stopped = await held()
    assert stopped.counts == {ada: 15, bryn: 5}
    await _whole(service, stopped)


async def test_starters_stand_down_beside_the_pictures_of_the_one_going(
    service: FaceService, store: Store, temp_db: Database, bryn: str
) -> None:
    keeper = await make_person(temp_db, "Neve Alder")
    await known(store, service, keeper, on=2, many=3, origin=FaceOrigin.SEED)
    groups, recognizer = tuning.MATCH_GROUPS, await recognizer_of(service)
    alone = await service._references_for(groups, recognizer)
    assert alone.gallery.starters_only == {keeper}
    hers = alone.gallery.vectors[alone.gallery.people.index(bryn)]

    await _going(temp_db, bryn, keeper)

    held = await service._references_for(groups, recognizer)
    assert held.gallery.people == (keeper,)
    assert held.gallery.starters_only == frozenset()
    assert held.gallery.vectors[0].tolist() == pytest.approx(hers.tolist())


async def test_somebody_being_deleted_is_matched_with_nothing(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
    bryn: str,
) -> None:
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a1=0.95), 1, settings)
    await _going(temp_db, bryn, NOBODY)

    await service.rematch()

    assert (await store.tracks(faces))[faces[0]].person_id is None
    held = await service._references_for(tuning.MATCH_GROUPS, await recognizer_of(service))
    assert held.gallery.people == (ada,)


async def test_no_group_is_named_as_somebody_a_merge_is_moving_rows_to(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
    bryn: str,
) -> None:
    """A No about the one going moves after the pictures, and the merge ends in a re-match."""
    await group(temp_db, store, service, clip.asset.id, toward(a0=0.95), 3, settings)
    await _going(temp_db, bryn, ada)
    assert await service.name_clear_groups() == 0

    async with temp_db.write() as connection:
        await merging.let_go(connection, "person", ada)
    assert await service.name_clear_groups() == 3
