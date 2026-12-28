# SPDX-License-Identifier: AGPL-3.0-or-later
"""A No where nothing is recording, where the faces have gone, and where starters stood down."""

from __future__ import annotations

import json
from collections.abc import Sequence

import pytest

import sift.slices.workbench.schema  # noqa: F401 (its tables hold the receipts)
from sift.kernel.access import Viewer
from sift.kernel.db import Connection, Database
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import person_vector, reject_named
from sift.slices.faces.tests.test_a_no_over_a_run import (  # noqa: F401 (fixtures, by name)
    FACES,
    _named,
    _receipts,
    admin,
    bryn,
    written,
)
from sift.slices.workbench.store import Store as WorkbenchStore

pytestmark = pytest.mark.integration


async def _hers(temp_db: Database, person: str) -> list[str]:
    rows = await temp_db.fetch_all(
        "SELECT id FROM face_tracks WHERE person_id = ? ORDER BY id", (person,)
    )
    return [str(row["id"]) for row in rows]


async def _refused(temp_db: Database, person: str) -> int:
    row = await temp_db.fetch_one(
        "SELECT COUNT(*) AS n FROM face_rejections WHERE person_id = ?", (person,)
    )
    assert row is not None
    return int(row["n"])


async def test_a_no_with_nothing_recording_still_refuses_and_names_no_receipt(
    temp_db: Database,
    service: FaceService,
    admin: Viewer,  # noqa: F811
    bryn: str,  # noqa: F811
) -> None:
    service._recorder = None
    first, *rest = await _hers(temp_db, bryn)

    one = await service.refuse_face(admin, first, bryn)
    run = await reject_named(service, admin, bryn)

    assert (one.changed, one.decision_id) == (1, "")
    assert (run.changed, run.decision_id) == (len(rest), "")
    assert await _named(temp_db, bryn) == 0 and await _refused(temp_db, bryn) == FACES


async def test_a_no_over_faces_that_have_gone_since_changes_nothing_and_writes_no_line(
    temp_db: Database,
    service: FaceService,
    admin: Viewer,  # noqa: F811
    written: WorkbenchStore,  # noqa: F811
    bryn: str,  # noqa: F811
) -> None:
    standing = await service.standing_to_refuse(admin, bryn, named=True)
    await temp_db.execute("DELETE FROM face_tracks WHERE person_id = ?", (bryn,))

    done = await service.refuse_standing(admin, bryn, standing)

    assert (done.changed, done.decision_id) == (0, "")
    assert await _receipts(written) == [] and await _refused(temp_db, bryn) == 0


async def test_a_page_passes_over_a_face_that_has_gone_and_its_receipt_names_the_rest(
    temp_db: Database,
    store: Store,
    bryn: str,  # noqa: F811
) -> None:
    here, gone = (await _hers(temp_db, bryn))[:2]
    await temp_db.execute("DELETE FROM face_tracks WHERE id = ?", (gone,))
    noted: list[list[str]] = []

    async def receipt(
        _connection: Connection, refused: Sequence[str], _went: Sequence[dict[str, object]]
    ) -> None:
        noted.append(list(refused))

    assert await store.refuse_page(bryn, [here, gone], {}, receipt=receipt) == [here]
    assert noted == [[here]] and await _refused(temp_db, bryn) == 1


async def test_a_run_says_which_starters_it_stood_down(
    temp_db: Database,
    service: FaceService,
    store: Store,
    admin: Viewer,  # noqa: F811
    written: WorkbenchStore,  # noqa: F811
    bryn: str,  # noqa: F811
) -> None:
    recognizer = (await service.configuration()).recognizer
    starters = [
        await store.add_reference(
            bryn,
            vector=person_vector(0, index),
            quality=0.9,
            crop=f"starter {index}".encode(),
            origin=FaceOrigin.SEED,
            recognizer=recognizer,
            source="FansDB",
        )
        for index in range(2)
    ]
    standing = await service.standing_to_refuse(admin, bryn, named=True)

    done = await service.refuse_standing(admin, bryn, standing[:3])

    receipt = await written.decision(done.decision_id)
    assert receipt is not None
    stood_down = sorted({one for one in starters if one} - set(await store.starters_in_use(bryn)))
    assert stood_down and json.loads(receipt.payload).get("starters") == stood_down


async def test_a_no_over_a_face_already_refused_as_her_leaves_her_starters_in_use(
    temp_db: Database,
    service: FaceService,
    store: Store,
    admin: Viewer,  # noqa: F811
    written: WorkbenchStore,  # noqa: F811
    bryn: str,  # noqa: F811
) -> None:
    starter = await store.add_reference(
        bryn,
        vector=person_vector(0, 1),
        quality=0.9,
        crop=b"starter",
        origin=FaceOrigin.SEED,
        recognizer=(await service.configuration()).recognizer,
        source="FansDB",
    )
    standing = await service.standing_to_refuse(admin, bryn, named=True)
    await temp_db.execute(
        "INSERT INTO face_rejections (track_id, person_id, created_at) VALUES (?, ?, 1)",
        (standing[0].track_id, bryn),
    )

    done = await service.refuse_standing(admin, bryn, standing[:1])

    receipt = await written.decision(done.decision_id)
    assert done.changed == 1 and receipt is not None
    assert "starters" not in json.loads(receipt.payload)
    assert await store.starters_in_use(bryn) == [starter]
