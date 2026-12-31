# SPDX-License-Identifier: AGPL-3.0-or-later
"""While a library folder's files are being taken it is still there: it can't be added a second
time, and added again after, it brings its files back to whoever may see them."""

from __future__ import annotations

from pathlib import Path

import pytest

from sift.kernel.access import visibility_refill
from sift.kernel.content.library import LibraryError
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.slices.library_roots.tests.test_a_removed_library_folder_keeps_its_files_held import (
    _GRANT,
    Library,
    library,
)

__all__ = ["library"]

pytestmark = pytest.mark.anyio


async def test_the_folder_added_again_while_its_files_are_taken_is_refused_then_whole(
    library: tuple[Library, dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    made, folders = library
    await made.db.execute(_GRANT, (new_id(), "folder", folders["tide"], made.guest.id, "restrict"))
    where, refused = Path(made.root.abs_path), []
    real = visibility_refill.settle_what_is_owed

    async def added(database: object) -> None:
        assert await made.shown(made.guest) == await made.shown(made.admin) == set()
        with pytest.raises(LibraryError) as told:
            await made.store.create_root(name="Coast", abs_path=where)
        refused.append(str(told.value))
        await real(made.db)

    monkeypatch.setattr(visibility_refill, "settle_what_is_owed", added)
    assert await made.service.remove_root(made.root.id, actor=Actor.user(made.admin.id))
    assert len(refused) == 1

    again = await made.store.create_root(name="Coast", abs_path=where)
    await made.place(again)
    await made.db.execute(_GRANT, (new_id(), "root", again.id, made.guest.id, "share"))
    assert await made.shown(made.guest) == {made.cove}
    assert await made.shown(made.admin) == {made.tide, made.cove}
