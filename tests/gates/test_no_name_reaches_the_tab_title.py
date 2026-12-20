# SPDX-License-Identifier: AGPL-3.0-or-later
"""A screen's tab title never holds a name from the library.

The title is shown in the tab strip and the window switcher and is kept in the browser's history,
none of which Hidden can take a name back from: a person hidden tomorrow would still be named in
yesterday's history. So a title is a screen's own fixed words. One written from data fails here
until it is a literal, or is listed in `WORDS_ONLY` with what it holds.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.gates import PLANTED_PREFIX

pytestmark = [pytest.mark.gate, pytest.mark.unit]

CLIENT = Path(__file__).resolve().parents[2] / "frontend" / "src"

_TITLE = re.compile(r"<title>(.*?)</title>", re.DOTALL)

#: The titles written as an expression that holds only words of the program's own.
WORDS_ONLY: dict[tuple[str, str], str] = {
    ("routes/insights/+page.svelte", "{INSIGHTS_WORDS.title}"): "the screen's name, a constant",
    ("routes/insights/stats/+page.svelte", "{STATS_WORDS.title}"): "the screen's name, a constant",
    ("lib/components/entity/NewEntity.svelte", "{heading}"): "New, and the kind of thing made",
    (
        "routes/organize/[queue]/+page.svelte",
        "{here?.title ?? 'Organize'}",
    ): "a queue's own name, one of a fixed list",
}


def titles(root: Path) -> list[tuple[str, str]]:
    """Every tab title a screen under `root` writes, with the file it is in."""
    found: list[tuple[str, str]] = []
    for path in sorted(root.rglob("*.svelte")):
        if path.name.startswith(PLANTED_PREFIX):
            continue
        rel = path.relative_to(root).as_posix()
        found.extend((rel, said.strip()) for said in _TITLE.findall(path.read_text("utf-8")))
    return found


def from_data(found: list[tuple[str, str]], words_only: dict[tuple[str, str], str]) -> list[str]:
    """The titles written from something other than fixed words."""
    return [
        f"{rel}: <title>{said}</title>"
        for rel, said in found
        if "{" in said and (rel, said) not in words_only
    ]


def test_every_tab_title_is_fixed_words() -> None:
    found = titles(CLIENT)
    assert len(found) > 20, "the titles were not found: the gate is reading nothing"
    named = from_data(found, WORDS_ONLY)
    assert not named, (
        "\nThese tab titles are written from data, so a name from the library can reach the tab,"
        "\nthe window switcher and the browser's history. Write the screen's own fixed words:\n\n  "
        + "\n  ".join(named)
    )
    unused = sorted(set(WORDS_ONLY) - set(found))
    assert not unused, f"listed in WORDS_ONLY and no longer written: {unused}"


def test_a_title_written_from_a_name_is_caught(tmp_path: Path) -> None:
    screen = tmp_path / "routes" / "people" / "[id]"
    screen.mkdir(parents=True)
    (screen / "+page.svelte").write_text(
        "<svelte:head><title>{person?.name ?? 'Person'}</title></svelte:head>\n"
        "<svelte:head>\n\t<title>People</title>\n</svelte:head>\n",
        encoding="utf-8",
    )
    found = titles(tmp_path)
    assert found == [
        ("routes/people/[id]/+page.svelte", "{person?.name ?? 'Person'}"),
        ("routes/people/[id]/+page.svelte", "People"),
    ]
    assert from_data(found, {}) == [
        "routes/people/[id]/+page.svelte: <title>{person?.name ?? 'Person'}</title>"
    ]
    assert from_data(found, {found[0]: "listed"}) == []
