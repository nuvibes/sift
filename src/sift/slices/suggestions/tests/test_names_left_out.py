# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.content import LibraryStore
from sift.slices.suggestions.store import Store
from sift.slices.suggestions.tests.conftest import Library

pytestmark = pytest.mark.anyio


async def test_a_name_already_left_out_is_not_left_out_again(
    store: Store, library_store: LibraryStore, library: Library
) -> None:
    folder = await library_store.upsert_folder(library.root.id, "clips")
    async with store.write() as connection:
        first = await store.leave_names_out_on(connection, folder.id, {"ada": "Ada"})
        again = await store.leave_names_out_on(
            connection, folder.id, {"ada": "Ada", "grace": "Grace"}
        )

    assert (first, again) == (["ada"], ["grace"])
    assert await store.names_left_out(folder.id) == {"ada", "grace"}
