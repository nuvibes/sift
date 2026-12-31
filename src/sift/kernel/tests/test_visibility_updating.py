# SPDX-License-Identifier: AGPL-3.0-or-later
"""How far a large press's pages are: read while they run, for Activity, and over with them."""

from __future__ import annotations

import pytest

from sift.kernel.access import visibility_deferred, visibility_refill, visibility_sums
from sift.kernel.tests.test_visibility_owed_counts import Library
from sift.kernel.tests.test_visibility_sums import _owed, library
from sift.kernel.tests.test_visibility_sums_gained import _shared
from sift.testing.library import hidden_row

__all__ = ["library"]

_READ = tuple[int, int, bool] | None


async def _run(library: Library, monkeypatch: pytest.MonkeyPatch) -> list[_READ]:
    """The pages run as a write starts them, and what was read of them before each."""
    _lib, database, _root = library
    read: list[_READ] = []
    real = visibility_refill.next_page

    async def page(of: object, paced: visibility_refill.Paced) -> bool:
        now = visibility_deferred.updating(database)
        read.append(None if now is None else (now.left, now.of, now.filing))
        return await real(database, paced)

    monkeypatch.setattr(visibility_refill, "next_page", page)
    monkeypatch.setattr(visibility_refill, "MEASURED_EVERY", 0.0)
    monkeypatch.setattr(visibility_sums, "SUMMED_FROM", 10**9)
    visibility_refill._ASKED.add(database)
    await visibility_refill._run(database)
    assert visibility_deferred.updating(database) is None
    return read


async def test_the_files_left_of_a_large_share_fall_to_none(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib, database, _root = library
    monkeypatch.setattr(visibility_deferred, "DEFER_FROM", 300)
    await _shared(library, lib.guests[0])
    owed = await _owed(database)
    read = await _run(library, monkeypatch)
    assert read[0] == (owed, owed, False)
    left = [one[0] for one in read if one is not None]
    # Shown to the last page, the most there were standing still.
    assert len(left) == len(read) and left == sorted(left, reverse=True) and left[-1] == 0
    assert {one[1] for one in read if one is not None} == {owed}


async def test_a_share_a_press_decides_itself_is_not_shown(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib, database, _root = library
    await _shared(library, lib.guests[0])
    assert await _owed(database) < visibility_deferred.DEFER_FROM
    assert set(await _run(library, monkeypatch)) == {None}


async def test_files_owed_meanwhile_are_more_to_do_and_none_undone(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib, database, root = library
    monkeypatch.setattr(visibility_deferred, "DEFER_FROM", 300)
    await _shared(library, lib.guests[0])
    assert await visibility_deferred.measure(database)
    first = visibility_deferred.updating(database)
    assert first is not None
    total = first.of
    await visibility_refill.next_page(database, visibility_refill.Paced())
    assert await visibility_deferred.measure(database)
    done = first.of - first.left
    assert done > 0 and first.of == total
    await database.execute(*hidden_row("root", root, lib.guests[1]))
    assert await visibility_deferred.measure(database)
    assert first.of - first.left >= done and first.of >= total
    assert visibility_deferred.ended(database) and not visibility_deferred.ended(database)


async def test_a_first_count_is_shown_until_its_last_file(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib, database, _root = library
    monkeypatch.setattr(visibility_deferred, "DEFER_FROM", 300)
    async with database.write() as connection:
        await connection.execute(visibility_refill.call("?"), (lib.admin,))
    [row] = await database.fetch_all(
        "SELECT COUNT(*) AS n FROM viewer_assets WHERE user_id = ?", (lib.admin,)
    )
    read = await _run(library, monkeypatch)
    assert read[0] == (row["n"], row["n"], False)
    assert None not in read
