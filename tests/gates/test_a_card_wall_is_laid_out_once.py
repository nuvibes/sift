# SPDX-License-Identifier: AGPL-3.0-or-later
"""A list of decision cards takes its columns from `CardWall`, never from a grid of its own."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.gates.client_copy import ClientCopy

pytestmark = [pytest.mark.gate]

PLANT = Path("src/routes/GateFixtureCardWall.svelte")

OWN_COLUMNS = (
    "<style>\n"
    "\t.cards {\n"
    "\t\tdisplay: grid;\n"
    "\t\tgrid-template-columns: repeat(auto-fill, minmax(18rem, 1fr));\n"
    "\t}\n"
    "</style>\n"
)


def _counted(client: ClientCopy, markup: str) -> subprocess.CompletedProcess[str]:
    with client.planted(PLANT, markup + OWN_COLUMNS):
        return client.run("check_handrolled.js")


def test_a_card_wall_with_columns_of_its_own_is_counted(client: ClientCopy) -> None:
    answer = _counted(client, '<div class="cards"><DecisionCard name="Wren Halloway" /></div>\n')

    assert answer.returncode == 1, "the hand-rolled gate passed a card wall with its own grid"
    assert "handrolled.card-wall" in answer.stderr
    assert PLANT.name in answer.stderr


def test_a_grid_of_anything_else_is_not_a_card_wall(client: ClientCopy) -> None:
    answer = _counted(client, '<div class="cards"><p>Wren Halloway</p></div>\n')

    assert "handrolled.card-wall" not in answer.stderr, answer.stderr
