# SPDX-License-Identifier: AGPL-3.0-or-later
"""A press on many files is ONE act naming every file it wrote (`ledger.record_press`), and every
reader still finds it from each file's side: the feed draws it as one line counting the files this
viewer may see, a page of them at a time, and a file's own history still says the act."""

from __future__ import annotations

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository
from sift.kernel.access.catalog.made import by_user
from sift.kernel.access.history_events import events_of_asset, is_press, press_files
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.ledger import Actor, LedgerError, Object, record_press
from sift.slices.tags_ratings.service import TagService
from sift.testing.fixtures import create_user
from sift.testing.writes import count_of, some_files

pytestmark = [pytest.mark.integration]

FILES = 7
_ACTS = "SELECT COUNT(*) AS n FROM workbench_decisions WHERE verb = 'linked'"
_SEES = "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, ?)"


async def _tagged(
    database: Database, access: Repository, *, hidden: int = 0
) -> tuple[Viewer, list[str], str]:
    """An admin who sees every file but `hidden` of them (kept in their Hidden), and one press of a
    tag on all of them."""
    admin = await create_user(database, Role.ADMIN)
    viewer = Viewer(id=admin.id, role=Role.ADMIN)
    files = await some_files(database, FILES)
    async with database.write() as connection:
        await connection.executemany(
            _SEES, [(admin.id, one, int(at < hidden)) for at, one in enumerate(files)]
        )
    tags = TagService(database, access)
    tag = await tags.create("Dusk", made=by_user(admin.id))
    await tags.assign(files, [tag.id], add=True, actor=Actor.user(admin.id))
    return viewer, files, tag.id


async def test_a_tag_on_many_files_is_one_act_naming_every_file(
    temp_db: Database, access: Repository
) -> None:
    viewer, files, tag = await _tagged(temp_db, access)
    assert await count_of(temp_db, _ACTS) == 1

    presses, total = await presses_recent(temp_db, viewer, verb="linked")
    assert total == 1
    (line,) = presses
    assert is_press(line.event)
    assert line.files == FILES
    assert {one.id for one in line.event.subjects} == set(files)
    assert line.event.object is not None and line.event.object.id == tag

    # Every file's own history still says it, found from the file's side.
    for one in files:
        (act,) = [e for e in await events_of_asset(temp_db, viewer, one) if e.verb == "linked"]
        assert act.id == line.event.id


async def test_a_file_in_the_vault_leaves_the_rest_of_the_press_on_the_feed_uncounted(
    temp_db: Database, access: Repository
) -> None:
    viewer, files, _tag = await _tagged(temp_db, access, hidden=2)

    (line,), _total = await presses_recent(temp_db, viewer, verb="linked")
    assert line.files == FILES - 2
    assert {one.id for one in line.event.subjects} == set(files[2:])
    seen, counted = await press_files(temp_db, viewer, line.event.id)
    assert counted == FILES - 2 and {one.id for one in seen} == set(files[2:])

    # A visible file's own history keeps the act; a hidden one's is the vault's to keep.
    assert [e.id for e in await events_of_asset(temp_db, viewer, files[3]) if e.verb == "linked"]

    # With the vault open, every file is named and counted.
    opened = Viewer(id=viewer.id, role=Role.ADMIN, show_hidden=True)
    assert (await press_files(temp_db, opened, line.event.id))[1] == FILES


async def test_a_press_with_one_file_in_sight_is_said_on_the_feed_as_an_act_on_that_file(
    temp_db: Database, access: Repository
) -> None:
    """Not "1 file": the feed names the one file this viewer may see, as an act on one file does,
    with no count and no page of files behind it."""
    viewer, files, tag = await _tagged(temp_db, access, hidden=FILES - 1)

    (line,), _total = await presses_recent(temp_db, viewer, verb="linked")
    assert line.files is None
    assert line.event.count is None and not is_press(line.event)
    assert [one.id for one in line.event.subjects] == [files[-1]]
    assert line.event.object is not None and line.event.object.id == tag


async def test_a_press_is_paged_and_a_press_with_every_file_hidden_is_not_there(
    temp_db: Database, access: Repository
) -> None:
    viewer, files, _tag = await _tagged(temp_db, access)
    (line,), _total = await presses_recent(temp_db, viewer, verb="linked")
    first, total = await press_files(temp_db, viewer, line.event.id, limit=3)
    rest, _ = await press_files(temp_db, viewer, line.event.id, offset=3, limit=100)
    assert total == FILES and len(first) == 3
    assert {one.id for one in [*first, *rest]} == set(files)

    async with temp_db.write() as connection:
        await connection.execute("UPDATE viewer_assets SET concealed = 1")
    assert await presses_recent(temp_db, viewer, verb="linked") == ([], 0)
    assert await press_files(temp_db, viewer, line.event.id) == ([], 0)


async def test_a_press_on_no_files_is_refused(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        with pytest.raises(LedgerError):
            await record_press(
                connection,
                actor=Actor.user("u"),
                verb="linked",
                files=[],
                object=Object(kind="tag", id="t", name="Dusk"),
            )
