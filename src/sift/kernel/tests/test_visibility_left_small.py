# SPDX-License-Identifier: AGPL-3.0-or-later
"""A change of a few hundred files leaves their counts to the pages after it. What a read gives
in between: after a share the counts of before, after one is taken back the counts of now."""

from __future__ import annotations

import pytest

from sift.kernel.access import visibility_settled
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_visibility_owed_counts import (
    _GRANT,
    _ROOTS,
    Library,
    _ends_true,
    _exact,
    _pressed,
)
from sift.kernel.tests.test_visibility_sums import _owed, _pages_end, library
from sift.testing import counts_read

__all__ = ["library"]

_FILES = "SELECT COUNT(*) AS n FROM viewer_assets WHERE user_id = ?"
#: The number before it was lowered: these writes were counted while their press waited.
_BEFORE = 1_000


@pytest.fixture
async def guest(library: Library, monkeypatch: pytest.MonkeyPatch) -> str:
    """One shared the second largest root alone."""
    lib, database, _root = library
    monkeypatch.setattr(visibility_settled, "LEFT_FROM", 250)
    guest = lib.guests[0]
    await database.execute("DELETE FROM acl_grants WHERE subject_user_id = ?", (guest,))
    second = (await database.fetch_all(_ROOTS))[1]["id"]
    await _pressed(database, _GRANT, (new_id(), "root", second, guest, "share"))
    await _pages_end(database)
    return guest


async def _third(database: Database) -> str:
    """A root of a few hundred files."""
    return str((await database.fetch_all(_ROOTS))[2]["id"])


async def _files(database: Database, guest: str) -> int:
    [row] = await database.fetch_all(_FILES, (guest,))
    return int(row["n"])


async def _read(database: Database, guest: str) -> counts_read.Counts:
    async with database.write() as connection:
        return await counts_read.read(connection, guest)


async def test_after_a_share_the_counts_are_those_of_before_until_the_pages(
    library: Library, guest: str
) -> None:
    _lib, database, _root = library
    third = await _third(database)
    files, before = await _files(database, guest), await _read(database, guest)
    await _pressed(database, _GRANT, (new_id(), "root", third, guest, "share"))
    gained = await _files(database, guest) - files
    assert 250 <= gained < _BEFORE
    assert await _owed(database) == gained
    # Fewer than are shown, never more.
    assert await _read(database, guest) == before
    await _pages_end(database)
    await _exact(database, guest)
    await _ends_true(database)


async def test_after_a_share_is_taken_back_the_counts_are_right_with_the_press(
    library: Library, guest: str
) -> None:
    _lib, database, _root = library
    third = await _third(database)
    await _pressed(database, _GRANT, (new_id(), "root", third, guest, "share"))
    await _pages_end(database)
    files = await _files(database, guest)
    await database.execute(
        "DELETE FROM acl_grants WHERE subject_user_id = ? AND object_id = ?", (guest, third)
    )
    lost = files - await _files(database, guest)
    assert 250 <= lost < _BEFORE
    assert await _owed(database) == lost
    await _exact(database, guest)
    await _pages_end(database)
    await _ends_true(database)
