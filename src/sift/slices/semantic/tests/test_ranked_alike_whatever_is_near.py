# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's ranking asks the same of the database whether the nearest files are theirs or not, so
its time says nothing of files they may not see."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest

from sift.kernel.access import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.semantic.kept import MEMORY_SHARE, small_row_bytes
from sift.slices.semantic.kept_files import frames_kept_for, kept_for
from sift.slices.semantic.store import DIMENSION, VectorStore
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration

REVISION = "test-model"
EACH = 200


def _near(axis: int, n: int) -> list[float]:
    values = [0.0] * DIMENSION
    values[axis] = 1.0
    values[2 + n % 50] = 0.001 * (1 + n // 50)
    length = math.sqrt(sum(value * value for value in values))
    return [value / length for value in values]


def _toward(axis: int) -> list[float]:
    values = [0.0] * DIMENSION
    values[axis] = 1.0
    return values


async def _library(
    database: Database, *, small: bool = False
) -> tuple[VectorStore, Viewer, Viewer, set[str]]:
    """Half the files shared with the guest near one axis, the other half near another."""
    await database.initialize_schema()
    guest = await create_user(database, Role.GUEST)
    admin = await create_user(database, Role.ADMIN)
    placed = {root: [new_id() for _ in range(EACH)] for root in ("mine", "theirs")}
    async with database.write() as c:
        for root, ids in placed.items():
            await c.execute(
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)",
                (root, root, f"/library/{root}"),
            )
            for asset_id in ids:
                await c.execute(
                    "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
                    " VALUES (?, ?, 1, 'image', 0)",
                    (asset_id, f"digest-{asset_id}"),
                )
                await c.execute(
                    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                    " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, NULL, ?, ?, 0, 0)",
                    (new_id(), asset_id, root, asset_id, asset_id),
                )
        await c.execute(
            "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect,"
            " created_at) VALUES ('g', 'root', 'mine', ?, 'share', 0)",
            (guest.id,),
        )
    store = VectorStore(database)
    for axis, root in enumerate(("mine", "theirs")):
        for n, asset_id in enumerate(placed[root]):
            await store.put(asset_id, [(0, _near(axis, n))], revision=REVISION)
    if small:
        # Room for both copies a quarter the size, and for neither whole.
        async with database.write() as c:
            await c.execute("UPDATE semantic_counts SET files = ?", (2 * EACH,))
        store.keep_within((4 * EACH + 1) * small_row_bytes(DIMENSION) * MEMORY_SHARE)
    await store.nearest(_toward(0), revision=REVISION, limit=1)
    await store.nearest_files(_toward(0), revision=REVISION, limit=1)
    for kept in (frames_kept_for(database), kept_for(database)):
        if kept._loading is not None:
            await kept._loading
        assert kept._held is not None and (kept._held.number is np.int8) is small
    return store, guest, admin, set(placed["mine"])


async def _asked(
    database: Database, monkeypatch: pytest.MonkeyPatch, rank: Any
) -> tuple[list[str], list[str]]:
    """The statements one ranking runs, and the files it found."""
    asked: list[str] = []
    reads = database.fetch_all

    async def reading(sql: Any, *args: Any) -> Any:
        asked.append(str(getattr(sql, "sql", sql)))
        return await reads(sql, *args)

    monkeypatch.setattr(database, "fetch_all", reading)
    try:
        found = await rank()
    finally:
        monkeypatch.setattr(database, "fetch_all", reads)
    return asked, [one.asset_id if hasattr(one, "asset_id") else one[0] for one in found]


@pytest.mark.parametrize("small", [False, True])
@pytest.mark.parametrize("by_file", [False, True])
async def test_a_guest_asks_the_same_whether_the_nearest_are_theirs(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch, by_file: bool, small: bool
) -> None:
    store, guest, admin, mine = await _library(temp_db, small=small)

    def rank(axis: int, viewer: Viewer) -> Any:
        if by_file:
            return lambda: store.nearest_files(
                _toward(axis), revision=REVISION, limit=50, asker=viewer
            )
        # Frames are asked for eight to a file: five files outnumber nothing hidden here.
        return lambda: store.nearest(_toward(axis), revision=REVISION, limit=5, asker=viewer)

    theirs_near = await _asked(temp_db, monkeypatch, rank(1, guest))
    mine_near = await _asked(temp_db, monkeypatch, rank(0, guest))

    assert theirs_near[0] == mine_near[0]
    assert len(theirs_near[1]) == len(mine_near[1]) == (50 if by_file else 5)
    assert set(theirs_near[1]) <= mine and set(mine_near[1]) <= mine
    found = await _asked(temp_db, monkeypatch, rank(0, admin))
    assert found[1] == mine_near[1]
