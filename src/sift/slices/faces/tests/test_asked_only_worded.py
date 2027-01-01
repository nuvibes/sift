# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from typing import Any

from sift.kernel.workbench import DOER, Named, Recorded
from sift.slices.faces.jobs import AskedOnlyRecords


def _worded(payload: object):  # type: ignore[no-untyped-def]
    recorded = Recorded(
        id="01R", queue="asked-only", payload=json.dumps(payload), title="", detail="", decided_at=0
    )
    return AskedOnlyRecords().worded(recorded)


def test_one_person_is_named_and_many_are_counted() -> None:
    one = _worded({"files": 3, "people": {"01P": 3}})
    assert one is not None
    assert one.said == (
        DOER,
        " removed ",
        Named(kind="person", id="01P"),
        " from 3 files, where Sift had only asked",
    )
    many = _worded({"files": 2000, "people": {"01P": 10, "01Q": 1990}})
    assert many is not None
    assert many.said == (
        DOER,
        " removed ",
        "2 People",
        " from 2,000 files, where Sift had only asked",
    )
    assert _worded({"files": 0, "people": {}}) is None


def test_a_record_this_build_cannot_read_keeps_its_stored_title() -> None:
    recorded = Recorded(
        id="01R", queue="asked-only", payload="not json", title="", detail="", decided_at=0
    )
    assert AskedOnlyRecords().worded(recorded) is None
    assert _worded(["files", 3]) is None


async def test_the_record_draws_no_file_and_offers_nothing_to_take_back() -> None:
    records = AskedOnlyRecords()
    viewer: Any = None
    assert await records.pictures_of(viewer, "{}") == ()
    assert await records.reverse(viewer, "01R", '{"files": 3, "people": {"01P": 3}}') is False
