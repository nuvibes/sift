# SPDX-License-Identifier: AGPL-3.0-or-later
"""What every user is shown at each extra copy's place: one answer a folder, given to each copy."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import pytest

from sift.kernel.access import Effect, ObjectType, Repository
from sift.kernel.content.extra_copies import ExtraCopyReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World, hide
from sift.testing.steps import Counted

pytestmark = pytest.mark.anyio


async def _copies(db: Database, root: str, folder: str | None, asset: str, many: int) -> list[str]:
    ids = [new_id() for _ in range(many)]
    for one in ids:
        await db.execute(
            "INSERT INTO asset_locations"
            " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
            " VALUES (?, ?, ?, ?, ?, 'x.mp4', 0, 0)",
            (one, asset, root, folder, f"{one}/x.mp4"),
        )
    return ids


async def test_each_copy_is_given_what_its_own_folder_says_to_every_user(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await access.grant(ObjectType.FOLDER, world.mid, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.FOLDER, world.leaf, actors.guest.id, Effect.RESTRICT)
    await hide(temp_db, "folder", world.other, actors.admin.id)
    places = {
        "top": (world.root, world.top),
        "mid": (world.root, world.mid),
        "leaf": (world.root, world.leaf),
        "other": (world.root_two, world.other),
        "no folder": (world.root, None),
        "no folder, second": (world.root_two, None),
    }
    held = {
        said: await _copies(temp_db, root, folder, world.solo, 3)
        for said, (root, folder) in places.items()
    }
    reads = ExtraCopyReads(temp_db)
    together = await reads.sharing([one for ids in held.values() for one in ids])
    assert len(together) == 18
    said: dict[str, str] = {}
    for place, ids in held.items():
        for one in ids:
            # Asked alone, a copy's place is the only one read: nothing of another reaches it.
            assert (await reads.sharing([one]))[one] == together[one]
        (said[place],) = {together[one] for one in ids}

    def of(place: str) -> dict[str, str]:
        return dict(one.split(":") for one in said[place].split(","))

    admin, guest = actors.admin.id, actors.guest.id
    # Three figures a user: refused there, given it there, hidden there.
    assert of("top") == of("no folder") == {admin: "000", guest: "000"}
    assert of("mid") == {admin: "000", guest: "010"}
    assert of("leaf")[guest][0] == "1"
    assert of("other") == {admin: "001", guest: "000"}
    assert await reads.sharing([]) == {}
    assert await reads.sharing([new_id()]) == {}


async def _steps(db: Database, ids: Sequence[str]) -> int:
    counted: Any = Counted(db.path)
    try:
        await ExtraCopyReads(counted).sharing(ids)
        return int(counted.steps)
    finally:
        counted.connection.close()


async def test_one_more_copy_in_a_folder_is_not_judged_again_for_every_user(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    ids = await _copies(temp_db, world.root, world.leaf, world.solo, 60)
    few, many = await _steps(temp_db, ids[:10]), await _steps(temp_db, ids)
    judged = await _steps(temp_db, ids[:1])
    assert (many - few) / 50 < judged / 4, json.dumps([judged, few, many])
