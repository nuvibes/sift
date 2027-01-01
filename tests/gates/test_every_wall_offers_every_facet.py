# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sift.kernel.access import ADMIN_FACETS, FACETS
from sift.kernel.access.constraints import ADMIN_ENTITY_FACETS, ENTITY_FACETS
from sift.slices.download.router import DOWNLOAD_FACETS

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SOURCE = (
    Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "lib"
    / "components"
    / "shell"
    / "filter-types.ts"
)

LISTS = {
    "asset": "FACETS",
    "person": "PERSON_FACETS",
    "site": "SITE_FACETS",
    "tag": "TAG_FACETS",
    "collection": "COLLECTION_FACETS",
    "photo_set": "PHOTO_SET_FACETS",
    "song": "SONG_FACETS",
    "download": "DOWNLOAD_FACETS",
}

_DOWNLOAD_ADMIN = frozenset(DOWNLOAD_FACETS)

_ENTRY = re.compile(r"\{\s*key: '([a-z_]+)',([^}]*)\}")
_NAMED = re.compile(r"\b([A-Z_]+_FACET)\b")


def _without_comments(source: str) -> str:
    without_blocks = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", without_blocks)


def _named_entries(source: str) -> dict[str, tuple[str, str]]:
    found = {}
    for name, body in re.findall(r"const ([A-Z_]+_FACET): Facet = (\{.*?\});", source, re.DOTALL):
        entry = _ENTRY.search(body)
        assert entry is not None, f"{name} could not be read"
        found[name] = (entry.group(1), entry.group(2))
    return found


def _list(source: str, name: str) -> list[tuple[str, str]]:
    start = re.search(rf"(?:export )?const {name}(?:: readonly Facet\[\])? = \[", source)
    assert start is not None, f"{name} is not declared"
    depth = 0
    for at in range(start.end() - 1, len(source)):
        if source[at] == "[":
            depth += 1
        elif source[at] == "]":
            depth -= 1
            if depth == 0:
                body = source[start.end() : at]
                break
    else:
        raise AssertionError(f"{name} is not closed")
    named = _named_entries(source)
    entries: list[tuple[int, tuple[str, str]]] = [
        (found.start(), (found.group(1), found.group(2))) for found in _ENTRY.finditer(body)
    ]
    entries += [(found.start(), named[found.group(1)]) for found in _NAMED.finditer(body)]
    return [entry for _, entry in sorted(entries)]


def _server(subject: str) -> tuple[set[str], frozenset[str]]:
    if subject == "asset":
        return set(FACETS), ADMIN_FACETS
    if subject == "download":
        return set(DOWNLOAD_FACETS), _DOWNLOAD_ADMIN
    return set(ENTITY_FACETS[subject]), ADMIN_ENTITY_FACETS


@pytest.mark.parametrize("subject", sorted(LISTS))
def test_every_column_a_wall_offers_is_one_its_server_counts(subject: str) -> None:
    source = _without_comments(SOURCE.read_text())
    counted, _ = _server(subject)
    entries = _list(source, LISTS[subject])
    assert entries, f"{LISTS[subject]} could not be read"
    refused = [
        key
        for key, rest in entries
        if "span: true" not in rest and "retired: true" not in rest and key not in counted
    ]
    assert not refused, (
        f"the {subject} wall offers {refused}, which its server does not count for {subject}"
    )
    spans = [key for key, rest in entries if "span: true" in rest and key in counted]
    assert not spans, f"{spans} is a dimension the server groups by, so a column and not a span"


@pytest.mark.parametrize("subject", sorted(LISTS))
def test_every_dimension_a_server_counts_is_offered_by_its_wall(subject: str) -> None:
    source = _without_comments(SOURCE.read_text())
    counted, _ = _server(subject)
    offered = {key for key, _ in _list(source, LISTS[subject])}
    unoffered = sorted(counted - offered)
    assert not unoffered, (
        f"the server counts {unoffered} for {subject} and no column on that wall offers it"
    )


@pytest.mark.parametrize("subject", sorted(LISTS))
def test_a_column_is_admin_only_exactly_where_its_server_says(subject: str) -> None:
    source = _without_comments(SOURCE.read_text())
    counted, admin = _server(subject)
    for key, rest in _list(source, LISTS[subject]):
        if key not in counted:
            continue
        flagged = "admin: true" in rest
        assert flagged == (key in admin), (
            f"{subject}.{key}: the browser says admin-only is {flagged}, the server {key in admin}"
        )
