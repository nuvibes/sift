# SPDX-License-Identifier: AGPL-3.0-or-later
"""Small answers at the edges: nobody to compare, nothing recording, somebody already gone."""

from __future__ import annotations

import asyncio
import dataclasses

import numpy as np
import pytest

import sift.slices.workbench.schema  # noqa: F401 (its tables hold the receipts)
from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.slices.faces import matching, service_clear_groups
from sift.slices.faces.models import AskedBy, Attribution, NamedBy
from sift.slices.faces.service import FaceService
from sift.slices.faces.service_scanning import _kept_name
from sift.slices.faces.store import Store
from sift.slices.faces.store_records import Standing
from sift.slices.faces.tests.conftest import make_person, person_vector
from sift.slices.faces.tests.test_clear_groups import known
from sift.slices.faces.tests.test_groups_may_be import (  # noqa: F401 (fixtures, by name)
    clip,
    group,
    library,
    toward,
)
from sift.slices.faces.tests.test_pairs import Alike, admin, alike  # noqa: F401 (fixtures)

pytestmark = pytest.mark.integration


def test_with_nobody_known_no_two_people_look_alike() -> None:
    assert matching.alike_pairs([], np.zeros((0, 8), dtype=np.float32)) == ()


async def test_two_people_said_to_be_different_with_nothing_recording_are_still_kept_apart(
    service: FaceService,
    store: Store,
    admin: Viewer,  # noqa: F811
    alike: Alike,  # noqa: F811
) -> None:
    service._recorder = None

    done = await service.say_different(admin, alike.ada, alike.bea)

    assert (done.changed, done.decision_id) == (1, "")
    assert tuple(sorted((alike.ada, alike.bea))) in await store.answered_pairs()


async def test_letting_go_of_a_made_person_who_is_already_gone_says_nothing(
    service: FaceService,
) -> None:
    assert await service.let_go_of_made("01HX00000000000000PERSON1") is None


async def test_a_face_somebody_confirmed_while_the_rescan_ran_is_left_as_it_is(
    store: Store,
    service: FaceService,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    _pile, [face] = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 1, settings)
    found = await store.track(face)
    assert found is not None
    confirmed = dataclasses.replace(found, person_id=ada, attribution=Attribution.CONFIRMED)
    before = Standing(
        track_id=face,
        person_id=ada,
        attribution=Attribution.MATCHED,
        asked_by=AskedBy.MATCH,
        vector=person_vector(0),
        named_by=NamedBy.SIFT,
    )

    assert _kept_name(confirmed, before) is None


async def test_a_clear_group_named_over_several_pages_pauses_between_them(
    store: Store,
    service: FaceService,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wren = await make_person(temp_db, "Wren Halloway")
    await known(store, service, wren, on=3)
    await group(temp_db, store, service, clip.asset.id, toward(a3=0.8), 3, settings)
    pauses: list[float] = []

    async def pause(seconds: float) -> None:
        pauses.append(seconds)
        await asyncio.sleep(0)

    monkeypatch.setattr(service_clear_groups, "_NAMED_FIRST_PAGE", 1)
    monkeypatch.setattr(service_clear_groups, "_NAMED_PER_WRITE", 1)
    monkeypatch.setattr(service_clear_groups, "sleep", pause)

    assert await service.name_clear_groups() == 3
    assert len(pauses) == 2
