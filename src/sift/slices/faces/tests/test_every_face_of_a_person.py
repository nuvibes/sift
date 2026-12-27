# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person's faces screen reaches every face the person has, however many: the total is exact and
the last page is the oldest faces."""

from __future__ import annotations

import pytest

from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.slices.faces.models import Attribution
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import NAMES_THE_FILE, Store
from sift.slices.faces.tests.conftest import make_person
from sift.slices.faces.tests.test_groups_may_be import (  # noqa: F401 (fixtures, by name)
    admin,
    clip,
    group,
    library,
    toward,
)

pytestmark = pytest.mark.integration

MANY = 5_010


@pytest.fixture
async def crowded(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
) -> tuple[str, str]:
    """Somebody with one confirmed face and `MANY` older ones Sift recognized; the oldest's id."""
    person = await make_person(temp_db, "Ada Lovelace")
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 1, settings)
    await service.confirm(faces[0], person)
    await temp_db.execute(
        "UPDATE face_tracks SET attributed_at = ? WHERE id = ?", (MANY + 1, faces[0])
    )
    await temp_db.execute(
        "WITH RECURSIVE numbered(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM numbered WHERE n < ?)"
        " INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
        " person_id, confidence, attribution, named_by, attributed_at, created_at)"
        " SELECT printf('many%05d', n), ?, 0, 0, 1, 1.0, ?, 0.7, 'matched', 'sift', n, 0"
        " FROM numbered",
        (MANY, clip.asset.id, person),
    )
    return person, "many00001"


async def test_the_last_page_holds_the_oldest_faces_and_the_total_is_every_face(
    service: FaceService,
    admin: Viewer,  # noqa: F811
    crowded: tuple[str, str],
) -> None:
    person, oldest = crowded

    first = await service.identified_for(admin, person, limit=60, attributions=NAMES_THE_FILE)
    last = await service.identified_for(
        admin, person, limit=60, offset=4_980, attributions=NAMES_THE_FILE
    )

    assert first.total == last.total == MANY + 1
    assert (first.matched, first.confirmed) == (MANY, 1)
    assert first.items[0].attribution is Attribution.CONFIRMED
    assert len(last.items) == MANY + 1 - 4_980
    assert last.items[-1].track_id == oldest


async def test_the_oldest_face_has_its_place_on_the_screen(
    service: FaceService,
    admin: Viewer,  # noqa: F811
    crowded: tuple[str, str],
) -> None:
    person, oldest = crowded

    assert await service.position_of_appearance(admin, person, oldest) == MANY
