# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

import pytest

from tests.gates.client_copy import FRONTEND, ClientCopy, copied

pytestmark = [pytest.mark.gate]

GATE = "check_no_dead_css.js"

PLANTED = Path("src/lib/components/GateFixtureDeadCss.svelte")
_PLANT = """<div class="alive">nothing</div>

<style>
\t.alive {
\t\tcolor: var(--sift-ink);
\t}

\t.nothing-wears-this {
\t\tcolor: var(--sift-ink);
\t}
</style>
"""


def test_the_tree_has_no_rule_that_matches_nothing() -> None:
    answer = ClientCopy(FRONTEND).run(GATE)

    assert answer.returncode == 0, f"{answer.stdout}\n{answer.stderr}"


def test_a_planted_dead_rule_is_caught(tmp_path: Path) -> None:
    with copied(tmp_path, sources=False) as client, client.planted(PLANTED, _PLANT):
        answer = client.run(GATE)

    assert answer.returncode == 1, "the gate passed a rule that reaches no element"
    assert "nothing-wears-this" in answer.stderr
