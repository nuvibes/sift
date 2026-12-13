# SPDX-License-Identifier: AGPL-3.0-or-later
"""The People with reference faces one viewer may be shown, paged in one statement
(`known_people_page`): the same people, numbers and pictures as the roster held to the People
wall, for an admin, a guest shown one folder and a guest shown none; and its cost growing with the
people known, never with their square."""

from __future__ import annotations

from pathlib import Path

import pytest

import sift.slices.faces.schema  # noqa: F401
from sift.kernel.access import Repository, Role
from sift.kernel.access.repository.read_people import KnownPeoplePage
from sift.kernel.access.viewer import Viewer
from sift.kernel.content import ContentStore
from sift.kernel.db import Database, StatementRun, statement_budget
from sift.kernel.ids import new_id
from sift.slices.faces.store import Store
from sift.testing import library
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.anyio

_NAMES = (
    "Ada Lumen",
    "Bryn Calloway",
    "Cassia Lynn",
    "Marlo Venn",
    "Elina Sorrel",
    "Fenn Marchetti",
)


async def _known(database: Database, people: int, *, seed: int = 0) -> list[str]:
    """`people` people, each on one file of one of two folders, with reference faces: one has
    starters only, one is kept on this machine, one has no file at all."""
    root, folders = new_id(), [new_id(), new_id()]
    ids = [new_id() for _ in range(people)]
    async with database.write() as connection:
        await connection.execute(library._INSERT_ROOT, (root, "Pictures", "/pictures"))
        await connection.execute(library._INSERT_FOLDER, (folders[0], root, "Pictures"))
        await connection.execute(
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
            " VALUES (?, ?, ?, 'Other', 'Other')",
            (folders[1], root, folders[0]),
        )
        for at, person in enumerate(ids):
            name = f"{_NAMES[(at + seed) % len(_NAMES)]} {at:04d}"
            await connection.execute(
                "INSERT INTO people (id, name, name_sort, created_at, keep_local)"
                " VALUES (?, ?, ?, 0, ?)",
                (person, name, name.split()[-1] if at % 4 == 0 else None, int(at % 5 == 1)),
            )
            refs = [("confirmed" if at % 3 else "seed", new_id()) for _ in range(1 + at % 3)]
            for origin, ref in refs:
                await connection.execute(
                    "INSERT INTO face_references (id, person_id, crop_digest, embedding, quality,"
                    " origin, recognizer, created_at) VALUES (?, ?, ?, x'00', 1.0, ?, 'm', 0)",
                    (ref, person, ref, origin),
                )
            if at % 7 == 6:
                continue
            asset, file = new_id(), f"{at:05d}.jpg"
            await connection.execute(library._INSERT_ASSET, (asset, f"d-{asset}", 1, file, file))
            await connection.execute(
                library._INSERT_ASSET_LOCATION,
                (new_id(), asset, root, folders[at % 2], file, file),
            )
            await connection.execute(
                "INSERT INTO asset_people (asset_id, person_id, decided_at) VALUES (?, ?, 0)",
                (asset, person),
            )
        await connection.execute("UPDATE assets SET media_type = 'image'")
    return ids


async def _as_before(
    access: Repository, store: Store, viewer: Viewer, name: str, offset: int, limit: int | None
) -> KnownPeoplePage:
    """The roster held to the People wall, paged in Python: what the route answered before."""
    listed = await store.roster(name)
    shown = await access.visible_people(viewer, [one[0] for one in listed])
    matching = [one for one in listed if one[0] in shown]
    found = matching[offset:] if limit is None else matching[offset : offset + limit]
    return KnownPeoplePage(
        people=[(shown[person], faces, starters) for person, _, faces, starters in found],
        total=len(matching),
        shareable=sum(
            1
            for person, _, faces, _ in matching
            if faces > 0 and not (shown[person].keep_local or shown[person].keep_from_swaps)
        ),
    )


async def test_the_page_answers_as_the_roster_held_to_the_wall_did(
    temp_db: Database, tmp_path: Path
) -> None:
    await temp_db.initialize_schema()
    ids = await _known(temp_db, 24)
    access = Repository(temp_db, ContentStore(temp_db, None))  # type: ignore[arg-type]
    store = Store(temp_db, data_dir=tmp_path)
    admin = await create_user(temp_db, Role.ADMIN)
    shown_one = await create_user(temp_db, Role.GUEST)
    shown_none = await create_user(temp_db, Role.GUEST)
    folder = await temp_db.fetch_one("SELECT id FROM folders WHERE rel_path = ''", ())
    assert folder is not None
    async with temp_db.write() as connection:
        await connection.execute(library._INSERT_SHARE, (new_id(), folder["id"], shown_one.id))
        await connection.execute(*library.hidden_row("person", ids[2], admin.id))

    asked = 0
    for viewer in (admin, shown_one, shown_none):
        for name in ("", "a", "Venn", "nobody"):
            for offset, limit in ((0, None), (0, 5), (3, 4), (40, 5)):
                new = await access.known_people_page(viewer, name=name, offset=offset, limit=limit)
                old = await _as_before(access, store, viewer, name, offset, limit)
                assert new == old, (viewer.role, name, offset, limit)
                asked += bool(new.people)
    # The answers are not all empty: each viewer and name above lists somebody somewhere.
    assert asked > 12


async def _steps_of_a_page(tmp_path: Path, people: int) -> int:
    heard: list[StatementRun] = []
    database = Database(tmp_path / f"known-{people}.sqlite3", readers=1)
    statement_budget().heard = heard
    try:
        await database.connect()
        await database.initialize_schema()
        await _known(database, people)
        admin = await create_user(database, Role.ADMIN)
        access = Repository(database, ContentStore(database, None))  # type: ignore[arg-type]
        before = len(heard)
        page = await access.known_people_page(admin, offset=0, limit=10)
        assert (len(page.people), page.total) == (10, people)
        return sum(run.steps for run in heard[before:])
    finally:
        statement_budget().heard = None
        await database.close()


async def test_a_page_costs_steps_in_step_with_the_people_known(tmp_path: Path) -> None:
    few = await _steps_of_a_page(tmp_path, 150)
    twice = await _steps_of_a_page(tmp_path, 300)
    # Twice the people, about twice the steps; per pair of people, it would be four times.
    assert twice < few * 2.6, (few, twice)
