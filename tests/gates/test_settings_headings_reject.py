# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

import pytest

from tests.gates.client_copy import ClientCopy

pytestmark = [pytest.mark.gate]

PANES = Path("src/lib/settings-ui")
GATE = "check_settings_headings.js"


def test_a_heading_written_by_hand_on_a_pane_is_caught(client: ClientCopy) -> None:
    with client.planted(PANES / "GateFixtureHandHeading.svelte", "<h2>Things</h2>\n<p>Rows.</p>\n"):
        answer = client.run(GATE)

    assert answer.returncode == 1, "the settings-headings gate passed a hand-written heading"
    assert "GateFixtureHandHeading" in answer.stderr


def test_a_heading_style_written_by_hand_on_a_pane_is_caught(client: ClientCopy) -> None:
    body = (
        "<div class='block'><p>Rows.</p></div>\n\n"
        "<style>\n"
        "\t.block :global(h3) {\n"
        "\t\tfont: var(--text-body-sm);\n"
        "\t}\n"
        "</style>\n"
    )
    with client.planted(PANES / "GateFixtureHandHeadingRule.svelte", body):
        answer = client.run(GATE)

    assert answer.returncode == 1, "the settings-headings gate passed a hand-written heading rule"
    assert "GateFixtureHandHeadingRule" in answer.stderr


def test_the_component_is_not_counted(client: ClientCopy) -> None:
    body = (
        "<script lang='ts'>\n"
        "\timport SectionHeading from '$lib/components/common/SectionHeading.svelte';\n"
        "</script>\n\n"
        "<SectionHeading>Things</SectionHeading>\n"
    )
    with client.planted(PANES / "GateFixtureComponentHeading.svelte", body):
        answer = client.run(GATE)

    assert "GateFixtureComponentHeading" not in answer.stderr, (
        "a heading drawn by SectionHeading was counted as hand-written"
    )
