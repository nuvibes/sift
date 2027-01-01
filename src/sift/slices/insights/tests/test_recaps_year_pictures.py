# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.slices.insights.tests.conftest import World
from sift.slices.insights.tests.test_recaps import named_file, row
from sift.slices.insights.tests.test_recaps_year import (
    DECEMBER,
    JANUARY,
    JUNE,
    a_year,
    of,
    opened,
    year_recap,
)

pytestmark = pytest.mark.integration

GONE = "01HX00000000000000000000G1"


def thumb(asset: str) -> str:
    return f"/api/assets/{asset}/thumb"


async def test_the_months_draw_their_files(world: World) -> None:
    harbour, lantern = await a_year(world)
    quarry = await named_file(world, "quarry.mp4")
    veiled = await named_file(world, "veiled.mp4", hidden=True)
    await row(world, JANUARY, "sittings:file", f"video:{harbour}", 6)
    await row(world, JANUARY, "sittings:file", f"video:{quarry}", 3)
    await row(world, JANUARY, "sittings:file", f"video:{veiled}", 30, 30)
    await row(world, JANUARY, "sittings:file", f"video:{GONE}", 20)
    await row(world, DECEMBER, "sittings:file", f"image:{lantern}", 8)
    recap = await opened(world, await year_recap(world), unlocked=True)
    shifted = of(recap, "before_after")
    assert shifted is not None
    assert [one.cover for one in shifted.rows] == [thumb(harbour), thumb(lantern)]
    assert [(one.piece.text, one.value, one.unit) for one in shifted.rows] == [
        ("harbour.mp4", 6, "views"),
        ("lantern.jpg", 8, "views"),
    ]


async def test_the_months_draw_no_file_viewed_while_it_was_hidden(world: World) -> None:
    harbour, lantern = await a_year(world)
    unveiled = await named_file(world, "unveiled.mp4")
    await row(world, JANUARY, "sittings:file", f"video:{harbour}", 6)
    await row(world, JANUARY, "sittings:file", f"video:{unveiled}", 30, 30)
    await row(world, DECEMBER, "sittings:file", f"image:{lantern}", 8)
    recap_id = await year_recap(world)
    for unlocked in (True, False):
        shifted = of(await opened(world, recap_id, unlocked=unlocked), "before_after")
        assert shifted is not None
        assert [one.cover for one in shifted.rows] == [thumb(harbour), thumb(lantern)]


async def test_the_months_draw_no_file_taken_back_from_the_reader(world: World) -> None:
    harbour, lantern = await a_year(world)
    await row(world, JANUARY, "sittings:file", f"video:{harbour}", 6)
    await row(world, DECEMBER, "sittings:file", f"image:{lantern}", 8)
    recap_id = await year_recap(world)
    await world.run(
        "DELETE FROM viewer_assets WHERE user_id = ? AND asset_id = ?", (world.user, lantern)
    )
    await world.run("UPDATE assets SET title = 'renamed since' WHERE id = ?", (lantern,))
    for unlocked in (True, False):
        shifted = of(await opened(world, recap_id, unlocked=unlocked), "before_after")
        assert shifted is not None
        assert "renamed since" not in [one.piece.text for one in shifted.rows]
        assert thumb(lantern) not in [one.cover for one in shifted.rows]


async def test_the_close_draws_the_top_file(world: World) -> None:
    harbour, _ = await a_year(world)
    recap = await opened(world, await year_recap(world), unlocked=False)
    closing = of(recap, "closing")
    assert closing is not None and closing.cover == thumb(harbour)


async def test_the_close_draws_no_file_that_names_something_hidden(world: World) -> None:
    await a_year(world)
    veiled = await named_file(world, "veiled.mp4", hidden=True)
    await row(world, JUNE, "sittings:file", f"video:{veiled}", 40, 40)
    recap_id = await year_recap(world)
    unlocked = await opened(world, recap_id, unlocked=True)
    mosaic = of(unlocked, "mosaic")
    assert mosaic is not None and mosaic.hidden_things == [veiled]
    closing = of(unlocked, "closing")
    assert closing is not None and closing.cover is None
    locked = await opened(world, recap_id, unlocked=False)
    closing = of(locked, "closing")
    assert closing is not None and closing.cover is None
