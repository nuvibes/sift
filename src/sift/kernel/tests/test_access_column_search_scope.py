# SPDX-License-Identifier: AGPL-3.0-or-later
"""The box that searches a column's names is read, for anybody but an admin, from their own
files: what they type costs the same whatever the files they may not see are named by."""

from __future__ import annotations

from typing import Any, cast

import pytest

from sift.kernel.access import AssetFilter, Repository, Viewer
from sift.kernel.access.repository.asset_facets import SEARCHED_NAMES
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.db import Database
from sift.kernel.tests.test_access_column_scope import (
    _FILTERS,
    _carry,
    _moved,
    library,  # noqa: F401 (a fixture)
)
from sift.testing.fixtures import Actors
from sift.testing.steps import Counted

#: A network is named by its root, found for now by reading the whole tree of Sites.
_SEARCHED = tuple(sorted(set(SEARCHED_NAMES) - {"network"}))

#: A name only the kept files will carry, and the start of the name the shown ones do.
_TYPED = ("zqxv", "se")


async def _searched(
    db: Database, viewer: Viewer, asked: AssetFilter, typed: str
) -> dict[str, tuple[int, object]]:
    """Each searched column's steps and answer, read as the box reads one."""
    found: dict[str, tuple[int, object]] = {}
    counted = Counted(db.path)
    try:
        for column in _SEARCHED:
            reads, began = FileReads(cast(Any, counted), cast(Any, None)), counted.steps
            words = await reads.word_matches(viewer, asked)
            rows = await reads.facet_names_matched(
                viewer, column, typed, asset_filter=asked, words=words
            )
            found[column] = (counted.steps - began, [(row.value, row.count) for row in rows])
    finally:
        counted.connection.close()
    return found


@pytest.mark.parametrize("typed", _TYPED)
@pytest.mark.parametrize("asked", ["nothing", "a kind", "a file's own row"])
async def test_a_searched_column_costs_a_guest_the_same_whatever_kept_files_are_named(
    actors: Actors,
    library: dict[str, Any],  # noqa: F811
    temp_db: Database,
    asked: str,
    typed: str,
) -> None:
    before = await _searched(temp_db, actors.guest, _FILTERS[asked], typed)
    admin = await _searched(temp_db, actors.admin, _FILTERS[asked], typed)

    await _carry(temp_db, library["new"], "zqxv", actors.admin.id, library["site"])

    assert _moved(before, await _searched(temp_db, actors.guest, _FILTERS[asked], typed)) == {}
    # The admin, shown the kept files, reads them: the columns are not simply unread.
    assert _moved(admin, await _searched(temp_db, actors.admin, _FILTERS[asked], typed))


async def test_a_guests_searched_column_names_their_own_files_as_an_admins_names_them(
    access: Repository,
    actors: Actors,
    library: dict[str, Any],  # noqa: F811
    temp_db: Database,
) -> None:
    """The same names and counts an admin reads over the same files."""
    for asset_id in library["kept"]:
        await temp_db.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
    named = 0
    for column in _SEARCHED:
        for asked in ("nothing", "a kind"):
            theirs = await access.facet_names_matched(
                actors.guest, column, "se", asset_filter=_FILTERS[asked]
            )
            every = await access.facet_names_matched(
                actors.admin, column, "se", asset_filter=_FILTERS[asked]
            )
            assert theirs == every, (column, asked)
            named += len(theirs)
    assert named, "no column named anything, so nothing was compared"
