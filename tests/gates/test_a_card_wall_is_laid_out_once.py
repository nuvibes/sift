# SPDX-License-Identifier: AGPL-3.0-or-later
"""A list of decision cards takes its columns from `CardWall`, never from a grid of its own."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.gates import the_client_tree

pytestmark = [pytest.mark.gate]

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
PLANT = FRONTEND / "src" / "routes" / "GateFixtureCardWall.svelte"

OWN_COLUMNS = (
    "<style>\n"
    "\t.cards {\n"
    "\t\tdisplay: grid;\n"
    "\t\tgrid-template-columns: repeat(auto-fill, minmax(18rem, 1fr));\n"
    "\t}\n"
    "</style>\n"
)


def _counted(markup: str) -> subprocess.CompletedProcess[str]:
    with the_client_tree():
        PLANT.write_text(markup + OWN_COLUMNS, encoding="utf-8")
        try:
            return subprocess.run(
                ["node", str(FRONTEND / "scripts" / "check_handrolled.js")],
                cwd=FRONTEND,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=600,
                check=False,
            )
        finally:
            PLANT.unlink(missing_ok=True)


def test_a_card_wall_with_columns_of_its_own_is_counted() -> None:
    answer = _counted('<div class="cards"><DecisionCard name="Wren Halloway" /></div>\n')

    assert answer.returncode == 1, "the hand-rolled gate passed a card wall with its own grid"
    assert "handrolled.card-wall" in answer.stderr
    assert PLANT.name in answer.stderr


def test_a_grid_of_anything_else_is_not_a_card_wall() -> None:
    answer = _counted('<div class="cards"><p>Wren Halloway</p></div>\n')

    assert "handrolled.card-wall" not in answer.stderr, answer.stderr
