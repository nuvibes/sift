# SPDX-License-Identifier: AGPL-3.0-or-later
"""An alias a merge left of somebody in a User's Hidden is not in what they offer, and matches
nobody to somebody offered to them."""

from __future__ import annotations

from dataclasses import replace

import pytest

import sift.slices.stash_boxes.schema  # noqa: F401 (registers the stash-box link tables)
from sift.kernel.access import Repository, Role
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.slices.swap.diff import match_people
from sift.slices.swap.models import OfferedPerson
from sift.slices.swap.store import aliases_of_people
from sift.testing.fixtures import alias_from_hidden, create_user

pytestmark = pytest.mark.anyio

NEVE = "01HX0000000000000000000911"


async def test_an_alias_held_is_not_offered_and_matches_nobody(
    temp_db: Database, content_store: ContentStore
) -> None:
    db = temp_db
    await db.initialize_schema()
    hider, other = await create_user(db, Role.ADMIN), await create_user(db, Role.ADMIN)
    await db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, 'Neve Arbor', 0)", (NEVE,)
    )
    await alias_from_hidden(db, NEVE, "Nadia Vance", hider=hider.id)
    offered = [
        OfferedPerson(name="Nadia Vance"),
        OfferedPerson(name="Orla Tennant", aliases=["Nadia Vance"]),
    ]

    for viewer, told in ((hider, False), (replace(hider, show_hidden=True), True), (other, True)):
        aliases = await aliases_of_people(db, [NEVE], viewer)
        assert aliases == ({NEVE: ["Nadia Vance"]} if told else {})
        found = await match_people(db, Repository(db, content_store), viewer, offered)
        assert [one.person_id for one in found.values()] == [NEVE if told else None] * 2
