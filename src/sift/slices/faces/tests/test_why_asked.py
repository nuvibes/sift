# SPDX-License-Identifier: AGPL-3.0-or-later
"""Why each of a person's questions is asked: every asker counted, over the faces this viewer may
be shown, adding up to the number the card asks about."""

from __future__ import annotations

from pathlib import Path

import pytest

from sift.kernel.db import Database
from sift.slices.faces.models import AskedBy
from sift.slices.faces.store import Store
from sift.testing.fixtures import Actors, World, hide

pytestmark = pytest.mark.integration


async def _question(
    temp_db: Database, track: str, asset: str, person: str, by: str | None, confidence: float | None
) -> None:
    await temp_db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, person_id,"
        " attribution, asked_by, confidence, created_at)"
        " VALUES (?, ?, 0, 0, 1, 1.0, ?, 'suggested', ?, ?, 0)",
        (track, asset, person, by, confidence),
    )


async def test_every_asker_is_counted_and_the_counts_are_the_cards_number(
    temp_db: Database, world: World, actors: Actors, tmp_path: Path
) -> None:
    store = Store(temp_db, data_dir=tmp_path)
    admin = actors.admin.id
    for track, asset, by, confidence in (
        ("T-1", world.solo, "match", 0.5),
        ("T-2", world.twin, "match", 0.5),
        ("T-3", world.twin, "box", None),
        ("T-4", world.solo, "undone", 0.5),
        ("T-5", world.solo, "group", None),
        # From before the asker was written down: its number says which.
        ("T-6", world.solo, None, None),
        ("T-7", world.solo, None, 0.5),
    ):
        await _question(temp_db, track, asset, world.person, by, confidence)
    # A settled face is no question, whoever once asked.
    await _question(temp_db, "T-8", world.solo, world.person, "match", 0.5)
    await temp_db.execute("UPDATE face_tracks SET attribution = 'confirmed' WHERE id = 'T-8'")

    async def counted(*, reveal: bool) -> dict[AskedBy, int]:
        found = await store.askers_of([world.person, "nobody"], admin, reveal=reveal)
        assert set(found) == {world.person}
        bands = await store.face_bands(admin, revealed=reveal)
        assert sum(found[world.person].values()) == bands[world.person]["suggested"]
        return found[world.person]

    everyone = {AskedBy.MATCH: 3, AskedBy.GROUP: 2, AskedBy.UNDONE: 1, AskedBy.BOX: 1}
    assert await counted(reveal=False) == everyone
    await hide(temp_db, "asset", world.twin, admin)
    assert await counted(reveal=False) == {AskedBy.MATCH: 2, AskedBy.GROUP: 2, AskedBy.UNDONE: 1}
    assert await counted(reveal=True) == everyone
    assert await store.askers_of([], admin, reveal=True) == {}
