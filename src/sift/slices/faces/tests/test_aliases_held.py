# SPDX-License-Identifier: AGPL-3.0-or-later
"""An alias a merge left of somebody in a User's Hidden finds nobody on the Faces page for them, and
is not in what they export."""

from __future__ import annotations

from dataclasses import replace

import pytest

from sift.kernel.access import Role, people_named
from sift.slices.faces.store import Store
from sift.testing.fixtures import alias_from_hidden, create_user

pytestmark = pytest.mark.anyio

NEVE = "01HX0000000000000000000911"


async def test_an_alias_held_is_not_listed_and_finds_nobody(store: Store) -> None:
    db = store.database
    hider, other = await create_user(db, Role.ADMIN), await create_user(db, Role.ADMIN)
    await db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, 'Neve Arbor', 0)", (NEVE,)
    )
    await alias_from_hidden(db, NEVE, "Nadia Vance", hider=hider.id)

    assert await store.aliases_of(NEVE, hider) == []
    assert await store.people_called("nadia", hider) == frozenset()
    assert await people_named(db, "Nadia Vance", hider) == []
    for one in (replace(hider, show_hidden=True), other, None):
        assert await store.aliases_of(NEVE, one) == ["Nadia Vance"]
        assert await store.people_called("nadia", one) == {NEVE}
        assert await people_named(db, "Nadia Vance", one) == [NEVE]
