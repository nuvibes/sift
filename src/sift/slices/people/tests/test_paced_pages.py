# SPDX-License-Identifier: AGPL-3.0-or-later
"""People put on files, and files filed under or taken off a Site, are written a paced page of
files per write, so a selection or a dropped link of thousands never holds the one writer for
long, and a run cut short between pages is finished by the next."""

from __future__ import annotations

import pytest

from sift.kernel.access import Repository
from sift.kernel.access.viewer import Role
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ledger import Actor
from sift.slices.people import service_files
from sift.slices.people.service import PeopleService
from sift.testing.fixtures import create_user
from sift.testing.writes import Writes, count_of, pages, some_files

pytestmark = [pytest.mark.integration]

FILES = 7
PAGE = 2
_ON = "SELECT COUNT(*) AS n FROM asset_people WHERE person_id = ?"
_FILED = (
    "SELECT COUNT(DISTINCT aa.asset_id) AS n FROM asset_usernames aa"
    " JOIN usernames u ON u.id = aa.username_id JOIN sites s ON s.id = u.site_id WHERE s.name = ?"
)
# The files the acts of a verb name: one act per press, every file it wrote a subject of it.
_NAMED = (
    "SELECT COUNT(*) AS n FROM workbench_decision_subjects s"
    " JOIN workbench_decisions d ON d.id = s.decision_id WHERE d.verb = ? AND s.kind = 'asset'"
)
_ACTS = "SELECT COUNT(*) AS n FROM workbench_decisions WHERE verb = ?"


@pytest.fixture(autouse=True)
def _small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same pages however slow the disk: a slow write would shrink the next one."""
    monkeypatch.setattr(
        service_files, "PagePacer", lambda _first, **_more: PagePacer(PAGE, most=PAGE, least=PAGE)
    )


async def test_a_person_on_many_files_is_a_write_per_page_and_resumes(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    actor = Actor.user(admin.id)
    service = PeopleService(temp_db, access)
    person = await service.create_person(admin, "Bryn Calloway", notes=None)
    files = await some_files(temp_db, FILES)
    writes = Writes(temp_db, monkeypatch)
    writes.fail_at = 2

    with pytest.raises(RuntimeError):
        await service.assign(files, [person.id], actor=actor)
    assert await count_of(temp_db, _ON, (person.id,)) == PAGE

    writes.fail_at = 0
    writes.opened = 0
    assert await service.assign(files, [person.id], actor=actor) == FILES - PAGE
    assert writes.opened == pages(FILES, PAGE)
    assert await count_of(temp_db, _ON, (person.id,)) == FILES
    assert await count_of(temp_db, _NAMED, ("linked",)) == FILES
    assert await count_of(temp_db, _ACTS, ("linked",)) == 2


async def test_files_under_a_site_are_a_write_per_page_and_resume(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    actor = Actor.user(admin.id)
    service = PeopleService(temp_db, access)
    files = await some_files(temp_db, FILES)
    writes = Writes(temp_db, monkeypatch)
    writes.fail_at = 2

    with pytest.raises(RuntimeError):
        await service.file_under_sites(files, ["Elmfield"], actor=actor)
    assert await count_of(temp_db, _FILED, ("Elmfield",)) == PAGE

    writes.fail_at = 0
    writes.opened = 0
    # The page written before the failure is on the Site already.
    assert await service.file_under_sites(files, ["Elmfield"], actor=actor) == files[PAGE:]
    assert writes.opened == pages(FILES, PAGE)
    assert await count_of(temp_db, _FILED, ("Elmfield",)) == FILES

    row = await temp_db.fetch_one("SELECT id FROM sites WHERE name = ?", ("Elmfield",))
    assert row is not None
    writes.opened = 0
    assert await service.unfile_from_sites(files, [str(row["id"])], actor=actor) == files
    assert writes.opened == pages(FILES, PAGE)
    assert await count_of(temp_db, _FILED, ("Elmfield",)) == 0
    # A press is one act naming the files it changed, the filing and the unfiling alike.
    assert await count_of(temp_db, _NAMED, ("filed",)) == FILES
    assert await count_of(temp_db, _ACTS, ("filed",)) == 2
    assert await count_of(temp_db, _NAMED, ("unlinked",)) == FILES
    assert await count_of(temp_db, _ACTS, ("unlinked",)) == 1
