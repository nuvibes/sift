# SPDX-License-Identifier: AGPL-3.0-or-later
"""Agreeing with a proposal asks the rest of its group, and says the group asked."""

from __future__ import annotations

import pytest

import sift.slices.workbench.schema  # noqa: F401 (its tables hold the receipts)
from sift.kernel.access import Role
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.slices.faces.models import AskedBy, Attribution
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import person_vector
from sift.slices.faces.tests.test_rematch_questions import (  # noqa: F401 (fixtures)
    AT_57,
    _asked_by,
    _described,
    _faces,
    library,
    picture,
)
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration


async def test_the_rest_of_a_group_is_asked_about_as_the_groups_question(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,  # noqa: F811
    temp_db: Database,
) -> None:
    """Who asked is what keeps a re-match from naming the face on its score alone."""
    admin = await create_user(temp_db, Role.ADMIN)
    await _described(store, person, person_vector(0))
    proposed, other = await _faces(store, picture.asset.id, [person_vector(0), AT_57])
    await store.add_piles([(person_vector(0), [proposed, other])])
    await store.attribute(proposed, person, confidence=0.72, attribution=Attribution.SUGGESTED)

    run = await service.confirm_look_alikes(admin, person)

    assert (run.changed, run.offered) == (1, 1)
    asked = await store.track(other)
    assert asked is not None
    assert (asked.person_id, asked.attribution) == (person, Attribution.SUGGESTED)
    assert await _asked_by(temp_db, other) == AskedBy.GROUP.value
