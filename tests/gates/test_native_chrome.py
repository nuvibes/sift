# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate]

REPO = Path(__file__).resolve().parents[2]
GATE = REPO / "frontend" / "scripts" / "check_no_native_chrome.js"


def run_gate(project: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["node", str(project / "scripts" / "check_no_native_chrome.js")],
        cwd=project,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


DRESSED = """\
* {
  scrollbar-width: thin;
  scrollbar-color: var(--thumb) transparent;
}
::-webkit-scrollbar-thumb {
  background: var(--thumb);
}
input:not([type='checkbox']):not([type='radio']),
textarea,
select {
  background: var(--surface);
  border: 1px solid var(--line);
  color: var(--ink);
}
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    if shutil.which("node") is None:  # pragma: no cover
        pytest.skip("node is not installed")

    (tmp_path / "scripts").mkdir()
    (tmp_path / "src").mkdir()
    shutil.copy(GATE, tmp_path / "scripts" / "check_no_native_chrome.js")
    (tmp_path / "src" / "app.css").write_text(DRESSED, encoding="utf-8")
    return tmp_path


def component(project: Path, name: str, body: str) -> None:
    (project / "src" / name).write_text(body, encoding="utf-8")


def test_it_catches_a_title_attribute_on_an_element(project: Path) -> None:
    component(project, "Bad.svelte", '<button type="button" title="Hidden">x</button>\n')

    result = run_gate(project)
    assert result.returncode != 0
    assert "title=" in result.stderr


def test_it_catches_a_title_hiding_behind_an_arrow_function(project: Path) -> None:
    component(
        project,
        "Sneaky.svelte",
        '<button onclick={() => (open = !open)} title="Hidden">x</button>\n',
    )

    result = run_gate(project)
    assert result.returncode != 0
    assert "title=" in result.stderr


def test_it_catches_a_native_dialog(project: Path) -> None:
    component(project, "Shouty.svelte", "<script>\n  confirm('sure?');\n</script>\n")

    result = run_gate(project)
    assert result.returncode != 0
    assert "confirm()" in result.stderr


def test_it_catches_a_window_qualified_dialog_even_where_a_local_one_exists(
    project: Path,
) -> None:
    component(
        project,
        "Mixed.svelte",
        "<script>\n  function confirm() {}\n  window.confirm('sure?');\n</script>\n",
    )

    result = run_gate(project)
    assert result.returncode != 0
    assert "confirm()" in result.stderr


def test_it_catches_a_focus_ring_removed_and_not_replaced(project: Path) -> None:
    component(project, "Blind.svelte", "<style>\n  .x { outline: none; }\n</style>\n")

    result = run_gate(project)
    assert result.returncode != 0
    assert "focus" in result.stderr


def test_it_catches_the_global_stylesheet_no_longer_dressing_the_scrollbars(project: Path) -> None:
    (project / "src" / "app.css").write_text("body { margin: 0; }\n", encoding="utf-8")

    result = run_gate(project)
    assert result.returncode != 0
    assert "no scrollbar-width" in result.stderr
    assert "no scrollbar-color" in result.stderr
    assert "::-webkit-scrollbar-thumb" in result.stderr


def test_the_global_stylesheet_turning_the_scrollbar_off_is_not_dressing_it(project: Path) -> None:
    (project / "src" / "app.css").write_text(
        "* { scrollbar-width: none; scrollbar-color: var(--t) transparent; }\n"
        "::-webkit-scrollbar-thumb { background: var(--t); }\n",
        encoding="utf-8",
    )

    result = run_gate(project)
    assert result.returncode != 0
    assert "no scrollbar-width" in result.stderr


def test_a_comment_describing_the_rules_does_not_count_as_having_them(project: Path) -> None:
    (project / "src" / "app.css").write_text(
        "/* scrollbar-width: thin; scrollbar-color: var(--t) transparent;\n"
        "   ::-webkit-scrollbar-thumb { background: var(--t); } */\n",
        encoding="utf-8",
    )

    result = run_gate(project)
    assert result.returncode != 0
    assert "no scrollbar-width" in result.stderr


def test_it_catches_a_component_hiding_its_own_scrollbar(project: Path) -> None:
    component(project, "Endless.svelte", "<style>\n  .pane { scrollbar-width: none; }\n</style>\n")

    result = run_gate(project)
    assert result.returncode != 0
    assert "a hidden scrollbar" in result.stderr


def test_a_title_prop_on_a_component_is_not_a_tooltip(project: Path) -> None:
    component(
        project,
        "Fine.svelte",
        '<Placeholder title="Browse" />\n<ConfirmDialog title={question} consequence="x" />\n',
    )

    result = run_gate(project)
    assert result.returncode == 0, result.stderr


def test_a_local_function_named_confirm_is_allowed(project: Path) -> None:
    component(
        project,
        "Own.svelte",
        "<script>\n  function confirm() {\n    open = false;\n  }\n</script>\n",
    )

    result = run_gate(project)
    assert result.returncode == 0, result.stderr


def test_removing_the_outline_with_a_focus_style_beside_it_is_allowed(project: Path) -> None:
    component(
        project,
        "Sighted.svelte",
        "<style>\n  .x { outline: none; }\n  .x:focus-visible { box-shadow: var(--focus-ring); }\n</style>\n",
    )

    result = run_gate(project)
    assert result.returncode == 0, result.stderr


def test_the_gate_passes_on_the_real_tree() -> None:
    if shutil.which("node") is None:  # pragma: no cover
        pytest.skip("node is not installed")

    result = run_gate(REPO / "frontend")
    assert result.returncode == 0, f"the interface is showing native chrome:\n{result.stderr}"
