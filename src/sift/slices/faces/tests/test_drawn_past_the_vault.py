# SPDX-License-Identifier: AGPL-3.0-or-later
"""A card draws the faces this viewer may see, past the ones a shut vault holds back.

A group's first faces and a person's surest proposal can all sit on a file in the vault. The card
is then drawn from the faces after them, never from the held-back ones and never left short."""

from __future__ import annotations

from dataclasses import replace

import pytest

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.viewer import Concealment
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.faces import recognize
from sift.slices.faces.models import Vector
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import make_person
from sift.slices.faces.tests.test_groups_may_be import (  # noqa: F401 (fixtures, by name)
    admin,
    clip,
    library,
    pictures,
    recognizer_of,
    toward,
)
from sift.slices.faces.tests.test_kept_cards import _proposal

pytestmark = pytest.mark.integration


async def _faces_on(
    temp_db: Database, service: FaceService, asset_id: str, middle: Vector, quality: float
) -> list[str]:
    """Three unnamed faces on one file, each described by `middle`, all of one clearness."""
    await temp_db.execute(
        "INSERT INTO face_scans (asset_id, status, depth, coverage, frames_sampled, track_count, "
        "identified_count, detector, recognizer, settings_digest, scanned_at) "
        "VALUES (?, 'none_identified', 'fast', 1.0, 1, 1, 0, 'test-detector', ?, 'abcd', 0) "
        "ON CONFLICT(asset_id) DO NOTHING",
        (asset_id, await recognizer_of(service)),
    )
    tracks: list[str] = []
    for _one in range(3):
        track_id = new_id()
        await temp_db.execute(
            "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, "
            "created_at) VALUES (?, ?, 0, 0, 1, ?, 0)",
            (track_id, asset_id, quality),
        )
        await temp_db.execute(
            "INSERT INTO face_detections (id, track_id, timestamp_ms, box_x, box_y, box_w, box_h, "
            "score, quality, crop_path, crop_digest, embedding, created_at) "
            "VALUES (?, ?, 0, 0, 0, 64, 64, 0.9, ?, ?, ?, ?, 0)",
            (
                f"{track_id}D",
                track_id,
                quality,
                f"detected/{track_id}.jpg",
                track_id,
                recognize.pack(middle),
            ),
        )
        tracks.append(track_id)
    return tracks


async def test_a_group_whose_first_faces_are_in_the_vault_is_drawn_from_the_rest(
    service: FaceService,
    store: Store,
    access: Repository,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    other_clip: Ingested,
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")
    await pictures(store, service, person, 0)
    middle = toward(a0=0.8)
    clearest = await _faces_on(temp_db, service, clip.asset.id, middle, 0.9)
    plainer = await _faces_on(temp_db, service, other_clip.asset.id, middle, 0.5)
    (pile,) = await store.add_piles([(middle, clearest + plainer)])
    [before], _total = await service.groups_that_may_be(
        admin, limit=50, offset=0, faces_per_group=3
    )
    assert sorted(face.track_id for face in before.groups[0].faces) == sorted(clearest)

    assert await access.set_asset_vault(replace(admin, show_hidden=True), clip.asset.id, vault=True)
    [card], _total = await service.groups_that_may_be(admin, limit=50, offset=0, faces_per_group=3)

    [drawn] = card.groups
    assert drawn.pile_id == pile
    assert drawn.size == 3
    assert sorted(face.track_id for face in drawn.faces) == sorted(plainer)
    assert {face.asset_id for face in drawn.faces} == {other_clip.asset.id}


async def test_a_surest_proposal_drawn_locked_is_passed_over_for_the_next_one(
    service: FaceService,
    access: Repository,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    other_clip: Ingested,
    admin: Viewer,  # noqa: F811
) -> None:
    """A viewer whose vault shows locked tiles is still not shown who is on one: the card leads
    with her surest face she may be told about."""
    ada = await make_person(temp_db, "Ada Lovelace")
    behind = await _proposal(temp_db, clip.asset.id, ada, 0.9)
    open_one = await _proposal(temp_db, other_clip.asset.id, ada, 0.6)
    assert await access.set_asset_vault(replace(admin, show_hidden=True), clip.asset.id, vault=True)
    tiles = replace(admin, concealment=Concealment.PLACEHOLDER)

    rows, total = await service.look_alikes(tiles, limit=50, offset=0, faces_per_card=50)

    assert total == 1
    [(person_id, _name, _size, _sure, faces)] = rows
    assert person_id == ada
    assert [face.track_id for face in faces] == [open_one]
    assert behind not in {face.track_id for face in faces}
