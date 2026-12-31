# SPDX-License-Identifier: AGPL-3.0-or-later
"""The docs site names nobody real: a person's or username's name in it is one from the cast.

`test_only_invented_names.py` holds the code to `names_cast.txt` and `names_phrases.txt`; this reads
the docs site with the same matcher and the same lists.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from tests.gates import test_only_invented_names as names

pytestmark = [pytest.mark.gate, pytest.mark.unit]

#: The files the docs site is written in; the rest are pictures and tool configuration.
WRITTEN = (".md", ".mdx", ".astro", ".mjs", ".ts", ".css")

#: Every route's function name in title case, generated from the code the other gate reads.
ROUTES = "docs-site/src/content/docs/developers/api.md"


def _named(text: str) -> Iterator[tuple[int, str]]:
    """Every name-shaped string and every filename's username in one docs file, by line."""
    yield from names._comment_candidates(1, text)
    for number, line in enumerate(text.splitlines(), 1):
        yield from ((number, name) for name in names._handles(line))


def _undeclared(text: str) -> list[tuple[int, str]]:
    allowed = names._declared("names_cast.txt") | names._declared("names_phrases.txt")
    return [(line, name) for line, name in _named(text) if not names._allowed(name, allowed)]


def _pages() -> list[str]:
    return [
        path
        for path in names._tracked("docs-site")
        if path.endswith(WRITTEN) and path != ROUTES and (names.REPO / path).exists()
    ]


def test_every_name_in_the_docs_is_one_this_project_invented() -> None:
    unknown = [
        f"  {name}  {path}:{line}"
        for path in _pages()
        for line, name in _undeclared((names.REPO / path).read_text(encoding="utf-8"))
    ]
    assert not unknown, "\n".join(
        [
            "",
            "The docs name somebody no list declares.",
            *unknown,
            "  A person or username in an example comes from tests/gates/data/names_cast.txt.",
            "  A phrase that is nobody goes in names_phrases.txt.",
        ]
    )


def test_the_pages_and_their_written_openings_are_read() -> None:
    read = set(_pages())
    assert "docs-site/src/content/docs/library/people.md" in read
    assert "docs-site/src/content/docs/whats-new.md" in read
    assert "docs-site/openings/settings/sites.md" in read
    assert ROUTES not in read


def test_a_real_name_in_a_page_is_refused() -> None:
    page = (
        "---\ntitle: People\n---\n\nThe Settings screen shows Somereal Person.\n"
        "![Anotherreal Person](a.jpg)\n\nNadia Vance is in the cast.\n"
        "`plantedhandle_1029384756_3141592653589793238_27182818284.jpg`\n"
    )
    assert _undeclared(page) == [
        (5, "Somereal Person"),
        (6, "Anotherreal Person"),
        (9, "plantedhandle"),
    ]
