# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

ROUTES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "routes"

HOLDS: dict[str, str] = {
    "[id]": "an id",
    "[person]": "a person's id",
    "[pile]": "a group of faces' id",
    "[queue]": "one of Organize's own queue names, a fixed list",
    "[[section]]": "one of Settings' own section names, a fixed list",
}


def varying(routes: Path) -> set[str]:
    return {path.name for path in routes.rglob("[[]*") if path.is_dir()}


def test_every_varying_part_of_an_address_is_an_id_or_a_fixed_word() -> None:
    found = varying(ROUTES)
    assert "[id]" in found, "no varying part was found: the gate is reading nothing"
    assert found - set(HOLDS) == set(), (
        "A new varying part of a page's address. If it holds an id or one of a fixed list of"
        " the program's own words, list it in HOLDS; a name from the library never goes here."
    )
    assert set(HOLDS) - found == set(), "listed in HOLDS and no longer a route"


def test_an_address_part_nobody_listed_is_caught(tmp_path: Path) -> None:
    (tmp_path / "people" / "[slug]").mkdir(parents=True)
    (tmp_path / "people" / "[id]").mkdir()
    (tmp_path / "people" / "[id]" / "+page.svelte").write_text("", encoding="utf-8")
    assert varying(tmp_path) == {"[slug]", "[id]"}
    assert varying(tmp_path) - set(HOLDS) == {"[slug]"}
