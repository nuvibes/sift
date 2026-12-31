# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whose name a typed name is to whoever types it, and whose faces a guest is answered."""

from __future__ import annotations

import pytest

from sift.kernel.access import Role
from sift.kernel.db import Database
from sift.slices.faces.service import FaceService
from sift.slices.faces.tests.conftest import make_person
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration


async def test_a_name_two_people_have_is_the_one_whoever_types_it_is_shown(
    service: FaceService, temp_db: Database
) -> None:
    both = {await make_person(temp_db, "Ada Lovelace") for _ in range(2)}
    first, made = await service.person_named("ada lovelace", by="u", make=False)
    assert first in both and not made
    [other] = both - {first}

    async def shown(one: str) -> bool:
        return one == other

    assert await service.person_named("Ada Lovelace", by="u", shown=shown) == (other, False)


async def test_the_faces_of_a_person_a_guest_is_not_shown_are_none(
    service: FaceService, temp_db: Database
) -> None:
    guest = await create_user(temp_db, Role.GUEST)
    ada = await make_person(temp_db, "Ada Lovelace")
    assert await service._faces_for(guest, ada, attributions=None) == []
