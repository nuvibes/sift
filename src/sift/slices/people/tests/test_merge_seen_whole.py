# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large merge between two of its pages: a file names the one kept, person or Site, whether
its page has landed or not, a run cut short ends as one never stopped, and the grants naming the
one going are forgotten once its files have moved, never in the press."""

from __future__ import annotations

from typing import Any

import pytest

from sift.kernel.access import Repository
from sift.kernel.access.viewer import Role
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.slices.people import merge, merge_paged, site_merge
from sift.slices.people.merge_paged import PERSON, SITE
from sift.slices.people.service import PeopleService
from sift.testing.fixtures import create_user
from sift.testing.writes import Writes, count_of, some_files

pytestmark = [pytest.mark.integration]

FILES = 7
SHARED = 2
PAGE = 2
_SOURCED = "UPDATE asset_people SET source = 'filename' WHERE person_id = ? AND asset_id = ?"
_ROWS_ON = "SELECT asset_id, source FROM asset_people WHERE person_id = ? ORDER BY asset_id"
_ALIASES = "SELECT alias FROM people_aliases WHERE person_id = ? ORDER BY alias"
_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, ?, ?, ?, 'share', 0)"
)
_GRANTS_ON = "SELECT COUNT(*) AS n FROM acl_grants WHERE object_id = ?"
_PEOPLE = "SELECT COUNT(*) AS n FROM people WHERE id = ?"


@pytest.fixture(autouse=True)
def _small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(merge_paged, "PAGE_FIRST", PAGE)
    monkeypatch.setattr(merge_paged, "PAGE_MOST", PAGE)
    monkeypatch.setattr(merge_paged, "ACTS_LEAST", 1)


async def _moved(_rows: int) -> None:
    return None


class _Pair:
    """Somebody on every file and somebody on the first two of them, one going into the other.
    The one going was put on the last file by a pass, and on the first by a pass where the one
    kept was put there by hand; on the second a pass put the one kept and a person the one going."""

    def __init__(self, service: PeopleService, admin: Any, going: str, kept: str) -> None:
        self.service = service
        self.admin = admin
        self.going = going
        self.kept = kept
        self.actor = Actor.user(admin.id)


async def _pair(
    database: Database, access: Repository, files: list[str], names: tuple[str, str], admin: Any
) -> _Pair:
    service = PeopleService(database, access)
    going = await service.create_person(admin, names[0], notes=None)
    kept = await service.create_person(admin, names[1], notes=None)
    actor = Actor.user(admin.id)
    await service.assign(files, [going.id], actor=actor)
    await service.assign(files[:SHARED], [kept.id], actor=actor)
    async with database.write() as connection:
        await connection.execute(_SOURCED, (going.id, files[0]))
        await connection.execute(_SOURCED, (going.id, files[-1]))
        await connection.execute(_SOURCED, (kept.id, files[1]))
    return _Pair(service, admin, going.id, kept.id)


async def _cut_after(
    database: Database,
    access: Repository,
    pair: _Pair,
    monkeypatch: pytest.MonkeyPatch,
    pages: int,
) -> Writes:
    """The press, then a run that stops once `pages` pages have landed."""
    await merge_paged.begin_people(
        database, losing=[pair.going], keeping=pair.kept, actor=pair.actor
    )
    writes = Writes(database, monkeypatch)
    # The first write says whose Hidden held the one going.
    writes.fail_at = pages + 2
    with pytest.raises(RuntimeError):
        await merge_paged.carry_out(database, access, PERSON, pair.kept, moved=_moved)
    writes.fail_at = 0
    return writes


async def test_a_file_names_the_one_kept_whether_its_page_has_landed_or_not(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    files = await some_files(temp_db, FILES)
    pair = await _pair(temp_db, access, files, ("Bryn C", "Bryn Calloway"), admin)

    await _cut_after(temp_db, access, pair, monkeypatch, pages=1)

    # One page landed: some files are still the one going's, and none says so.
    left = await temp_db.fetch_all(_ROWS_ON, (pair.going,))
    assert 0 < len(left) < FILES
    for one in files:
        named = [person.id for person in await pair.service.people_of(admin, one)]
        assert named == [pair.kept]
    # A pass put the one going on the last file, so the one kept reads as put there by it; on
    # the first file somebody put the one kept there by hand, and that stands.
    assert files[-1] in {str(row["asset_id"]) for row in left}
    last = await pair.service.automatic_on(files[-1])
    assert {who: one.source for who, one in last.items()} == {pair.kept: "filename"}
    assert await pair.service.automatic_on(files[0]) == {}


async def test_a_merge_cut_short_and_finished_ends_as_one_never_stopped(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    files = await some_files(temp_db, FILES)
    paged = await _pair(temp_db, access, files, ("Bryn C", "Bryn Calloway"), admin)
    whole = await _pair(temp_db, access, files, ("Wren H", "Wren Halloway"), admin)

    await _cut_after(temp_db, access, paged, monkeypatch, pages=2)
    assert await merge_paged.carry_out(temp_db, access, PERSON, paged.kept, moved=_moved) == 1
    await merge.merge_many(
        temp_db, access, losing=[whole.going], keeping=whole.kept, actor=whole.actor
    )

    def rows(found: Any) -> list[tuple[Any, ...]]:
        return [tuple(row) for row in found]

    assert rows(await temp_db.fetch_all(_ROWS_ON, (paged.kept,))) == rows(
        await temp_db.fetch_all(_ROWS_ON, (whole.kept,))
    )
    assert len(await temp_db.fetch_all(_ROWS_ON, (paged.kept,))) == FILES
    assert rows(await temp_db.fetch_all(_ALIASES, (paged.kept,))) == [("Bryn C",)]
    assert rows(await temp_db.fetch_all(_ALIASES, (whole.kept,))) == [("Wren H",)]
    for gone in (paged.going, whole.going):
        assert await count_of(temp_db, _PEOPLE, (gone,)) == 0


async def test_the_grants_of_the_one_going_are_forgotten_once_its_files_have_moved(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    guest = await create_user(temp_db, Role.GUEST)
    files = await some_files(temp_db, FILES)
    pair = await _pair(temp_db, access, files, ("Bryn C", "Bryn Calloway"), admin)
    await temp_db.execute(_GRANT, (new_id(), "person", pair.going, guest.id))
    writes = Writes(temp_db, monkeypatch)

    await merge_paged.begin_people(
        temp_db, losing=[pair.going], keeping=pair.kept, actor=pair.actor
    )

    # The press is its one short write: a grant costs by the files it reaches, so it waits.
    assert writes.opened == 1
    assert await count_of(temp_db, _GRANTS_ON, (pair.going,)) == 1
    writes.opened = 0
    writes.fail_at = 3
    with pytest.raises(RuntimeError):
        await merge_paged.carry_out(temp_db, access, PERSON, pair.kept, moved=_moved)
    assert await count_of(temp_db, _GRANTS_ON, (pair.going,)) == 1

    writes.fail_at = 0
    assert await merge_paged.carry_out(temp_db, access, PERSON, pair.kept, moved=_moved) == 1
    assert await count_of(temp_db, _GRANTS_ON, (pair.going,)) == 0
    assert await count_of(temp_db, _PEOPLE, (pair.going,)) == 0


async def _two_sites(database: Database) -> tuple[str, str, str, list[str]]:
    """A Site shared with a guest, three files under its one username, and the Site kept."""
    guest = await create_user(database, Role.GUEST)
    going, kept, username = new_id(), new_id(), new_id()
    files = await some_files(database, 3)
    async with database.write() as connection:
        await connection.execute("INSERT INTO sites (id, name) VALUES (?, ?)", (going, "alphasite"))
        await connection.execute("INSERT INTO sites (id, name) VALUES (?, ?)", (kept, "betasite"))
        await connection.execute(
            "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, 'bryn', 0)",
            (username, going),
        )
        await connection.executemany(
            "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
            [(one, username) for one in files],
        )
        await connection.execute(_GRANT, (new_id(), "site", going, guest.id))
    return going, kept, username, files


async def test_a_site_going_is_read_as_the_one_kept_and_its_grants_go_with_the_task(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    going, kept, username, files = await _two_sites(temp_db)
    writes = Writes(temp_db, monkeypatch)

    await merge_paged.begin_sites(temp_db, losing=[going], keeping=kept, actor=Actor.user(admin.id))

    assert writes.opened == 1
    assert await count_of(temp_db, _GRANTS_ON, (going,)) == 1
    # Nothing has moved yet, and the file already reads as filed under the Site kept.
    filed = await PeopleService(temp_db, access).filings_of(files[0])
    assert [(one.site_id, one.site_name, one.username_id) for one in filed] == [
        (kept, "betasite", username)
    ]
    assert await merge_paged.carry_out(temp_db, access, SITE, kept, moved=_moved) == 1
    assert await count_of(temp_db, _GRANTS_ON, (going,)) == 0


async def test_a_small_merge_of_sites_forgets_the_grants_of_the_one_going(
    temp_db: Database, access: Repository
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    going, kept, _username, _files = await _two_sites(temp_db)

    await site_merge.merge_many(
        temp_db, access, losing=[going], keeping=kept, actor=Actor.user(admin.id)
    )

    assert await count_of(temp_db, _GRANTS_ON, (going,)) == 0
    assert await count_of(temp_db, "SELECT COUNT(*) AS n FROM sites WHERE id = ?", (going,)) == 0


async def test_a_survivor_removed_part_way_leaves_the_one_going_its_grants(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    guest = await create_user(temp_db, Role.GUEST)
    files = await some_files(temp_db, FILES)
    pair = await _pair(temp_db, access, files, ("Bryn C", "Bryn Calloway"), admin)
    await temp_db.execute(_GRANT, (new_id(), "person", pair.going, guest.id))
    await merge_paged.begin_people(
        temp_db, losing=[pair.going], keeping=pair.kept, actor=pair.actor
    )
    await temp_db.execute("DELETE FROM people WHERE id = ?", (pair.kept,))

    assert await merge_paged.carry_out(temp_db, access, PERSON, pair.kept, moved=_moved) == 0

    # The merge did not happen, so the one going is as it was, shared as it was.
    assert await count_of(temp_db, _PEOPLE, (pair.going,)) == 1
    assert await count_of(temp_db, _GRANTS_ON, (pair.going,)) == 1
