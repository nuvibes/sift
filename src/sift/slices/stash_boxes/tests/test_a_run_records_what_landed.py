# SPDX-License-Identifier: AGPL-3.0-or-later
"""History names the fields a stash-box filled in, never one it only offered."""

from __future__ import annotations

import pytest

from sift.kernel.enrichment import Plan
from sift.kernel.records import Subject
from sift.slices.stash_boxes.jobs import Outcome
from sift.slices.stash_boxes.tests.test_entities import (
    _answer,
    _Enricher,
    _enricher,
    _found,
    _link,
    _plan_writing,
    _Service,
)

pytestmark = pytest.mark.anyio


class _WritesOne(_Enricher):
    """A writer with nothing behind it for `height`."""

    async def apply(self, decided: Plan, *, creating: object = False) -> tuple[str, ...]:
        written = await super().apply(decided, creating=creating)
        return tuple(key for key in written if key != "height")


async def test_a_field_that_did_not_land_is_not_recorded_as_filled_in() -> None:
    service = _Service(answers=[_answer(_found())], linked=_link())
    planner = _WritesOne(plan=_plan_writing("birth_date", "height"))

    outcome = await _enricher(service=service, planner=planner).enrich(
        Subject.PERSON, "p1", "Jane", None
    )

    assert outcome is Outcome.WROTE
    assert service.runs == [(Subject.PERSON, "p1", "b1", True, ("birth_date",))]
