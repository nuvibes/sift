# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
import textwrap
from collections.abc import Iterable
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
ROUTES = REPO / "frontend" / "src" / "routes"

GRID = "AssetGrid"

MACHINERY = ("Selection", "ActionBar")

ALLOWED: dict[str, str] = {
    "frontend/src/routes/downloads/+page.svelte": (
        "A queue, not a grid of files. The rows are downloads (links being fetched, some with no "
        "file yet and some that never will have one), drawn as DataRows, and what the bar does to "
        "the picked ones (pause, resume, try again, move to the front, remove from the list, "
        "cancel) is about the fetch, with no meaning for an asset."
    ),
}


if (REPO / "frontend/src/routes/design/+page.svelte").is_file():
    ALLOWED["frontend/src/routes/design/+page.svelte"] = (
        "The gallery, which draws every shared component as a specimen of itself. Its action bar "
        "is given a count by hand and acts on nothing, and its selection holds the specimens on "
        "the page rather than any file. A screen whose subject IS the components cannot reach "
        "them through a component."
    )


def _pages() -> list[Path]:
    return sorted(ROUTES.rglob("+page.svelte"))


def _imports(source: str) -> set[str]:
    found: set[str] = set()
    for line in re.findall(r"^\s*import\s+.*?;\s*$", source, re.MULTILINE | re.DOTALL):
        found.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", line))
    return found


def _builds_its_own(source: str) -> bool:
    brought_in = _imports(source)
    return all(name in brought_in for name in MACHINERY) and GRID not in brought_in


def test_no_screen_builds_a_second_grid_of_files() -> None:
    offenders: list[str] = []
    for page in _pages():
        relative = page.relative_to(REPO).as_posix()
        if relative in ALLOWED:
            continue
        if _builds_its_own(page.read_text(encoding="utf-8")):
            offenders.append(relative)

    assert not offenders, textwrap.dedent(
        f"""
        These screens assemble their own grid of files instead of drawing the one component:

        {chr(10).join("          " + name for name in offenders)}

        Everything that makes a grid a grid (the layout, the selection gesture, the action bar,
        the menu) lives in {GRID}. A screen that needs a grid of files draws it and passes the
        query it wants; anything that component cannot yet do, it gains.

        A second copy does not fail. It drifts: one gets the next fix and the other does not, and
        nothing says which is right.
        """
    ).strip()


def test_the_gate_can_see_the_shape_it_is_for() -> None:
    invented = (
        "import ActionBar from '$lib/components/common/ActionBar.svelte';\n"
        "import { Selection } from '$lib/components/common/selection.svelte';\nimport Tile from 'x';"
    )

    brought_in = _imports(invented)

    assert all(name in brought_in for name in MACHINERY)
    assert GRID not in brought_in


def test_every_screen_made_of_files_is_still_found_by_the_scan() -> None:
    pages = _pages()

    assert len(pages) > 5
    assert any(GRID in _imports(page.read_text(encoding="utf-8")) for page in pages)


def needless(allowed: Iterable[str], folder: Path) -> list[str]:
    return [
        name
        for name in allowed
        if not (folder / name).is_file()
        or not _builds_its_own((folder / name).read_text(encoding="utf-8"))
    ]


def test_every_screen_let_off_builds_a_grid_of_its_own() -> None:
    assert needless(ALLOWED, REPO) == [], (
        "these entries of ALLOWED excuse nothing: the screen is gone, or draws the one grid. Take "
        "them off the list."
    )


def test_a_screen_let_off_for_nothing_is_found(tmp_path: Path) -> None:
    own = (
        "import ActionBar from '$lib/components/common/ActionBar.svelte';\n"
        "import { Selection } from '$lib/components/common/selection.svelte';\n"
    )
    (tmp_path / "own.svelte").write_text(own, encoding="utf-8")
    (tmp_path / "mended.svelte").write_text(
        own + "import AssetGrid from '$lib/components/AssetGrid.svelte';\n", encoding="utf-8"
    )
    assert needless(["own.svelte", "mended.svelte", "gone.svelte"], tmp_path) == [
        "mended.svelte",
        "gone.svelte",
    ]
