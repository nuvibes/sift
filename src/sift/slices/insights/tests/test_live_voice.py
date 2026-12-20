# SPDX-License-Identifier: AGPL-3.0-or-later
"""The board's week in the recap's voice while it is still going: only what its days so far
make true, only the reader's own days, the hidden part out while locked."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from sift.kernel.access import Viewer
from sift.kernel.db import Database
from sift.slices.insights import store
from sift.slices.insights.tests import test_api as api
from sift.slices.insights.tests.test_api import HOUR, SETTLED, as_, block, said

pytestmark = pytest.mark.unit

# The page's own app, client, library, people and preferences.
app, client, library, people = api.app, api.client, api.library, api.people
preferences, board = api.preferences, api.board

#: A Wednesday; the week runs Monday the 14th to Sunday the 20th, the one before from the 7th.
WEDNESDAY = date(2026, 12, 16)
MONDAY, TUESDAY, WEEK_BEFORE = WEDNESDAY - timedelta(2), WEDNESDAY - timedelta(1), date(2026, 12, 7)


@pytest.fixture(autouse=True)
def on_wednesday(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "local_today", lambda now=None: WEDNESDAY)


async def days(
    database: Database,
    user_id: str,
    rows: dict[date, list[tuple[str, str, int, int]]],
    reached: date = TUESDAY,
) -> None:
    async with database.write() as connection:
        for day, figures in rows.items():
            for metric, key, whole, hidden in figures:
                await connection.execute(
                    "INSERT INTO insight_days (user_id, day, metric, key, whole, hidden, split_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (user_id, day.isoformat(), metric, key, whole, hidden, SETTLED),
                )
        await connection.execute(
            "INSERT INTO insight_progress (user_id, added_up_to) VALUES (?, ?)",
            (user_id, reached.isoformat()),
        )


def viewing(
    hours: int, theater: int = 0, hidden_theater: int = 0, sittings: int = 6
) -> list[tuple[str, str, int, int]]:
    return [
        ("sittings", "", sittings, 0),
        ("viewed_ms", "", hours * HOUR, hidden_theater * HOUR),
        ("viewed_ms:kind", "theater", theater * HOUR, hidden_theater * HOUR),
        ("viewed_ms:kind", "video", (hours - theater) * HOUR, 0),
    ]


async def voices_of(
    app: FastAPI, client: httpx.AsyncClient, viewer: Viewer, span: str = "week"
) -> dict[str, Any]:
    as_(app, viewer)
    body = (await client.get("/api/insights", params={"period": span})).json()
    return {one["kind"]: one for one in block(body, "overview")["voices"]}


async def test_a_week_so_far_leads_with_its_voice_and_compares_only_once_ended(
    app: FastAPI, client: httpx.AsyncClient, temp_db: Database, people: dict[str, Viewer]
) -> None:
    reader = replace(people["admin"], show_hidden=True)
    await days(
        temp_db,
        reader.id,
        {
            WEEK_BEFORE: viewing(4, sittings=12),
            MONDAY: viewing(5, 3),
            TUESDAY: viewing(5, 3),
        },
    )

    voices = await voices_of(app, client, reader)

    assert said(voices["headline"]["headline"]) == "A Theater week"
    assert said(voices["headline"]["context"])
    # The week before was lighter, but a week is compared with it only once both have ended.
    assert "compared" not in voices


@pytest.mark.parametrize(("today", "said_as"), [(5, "A big Wednesday"), (1, None)])
async def test_today_says_it_is_past_its_usual_only_once_it_is(
    app: FastAPI,
    client: httpx.AsyncClient,
    temp_db: Database,
    people: dict[str, Viewer],
    today: int,
    said_as: str | None,
) -> None:
    """A day past its usual stays past it; a quiet morning may not be a quiet day."""
    reader = replace(people["admin"], show_hidden=True)
    before = {WEDNESDAY - timedelta(days=back): viewing(2, sittings=1) for back in range(1, 15)}
    await days(temp_db, reader.id, {**before, WEDNESDAY: viewing(today, sittings=12)}, WEDNESDAY)

    voices = await voices_of(app, client, reader, "day")

    if said_as is None:
        assert "compared" not in voices
    else:
        assert said(voices["compared"]["headline"]) == said_as


async def test_a_lighter_week_is_not_said_before_it_ends(
    app: FastAPI, client: httpx.AsyncClient, temp_db: Database, people: dict[str, Viewer]
) -> None:
    reader = replace(people["admin"], show_hidden=True)
    await days(
        temp_db,
        reader.id,
        {
            WEEK_BEFORE: viewing(40, sittings=12),
            MONDAY: viewing(5),
            TUESDAY: viewing(5),
        },
    )

    voices = await voices_of(app, client, reader)

    assert "compared" not in voices
    assert said(voices["headline"]["headline"])


async def test_a_reader_hears_only_their_own_days_and_nothing_hidden_while_locked(
    app: FastAPI, client: httpx.AsyncClient, temp_db: Database, people: dict[str, Viewer]
) -> None:
    other = replace(people["admin"], show_hidden=True)
    guest = replace(people["guest"], show_hidden=False)
    await days(temp_db, other.id, {MONDAY: viewing(10, 6), TUESDAY: viewing(10, 6)})
    await days(temp_db, guest.id, {MONDAY: viewing(5, 3, 3), TUESDAY: viewing(5, 3, 3)})

    assert said((await voices_of(app, client, other))["headline"]["headline"]) == "A Theater week"
    locked = await voices_of(app, client, guest)
    assert said(locked["headline"]["headline"]) != "A Theater week"
    assert "wall" not in said(locked["headline"]["context"])
