# SPDX-License-Identifier: AGPL-3.0-or-later
"""A press on many files reads as one line of the feed, counted by the files this admin may see,
and its files are paged by `/ledger/{id}/files` under the same vault."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository
from sift.kernel.access.catalog.made import by_user
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.tags_ratings.service import TagService
from sift.slices.workbench.models import LedgerActorView, LedgerEventView
from sift.slices.workbench.router import _with_fold, press_files_page
from sift.testing.fixtures import create_user
from sift.testing.writes import some_files

pytestmark = [pytest.mark.integration]

FILES = 5


async def test_a_press_reads_as_one_counted_line_and_its_files_page_under_the_vault(
    temp_db: Database, access: Repository
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    viewer = Viewer(id=admin.id, role=Role.ADMIN)
    files = await some_files(temp_db, FILES)
    async with temp_db.write() as connection:
        # The first file is in this admin's Hidden.
        await connection.executemany(
            "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, ?)",
            [(admin.id, one, int(at == 0)) for at, one in enumerate(files)],
        )
    tags = TagService(temp_db, access)
    tag = await tags.create("Dusk", made=by_user(admin.id))
    await tags.assign(files, [tag.id], add=True, actor=Actor.user(admin.id))

    (press,), _total = await presses_recent(temp_db, viewer, verb="linked")
    view = LedgerEventView(
        id=press.event.id,
        at=press.event.at,
        actor=LedgerActorView(kind="user", id=admin.id, name="me"),
    )
    line = _with_fold(press, view, viewer, {}, {}, {})
    said = "".join(piece.text for piece in line.pieces)
    assert "4 files" in said and "Dusk" in said
    (group,) = [one for one in line.detail if one.kind == "asset"]
    assert len(group.entries) == FILES - 1
    assert line.files == line.count == FILES - 1

    page = await press_files_page(press.event.id, temp_db, viewer, limit=2, offset=0)
    rest = await press_files_page(press.event.id, temp_db, viewer, limit=100, offset=2)
    assert page.total == rest.total == FILES - 1
    assert {one.id for one in [*page.items, *rest.items]} == set(files[1:])
    assert all(one.kind == "asset" for one in page.items)

    with pytest.raises(HTTPException) as refused:
        await press_files_page("01HX00000000000000000NONE1", temp_db, viewer, limit=100, offset=0)
    assert refused.value.status_code == 404
