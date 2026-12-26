# SPDX-License-Identifier: AGPL-3.0-or-later
"""A tag put on or taken off many files is written a paced page of files per write, so a dropped
link of thousands never holds the one writer for long, and a run cut short is finished by the
next."""

from __future__ import annotations

import pytest

from sift.kernel.access import Repository
from sift.kernel.access.catalog.made import by_user
from sift.kernel.access.viewer import Role
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ledger import Actor
from sift.slices.tags_ratings import service as tags
from sift.testing.fixtures import create_user
from sift.testing.writes import Writes, count_of, pages, some_files

pytestmark = [pytest.mark.integration]

FILES = 7
PAGE = 2
_ON = "SELECT COUNT(*) AS n FROM asset_tags WHERE tag_id = ?"
# The files the acts of a verb name: one act per press, every file it wrote a subject of it.
_NAMED = (
    "SELECT COUNT(*) AS n FROM workbench_decision_subjects s"
    " JOIN workbench_decisions d ON d.id = s.decision_id WHERE d.verb = ? AND s.kind = 'asset'"
)
_ACTS = "SELECT COUNT(*) AS n FROM workbench_decisions WHERE verb = ?"
_TOUCHED = "SELECT COALESCE(MIN(touched), 0) AS n FROM workbench_decisions WHERE verb = ?"


@pytest.fixture(autouse=True)
def _small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same pages however slow the disk: a slow write would shrink the next one."""
    monkeypatch.setattr(
        tags, "PagePacer", lambda _first, **_more: PagePacer(PAGE, most=PAGE, least=PAGE)
    )


async def test_a_tag_on_many_files_is_a_write_per_page_and_resumes(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await create_user(temp_db, Role.ADMIN)
    actor = Actor.user(owner.id)
    service = tags.TagService(temp_db, access)
    tag = await service.create("Dusk", made=by_user(owner.id))
    files = await some_files(temp_db, FILES)
    writes = Writes(temp_db, monkeypatch)
    writes.fail_at = 2

    with pytest.raises(RuntimeError):
        await service.assign(files, [tag.id], add=True, actor=actor)
    assert await count_of(temp_db, _ON, (tag.id,)) == PAGE
    # Cut short: its one act names the files it wrote and counts them, no more.
    assert await count_of(temp_db, _NAMED, ("linked",)) == PAGE
    assert await count_of(temp_db, _TOUCHED, ("linked",)) == PAGE

    writes.fail_at = 0
    writes.opened = 0
    assert await service.assign(files, [tag.id], add=True, actor=actor) == FILES - PAGE
    assert writes.opened == pages(FILES, PAGE)
    assert await count_of(temp_db, _ON, (tag.id,)) == FILES
    assert await count_of(temp_db, _NAMED, ("linked",)) == FILES

    assert await service.assign(files, [tag.id], add=False, actor=actor) == FILES
    assert await count_of(temp_db, _ON, (tag.id,)) == 0
    assert await count_of(temp_db, _NAMED, ("unlinked",)) == FILES
    # Each press is one act, however many pages it took.
    assert await count_of(temp_db, _ACTS, ("linked",)) == 2
    assert await count_of(temp_db, _ACTS, ("unlinked",)) == 1
    assert await count_of(temp_db, _TOUCHED, ("unlinked",)) == FILES
