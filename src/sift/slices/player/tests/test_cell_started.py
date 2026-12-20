# SPDX-License-Identifier: AGPL-3.0-or-later
"""How long a Theater cell took to start, carried by the sitting's report and written to the log."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from sift.slices.player import router_sittings
from sift.slices.player.router_sittings import LONGEST_START_MS, MOST_THEATER_CELLS
from sift.slices.player.tests.conftest import Library, sign_in
from sift.testing.logs import uncached_log

pytestmark = [pytest.mark.integration]

Report = Callable[..., list[dict[str, Any]]]


@pytest.fixture
def report(client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch) -> Report:
    """Send one theater sitting's first piece as an admin; the `theater.cell_started` lines."""
    sign_in(client)
    asset_id = library.id_of("h264")

    def send(**extra: Any) -> list[dict[str, Any]]:
        body = {"watch_ms": 4_000, "sitting": "a-cell-evening", "screen": "theater", **extra}
        # A logger nothing has used yet, so the capture sees it (`uncached_log`).
        uncached_log(monkeypatch, router_sittings)
        with capture_logs() as logs:
            answer = client.post(f"/api/assets/{asset_id}/view", json=body)
        assert answer.status_code == 204
        lines = [dict(line) for line in logs if line.get("event") == "theater.cell_started"]
        for line in lines:
            assert line["asset_id"] == asset_id
        return lines

    return send


def test_a_cells_start_is_written_with_the_file_the_cell_and_the_milliseconds(
    report: Report,
) -> None:
    (line,) = report(started_ms=830, cell=2)
    assert (line["cell"], line["started_ms"], line["log_level"]) == (2, 830, "info")


@pytest.mark.parametrize("started_ms", [-1, LONGEST_START_MS + 1, 10**9])
def test_a_start_outside_two_minutes_is_dropped_and_the_sitting_still_kept(
    report: Report, started_ms: int
) -> None:
    assert report(started_ms=started_ms, cell=1) == []


@pytest.mark.parametrize("cell", [None, 0, MOST_THEATER_CELLS + 1])
def test_a_start_from_no_cell_or_one_no_wall_has_is_dropped(
    report: Report, cell: int | None
) -> None:
    assert report(started_ms=500, cell=cell) == []


def test_a_report_without_a_start_writes_no_line(report: Report) -> None:
    assert report() == []


def test_both_ends_of_the_range_are_figures(report: Report) -> None:
    assert [line["started_ms"] for line in report(started_ms=0, cell=1)] == [0]
    longest = report(started_ms=LONGEST_START_MS, cell=MOST_THEATER_CELLS)
    assert [line["started_ms"] for line in longest] == [LONGEST_START_MS]


def test_a_start_from_another_screen_is_not_a_cells(report: Report) -> None:
    assert report(started_ms=500, cell=1, screen="panel") == []
