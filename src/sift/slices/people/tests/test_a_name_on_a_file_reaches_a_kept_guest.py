# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person put on a file changes what a guest kept from that person may see: the guest's browser
forgets every picture it holds in the write that names the file, and nobody else's does."""

from __future__ import annotations

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel.access import Effect, ObjectType, Repository
from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.kernel.tests.cards_beside_walls import settled
from sift.slices.people.service import PeopleService
from sift.testing.fixtures import create_user, hide
from sift.testing.writes import some_files


async def _stamp(database: Database, user_id: str) -> int:
    row = await database.fetch_one("SELECT cache_stamp FROM users WHERE id = ?", (user_id,))
    assert row is not None
    return int(row["cache_stamp"])


async def _wall(access: Repository, viewer: Viewer) -> set[str]:
    return {one.asset.id for one in (await access.visible_assets(viewer, limit=10)).items}


async def test_a_guest_kept_from_a_person_forgets_the_pictures_of_a_file_given_to_her(
    temp_db: Database, access: Repository
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    kept_out = await create_user(temp_db, Role.GUEST)
    hid_her = await create_user(temp_db, Role.GUEST)
    bystander = await create_user(temp_db, Role.GUEST)
    service = PeopleService(temp_db, access)
    ada = (await service.create_person(admin, "Ada Lovelace", notes=None)).id
    (asset_id,) = await some_files(temp_db, 1)
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES ('r', 'R', '/r', 0)"
        )
        await connection.execute(
            "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename,"
            " first_seen_at, last_seen_at) VALUES ('at', ?, 'r', 'a.jpg', 'a.jpg', 0, 0)",
            (asset_id,),
        )
    guests = (kept_out, hid_her, bystander)
    for guest in guests:
        await access.grant(ObjectType.GLOBAL, None, guest.id, Effect.SHARE)
    await access.grant(ObjectType.PERSON, ada, kept_out.id, Effect.RESTRICT)
    await hide(temp_db, "person", ada, hid_her.id)
    await settled(temp_db)
    assert [await _wall(access, one) for one in guests] == [{asset_id}] * 3
    before = [await _stamp(temp_db, one.id) for one in guests]

    await service.assign([asset_id], [ada], actor=Actor.user(admin.id))

    after = [await _stamp(temp_db, one.id) for one in guests]
    assert after == [before[0] + 1, before[1] + 1, before[2]]
    await settled(temp_db)
    assert [await _wall(access, one) for one in guests] == [set(), set(), {asset_id}]
