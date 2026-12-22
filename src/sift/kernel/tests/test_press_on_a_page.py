# SPDX-License-Identifier: AGPL-3.0-or-later
"""A press on many files, read by a guest: a page they may open says it counted by the files they
may see, pages only those, and says nothing of a press none of whose files they may see. The feed
pages a line folding several acts the same way, and the newest-events read never loads a press
whole."""

from __future__ import annotations

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository
from sift.kernel.access.catalog.made import by_user
from sift.kernel.access.history_entity import press_files_page
from sift.kernel.access.history_events import PRESS_FILES_PAGE, events_recent
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.access.history_members import history_of_collection
from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.collections.service import CollectionService
from sift.slices.tags_ratings.service import TagService
from sift.slices.workbench.models import LedgerActorView, LedgerEventView
from sift.slices.workbench.router import _with_fold
from sift.slices.workbench.router import press_files_page as feed_files_page
from sift.testing.fixtures import create_user
from sift.testing.writes import some_files

pytestmark = [pytest.mark.integration]

_SEES = "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, ?)"


async def _sees(database: Database, user_id: str, files: list[str], concealed: int = 0) -> None:
    async with database.write() as connection:
        await connection.executemany(_SEES, [(user_id, one, concealed) for one in files])


async def test_a_guest_reads_a_press_by_the_files_they_may_see_and_no_other(
    temp_db: Database, access: Repository
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    guest = await create_user(temp_db, Role.GUEST)
    as_guest = Viewer(id=guest.id, role=Role.GUEST)
    files = await some_files(temp_db, 7)
    shelves = CollectionService(temp_db, access)
    shelf = await shelves.create("Shelf", owner_id=admin.id, actor=Actor.user(admin.id))
    other = await shelves.create("Other", owner_id=admin.id, actor=Actor.user(admin.id))
    await shelves.add(shelf.id, files[:5], actor=Actor.user(admin.id))
    await shelves.add(other.id, files[5:], actor=Actor.user(admin.id))
    await _sees(temp_db, admin.id, files)
    # The guest may see three of the shelf's five; a fourth is in their Hidden.
    await _sees(temp_db, guest.id, files[:3])
    await _sees(temp_db, guest.id, files[3:4], concealed=1)

    lines = [e for e in await history_of_collection(temp_db, as_guest, shelf.id) if e.press]
    (line,) = lines
    assert line.what.endswith("added 3 files to this Collection")
    assert line.press is not None and line.press[1] == 3
    (group,) = line.detail
    assert {one.id for one in group.links} == set(files[:3])

    page = await press_files_page(
        temp_db, as_guest, line.press[0], object_kind="collection", object_id=shelf.id, offset=0
    )
    assert page is not None and page.total == 3
    assert {one.id for one in page.items} == set(files[:3])
    # The hidden file and the one never theirs are in no list of theirs.
    assert files[3] not in {one.id for one in page.items}
    # Asked through a page that is not the press's own, there is nothing to page.
    assert (
        await press_files_page(
            temp_db, as_guest, line.press[0], object_kind="collection", object_id=other.id, offset=0
        )
        is None
    )

    # A press none of whose files the guest may see is not said at all.
    assert not [e for e in await history_of_collection(temp_db, as_guest, other.id) if e.press]

    # The admin, for whom every file is in sight, reads the whole press.
    as_admin = Viewer(id=admin.id, role=Role.ADMIN)
    (whole,) = [e for e in await history_of_collection(temp_db, as_admin, shelf.id) if e.press]
    assert whole.press is not None and whole.press[1] == 5


async def test_a_press_past_one_page_is_counted_whole_on_its_page(
    temp_db: Database, access: Repository
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    as_admin = Viewer(id=admin.id, role=Role.ADMIN)
    files = await some_files(temp_db, 250)
    shelves = CollectionService(temp_db, access)
    shelf = await shelves.create("Shelf", owner_id=admin.id, actor=Actor.user(admin.id))
    await shelves.add(shelf.id, files, actor=Actor.user(admin.id))
    await _sees(temp_db, admin.id, files)

    (line,) = [e for e in await history_of_collection(temp_db, as_admin, shelf.id) if e.press]
    assert line.what.endswith("added 250 files to this Collection")
    (group,) = line.detail
    assert group.words == "100 of 250 files" and len(group.links) == PRESS_FILES_PAGE
    assert line.press is not None
    seen = [one.id for one in group.links]
    for offset in (100, 200):
        page = await press_files_page(
            temp_db,
            as_admin,
            line.press[0],
            object_kind="collection",
            object_id=shelf.id,
            offset=offset,
        )
        assert page is not None
        seen += [one.id for one in page.items]
    assert sorted(seen) == sorted(files) and len(set(seen)) == 250


async def test_a_folded_line_pages_its_files_past_one_page_and_never_a_hidden_one(
    temp_db: Database, access: Repository
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    viewer = Viewer(id=admin.id, role=Role.ADMIN)
    files = await some_files(temp_db, 210)
    await _sees(temp_db, admin.id, files[2:])
    # Two files are in this admin's Hidden.
    await _sees(temp_db, admin.id, files[:2], concealed=1)
    tags = TagService(temp_db, access)
    tag = await tags.create("Dusk", made=by_user(admin.id))
    # Two presses on one tag, within the fold's minute: one line.
    await tags.assign(files[:150], [tag.id], add=True, actor=Actor.user(admin.id))
    await tags.assign(files[150:], [tag.id], add=True, actor=Actor.user(admin.id))

    (press,), _total = await presses_recent(temp_db, viewer, verb="linked")
    assert press.folded == 2 and press.files is None
    # What the line is about is only what this admin may see: counted, and its first page by id.
    assert press.subject_counts["asset"] == 208
    assert [one.id for one in press.first_files] == sorted(files[2:])[:100]

    view = LedgerEventView(
        id=press.event.id,
        at=press.event.at,
        actor=LedgerActorView(kind="user", id=admin.id, name="me"),
    )
    line = _with_fold(press, view, viewer, {}, {}, {})
    assert line.files == 208
    listed = [one.id for group in line.detail for one in group.entries if group.kind == "asset"]
    assert len(listed) == 100

    page = await feed_files_page(press.event.id, temp_db, viewer, limit=100, offset=100)
    rest = await feed_files_page(press.event.id, temp_db, viewer, limit=100, offset=200)
    every = listed + [one.id for one in page.items] + [one.id for one in rest.items]
    assert page.total == 208 and len(set(every)) == 208
    assert not set(every) & set(files[:2])


async def test_the_newest_events_read_never_loads_a_press_whole(
    temp_db: Database, access: Repository
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    viewer = Viewer(id=admin.id, role=Role.ADMIN)
    files = await some_files(temp_db, 5000)
    await _sees(temp_db, admin.id, files)
    tags = TagService(temp_db, access)
    tag = await tags.create("Dusk", made=by_user(admin.id))
    await tags.assign(files, [tag.id], add=True, actor=Actor.user(admin.id))

    (act,) = [one for one in await events_recent(temp_db, viewer) if one.verb == "linked"]
    assert act.count == 5000
    assert len(act.subjects) == PRESS_FILES_PAGE
