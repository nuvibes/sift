# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from sift.kernel.access import FACETS, FACETS_RENAMED
from sift.kernel.access.constraints import ENTITY_FACETS
from sift.kernel.access.media_filters import ALIASES, Field
from sift.kernel.ingress import Reason
from sift.kernel.jobs.failure_words import VERDICT_WORDS
from sift.slices.download.router import DOWNLOAD_FACETS
from sift.slices.search.filters import FILTERS, LEFT_OUT_WAYS

pytestmark = pytest.mark.unit

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


def _spelling(label: str) -> str:
    return label.strip().casefold().replace(" ", "_")


def test_every_label_is_a_spelling_the_parser_takes() -> None:
    for entry in FILTERS:
        spelling = _spelling(entry.label)
        assert spelling == entry.field.value or ALIASES.get(spelling) is entry.field, (
            f"{entry.label!r} labels {entry.field.value!r} and is not a spelling of it"
        )
        assert "_" not in entry.label, entry.label
        assert entry.label[0].isupper(), entry.label


def test_a_label_is_drawn_on_the_row_it_put_there() -> None:
    source = (FRONTEND / "lib" / "components" / "shell" / "SearchSuggestions.svelte").read_text()
    assert "marked(row.filter.label)" in source, "the filter row stopped drawing its label"
    assert "marked(row.filter.example)" in source, "the filter row stopped drawing its example"


def test_every_field_is_offered_exactly_once() -> None:
    offered = [entry.field for entry in FILTERS]
    assert sorted(offered, key=lambda f: f.value) == sorted(Field, key=lambda f: f.value)
    assert len(offered) == len(set(offered))


def test_a_facets_other_spelling_agrees_with_the_language() -> None:
    for other, canonical in FACETS_RENAMED.items():
        assert other in ALIASES, (
            f"the kernel takes {other!r} and the language has never heard of it"
        )
        assert ALIASES[other].value == canonical, other
        assert canonical in FACETS, canonical


def test_every_facet_dimension_is_a_filter() -> None:
    tokens = {field.value for field in Field}
    for dimension in FACETS:
        assert dimension in tokens, dimension


def _without_comments(source: str) -> str:
    without_blocks = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", without_blocks)


def _ts_string_list(source: str, name: str) -> list[str]:
    source = _without_comments(source)
    start = source.index(f"export const {name} = [")
    depth = 0
    for at in range(start, len(source)):
        if source[at] == "[":
            depth += 1
        elif source[at] == "]":
            depth -= 1
            if depth == 0:
                return re.findall(r"'([^']+)'", source[start : at + 1])
    raise AssertionError(f"{name} is not closed")


def test_the_browser_knows_every_field_and_every_old_spelling() -> None:
    listed = _ts_string_list(
        (FRONTEND / "lib" / "search" / "search.svelte.ts").read_text(), "FIELDS"
    )

    wanted = {field.value for field in Field} | set(ALIASES)
    assert set(listed) == wanted, sorted(wanted.symmetric_difference(listed))
    assert len(listed) == len(set(listed)), "a field is listed twice"

    current = [name for name in listed if name not in ALIASES]
    assert listed[: len(current)] == current, "an old spelling is listed before a current one"


_PANEL_ENTRY = re.compile(r"\{ key: '([a-z_]+)', label: '([^']+)'([^}]*)\}")


READS_AS: dict[str, Field] = {"songs": Field.MUSIC}


def test_the_facet_panel_offers_dimensions_that_exist() -> None:
    source = (FRONTEND / "lib" / "components" / "shell" / "filter-types.ts").read_text()
    listed = _PANEL_ENTRY.findall(source)
    assert listed, "the facet list could not be read"

    assert len(listed) == source.count("{ key: '"), "an entry in the panel's list was not read"

    labels = {entry.field.value: entry.label for entry in FILTERS}
    tokens = {field.value for field in Field}
    entity = {key for subject in ENTITY_FACETS.values() for key in subject} | set(DOWNLOAD_FACETS)
    for key, label, rest in listed:
        if "span: true" in rest:
            assert key in tokens, f"the panel's span {key!r} is not a filter the parser takes"
            assert key not in FACETS, (
                f"{key!r} IS a dimension the server groups by, so it is a column and not a span"
            )
        else:
            assert key in FACETS or key in entity, (
                f"the panel offers {key!r}, which nothing on the server groups by"
            )
        named = key if key in tokens else ALIASES.get(key, None) and ALIASES[key].value
        if key in READS_AS:
            named = READS_AS[key].value
        if named is None:
            assert key in entity, f"{key!r} is neither a filter nor a facet of anything"
            continue
        assert label == labels[named], (
            f"the panel calls {key!r} {label!r}, the language {labels[named]!r}"
        )


BANDED = {
    "duration": "DURATION_BANDS",
    "size": "SIZE_BANDS",
}


def _server_bands(dimension: str) -> list[str]:
    _, expression = FACETS[dimension]
    return re.findall(r"THEN '([^']+)'", expression) + re.findall(r"ELSE '([^']+)'", expression)


def _browser_bands(source: str, table: str) -> list[str]:
    without = _without_comments(source)
    start = without.index(f"const {table}: Record<string, string> = {{")
    end = without.index("};", start)
    return re.findall(r"'([^']*)'\s*:", without[start:end])


def test_every_band_the_server_cuts_has_a_word_on_it() -> None:
    source = (FRONTEND / "lib" / "components" / "shell" / "facet-labels.ts").read_text()
    for dimension, table in BANDED.items():
        cut = _server_bands(dimension)
        said = _browser_bands(source, table)
        assert cut, f"the {dimension} column's bands could not be read"
        assert said, f"{table} could not be read"
        assert cut == said, (
            f"the {dimension} column cuts {cut} and the browser has words for {said}"
        )


def test_json_shape_of_the_offer_is_unchanged() -> None:
    folder = next(entry for entry in FILTERS if entry.field is Field.IN)
    assert json.loads(json.dumps({"field": folder.field.value, "label": folder.label})) == {
        "field": "in",
        "label": "Folder",
    }


def _ts_const_list(source: str, name: str) -> list[str]:
    without = _without_comments(source)
    start = without.index(f"export const {name} = [")
    end = without.index("]", start)
    return re.findall(r"'([^']+)'", without[start:end])


def test_every_product_the_importing_pane_says_left_out_about_is_a_left_out_value() -> None:
    source = (FRONTEND / "lib" / "library" / "importing.ts").read_text()
    drawn = _ts_const_list(source, "GENERATE_PRODUCTS") + _ts_const_list(
        source, "IDENTIFY_PRODUCTS"
    )
    assert len(drawn) >= 7, f"the pane's products could not be read: {drawn}"
    for key in drawn:
        assert key in LEFT_OUT_WAYS, f"left_out: does not take {key!r}"
        assert LEFT_OUT_WAYS[key].value == key, f"left_out:{key} names {LEFT_OUT_WAYS[key]!r}"


def test_a_left_out_file_and_a_refused_file_say_one_reason_in_the_same_words() -> None:
    source = (FRONTEND / "lib" / "settings-ui" / "refused.svelte.ts").read_text()
    without = _without_comments(source)
    start = without.index("const WHY: Record<string, string> = {")
    end = without.index("};", start)
    said = {
        key: single or double
        for key, single, double in re.findall(
            r"(\w+): (?:'([^']*)'|\"([^\"]*)\")", without[start:end]
        )
    }
    shared = {reason.value for reason in Reason} & set(said)
    assert len(shared) >= 8, f"the refusal list could not be read: {sorted(said)}"
    for code in shared:
        words = said[code]
        assert VERDICT_WORDS[code] == f"{words[0].upper()}{words[1:]}.", code
