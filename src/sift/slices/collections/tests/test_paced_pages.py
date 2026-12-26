# SPDX-License-Identifier: AGPL-3.0-or-later
"""Adding to and taking from a Collection is written a paced page per write, so a dropped link or a
Stash migration of thousands never holds the one writer for long, and a run cut short between
pages is finished by running it again."""

from __future__ import annotations

import pytest

from sift.kernel.access import Repository
from sift.kernel.access.viewer import Role
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ledger import Actor
from sift.slices.collections import service as collections
from sift.testing.fixtures import create_user
from sift.testing.writes import Writes, count_of, pages, some_files

pytestmark = [pytest.mark.integration]

FILES = 7
PAGE = 2
_HELD = "SELECT COUNT(*) AS n FROM collection_items WHERE collection_id = ?"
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
        collections, "PagePacer", lambda _first, **_more: PagePacer(PAGE, most=PAGE, least=PAGE)
    )


async def _shelf(
    database: Database, access: Repository
) -> tuple[collections.CollectionService, str, list[str], Actor]:
    owner = await create_user(database, Role.ADMIN)
    actor = Actor.user(owner.id)
    service = collections.CollectionService(database, access)
    made = await service.create("Shelf", owner_id=owner.id, actor=actor)
    return service, made.id, await some_files(database, FILES), actor


async def test_an_add_is_a_write_per_page_with_the_one_write_result(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, shelf, files, actor = await _shelf(temp_db, access)
    writes = Writes(temp_db, monkeypatch)

    assert await service.add(shelf, files, actor=actor) == FILES

    assert writes.opened == pages(FILES, PAGE)
    assert await count_of(temp_db, _HELD, (shelf,)) == FILES
    assert await count_of(temp_db, _NAMED, ("linked",)) == FILES
    assert await count_of(temp_db, _ACTS, ("linked",)) == 1


async def test_an_add_cut_short_between_pages_is_finished_by_the_next(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, shelf, files, actor = await _shelf(temp_db, access)
    writes = Writes(temp_db, monkeypatch)
    writes.fail_at = 2

    with pytest.raises(RuntimeError):
        await service.add(shelf, files, actor=actor)
    assert await count_of(temp_db, _HELD, (shelf,)) == PAGE

    writes.fail_at = 0
    assert await service.add(shelf, files, actor=actor) == FILES - PAGE
    assert await count_of(temp_db, _HELD, (shelf,)) == FILES
    assert await count_of(temp_db, _NAMED, ("linked",)) == FILES
    assert await count_of(temp_db, _ACTS, ("linked",)) == 2


async def test_a_removal_is_a_write_per_page_and_resumes(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, shelf, files, actor = await _shelf(temp_db, access)
    await service.add(shelf, files, actor=actor)
    writes = Writes(temp_db, monkeypatch)
    writes.fail_at = 2

    with pytest.raises(RuntimeError):
        await service.remove(shelf, files, actor=actor)
    assert await count_of(temp_db, _HELD, (shelf,)) == FILES - PAGE

    writes.fail_at = 0
    writes.opened = 0
    assert await service.remove(shelf, files, actor=actor) == FILES - PAGE
    assert writes.opened == pages(FILES, PAGE)
    assert await count_of(temp_db, _HELD, (shelf,)) == 0
    assert await count_of(temp_db, _NAMED, ("unlinked",)) == FILES
    # The cut press and the one that finished it: two acts, each naming the files it wrote.
    assert await count_of(temp_db, _ACTS, ("unlinked",)) == 2
