# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files put on or taken off a song are written a paced page per write, so a dropped link of
thousands never holds the one writer for long, and a run cut short is finished by the next."""

from __future__ import annotations

import pytest

from sift.kernel.access.viewer import Role
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ledger import Actor
from sift.slices.songs import service as songs
from sift.testing.fixtures import create_user
from sift.testing.writes import Writes, count_of, pages, some_files

pytestmark = [pytest.mark.integration]

FILES = 7
PAGE = 2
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
        songs, "PagePacer", lambda _first, **_more: PagePacer(PAGE, most=PAGE, least=PAGE)
    )


async def test_files_on_a_song_are_a_write_per_page_and_resume(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.initialize_schema()
    owner = await create_user(temp_db, Role.ADMIN)
    actor = Actor.user(owner.id)
    service = songs.SongService(temp_db)
    song = await service.create("Tide", by_user=owner.id)
    files = await some_files(temp_db, FILES)
    writes = Writes(temp_db, monkeypatch)
    writes.fail_at = 2

    with pytest.raises(RuntimeError):
        await service.add(song.id, files, actor=actor)
    assert await count_of(temp_db, _NAMED, ("linked",)) == PAGE
    assert await count_of(temp_db, _ACTS, ("linked",)) == 1

    writes.fail_at = 0
    writes.opened = 0
    assert await service.add(song.id, files, actor=actor) == files[PAGE:]
    assert writes.opened == pages(FILES, PAGE)
    assert await count_of(temp_db, _NAMED, ("linked",)) == FILES

    assert await service.remove(song.id, files, actor=actor) == files
    assert await count_of(temp_db, _NAMED, ("unlinked",)) == FILES
    # Each press is one act, however many pages it took: the cut one and the one that finished it.
    assert await count_of(temp_db, _ACTS, ("linked",)) == 2
    assert await count_of(temp_db, _ACTS, ("unlinked",)) == 1
