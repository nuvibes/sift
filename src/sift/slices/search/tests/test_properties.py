# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from sift.kernel.access import MIN_TEXT_TERM, AssetFilter, fts_contains, fts_match
from sift.kernel.access.query_words import _printable
from sift.slices.search.filters import (
    Presence,
    Term,
    _text,
    parse,
    parse_tokens,
    scalar,
    token_prefix,
)

NOW = 1_783_468_800

INTERESTING = '":,+-.. \t*^()[]{}\\/%_\x00\n' + "NEAR OR AND NOT"

# quirk: Hypothesis' characters() never generates a lone surrogate
SURROGATES = st.sampled_from([chr(point) for point in (0xD800, 0xDBFF, 0xDC00, 0xDFFF)])

PRESENT = st.sampled_from(
    ["beach", "sunset", "Jane", "Doe", "janed", "NEAR", "quoted", "caret", "dash", "paren"]
)

TEXT = st.one_of(
    st.text(
        alphabet=st.one_of(st.sampled_from(INTERESTING), SURROGATES, st.characters()),
        max_size=120,
    ),
    st.lists(st.one_of(PRESENT, st.sampled_from(INTERESTING)), min_size=1, max_size=4).map(
        " ".join
    ),
)

TOKENS = st.sampled_from(
    [
        "people",
        "accounts",
        "sites",
        "tags",
        "collections",
        "type",
        "rating",
        "fav",
        "in",
        "added",
        "duration",
        "colour",
        "TAGS",
        "Rating",
    ]
)

QUERY = st.one_of(
    TEXT,
    st.builds(lambda name, value: f"{name}:{value}", TOKENS, TEXT),
    st.lists(
        st.one_of(TEXT, st.builds(lambda name, value: f"{name}:{value}", TOKENS, TEXT)),
        max_size=5,
    ).map(" ".join),
)


@given(QUERY)
@settings(max_examples=400, suppress_health_check=[HealthCheck.too_slow])
def test_parsing_never_raises(typed: str) -> None:
    parsed = parse_tokens(typed)
    assert isinstance(parsed.leaves(), tuple)
    assert isinstance(parse({"q": typed, "tags": typed, "rating": typed}).leaves(), tuple)


@given(QUERY)
@settings(max_examples=400, suppress_health_check=[HealthCheck.too_slow])
def test_deciding_the_values_never_raises(typed: str) -> None:
    for leaf in parse_tokens(typed).leaves():
        if isinstance(leaf, Presence):
            continue
        assert scalar(leaf, now=NOW) is not None


@given(QUERY)
@settings(max_examples=400, suppress_health_check=[HealthCheck.too_slow])
def test_every_condition_a_query_produces_can_be_written_out(typed: str) -> None:
    for leaf in parse_tokens(typed).leaves():
        if isinstance(leaf, Presence) or not isinstance(leaf, Term):
            continue
        sql, bound = AssetFilter(where=scalar(leaf, now=NOW)).predicate()
        assert sql
        for name in bound:
            assert name.startswith("p") or name in {
                "text_match",
                "text_contains",
                "text_likes",
                "text_globs",
                "text_rank",
                "semantic_rank",
                "folder_ids_groups",
                "folder_depth_direct",
                "resume_min_ms",
            }


@given(QUERY)
@settings(max_examples=400, suppress_health_check=[HealthCheck.too_slow])
def test_the_caret_lookup_never_raises(typed: str) -> None:
    found = token_prefix(typed)
    if found is None:
        return
    assert isinstance(found.prefix, str)
    assert 0 <= found.at <= len(typed)


_ROW = 'NEAR OR AND NOT beach_sunset "quoted" a*b ^caret -dash (paren) column:filter'


@pytest.fixture(scope="module")
def index() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE VIRTUAL TABLE fts USING fts5(asset_id UNINDEXED, filename, path, tags, "
        "people, usernames, tokenize='trigram')"
    )
    connection.execute(
        "INSERT INTO fts VALUES ('one', ?, '/media/one.mp4', 'beach', 'Jane Doe', 'janed')",
        (_ROW,),
    )
    connection.execute(
        "INSERT INTO fts VALUES ('two', 'nothing_alike.mp4', '/media/two.mp4', '', '', '')"
    )
    connection.execute(
        "INSERT INTO fts VALUES ('three', 'plainname.mp4', '/media/three.mp4', '', '', '')"
    )
    yield connection
    connection.close()


@given(TEXT)
@settings(
    max_examples=400, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
def test_the_match_expression_is_always_executable(index: sqlite3.Connection, text: str) -> None:
    expression = fts_match(text)
    if expression is None:
        return
    index.execute("SELECT asset_id FROM fts WHERE fts MATCH ?", (expression,)).fetchall()


@given(TEXT)
@settings(
    max_examples=400, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
def test_a_match_only_ever_returns_rows_that_really_contain_the_text(
    index: sqlite3.Connection, text: str
) -> None:
    expression = fts_match(text)
    if expression is None:
        return
    terms = [
        cleaned.casefold()
        for cleaned in (_printable(term) for term in text.split())
        if len(cleaned) >= MIN_TEXT_TERM
    ]
    if not terms:
        return

    rows = index.execute(
        "SELECT filename, path, tags, people, usernames FROM fts WHERE fts MATCH ?",
        (expression,),
    ).fetchall()
    for row in rows:
        blob = " ".join(str(column) for column in row).casefold()
        for term in terms:
            assert term in blob, f"{term!r} matched a row that does not contain it"


def _decode(expression: str) -> list[str]:
    terms: list[str] = []
    index = 0
    while index < len(expression):
        assert expression[index] == '"', f"a literal does not start here: {expression[index:]!r}"
        index += 1
        current: list[str] = []
        while True:
            assert index < len(expression), "the expression ended inside a literal"
            if expression[index] == '"':
                if expression[index + 1 : index + 2] == '"':
                    current.append('"')
                    index += 2
                    continue
                index += 1
                break
            current.append(expression[index])
            index += 1
        terms.append("".join(current))
        if index < len(expression):
            assert expression[index : index + 5] == " AND ", "literals are joined by AND"
            index += 5
    return terms


@given(TEXT)
@settings(max_examples=400)
def test_the_expression_decodes_back_to_exactly_what_was_typed(text: str) -> None:
    expression = fts_match(text)
    if expression is None:
        return

    expected = [
        term
        for term in (_printable(part) for part in text.split())
        if term and len(term) >= MIN_TEXT_TERM
    ]
    assert _decode(expression) == expected


def test_the_escaping_is_doing_something() -> None:
    assert fts_match('NEAR OR "x"') == '"NEAR" AND """x"""'
    assert fts_contains('NEAR OR "x"') == '["OR"]'
    assert fts_match("beach sunset") == '"beach" AND "sunset"'
    assert fts_match("   ") is None
    assert fts_match(None) is None
    assert fts_match("bea\x00ch") == '"beach"'
    assert fts_match("\x00") is None


@given(TEXT)
@settings(max_examples=400)
def test_every_term_goes_to_exactly_one_of_the_two_paths(text: str) -> None:
    indexed = [] if fts_match(text) is None else _decode(fts_match(text) or "")
    short = [] if fts_contains(text) is None else json.loads(fts_contains(text) or "[]")

    words = [term for term in (_printable(part) for part in text.split()) if term]
    assert len(indexed) + len(short) == len(words)
    assert all(len(term) >= MIN_TEXT_TERM for term in indexed)


@given(TEXT)
@settings(
    max_examples=400, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
def test_the_short_term_pattern_is_always_executable(index: sqlite3.Connection, text: str) -> None:
    encoded = fts_contains(text)
    if encoded is None:
        return
    for term in json.loads(encoded):
        index.execute(
            "SELECT asset_id FROM fts WHERE filename LIKE '%' || ? || '%' ESCAPE '\\'", (term,)
        ).fetchall()


@given(TEXT)
@settings(
    max_examples=400, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
def test_a_short_term_only_matches_rows_that_really_contain_it(
    index: sqlite3.Connection, text: str
) -> None:
    encoded = fts_contains(text)
    if encoded is None:
        return
    words = [
        term
        for term in (_printable(part) for part in text.split())
        if len(term) < MIN_TEXT_TERM and term
    ]

    for term, typed in zip(json.loads(encoded), words, strict=True):
        rows = index.execute(
            "SELECT filename FROM fts WHERE filename LIKE '%' || ? || '%' ESCAPE '\\'", (term,)
        ).fetchall()
        for row in rows:
            assert typed.casefold() in str(row[0]).casefold()


@settings(max_examples=400, suppress_health_check=[HealthCheck.too_slow])
@given(TEXT)
def test_a_filter_that_exists_always_has_a_clause_for_its_words(text: str) -> None:
    normalised = " ".join(text.split()) or None
    try:
        made = AssetFilter(text=normalised)
    except Exception:
        assert fts_match(normalised) is None and fts_contains(normalised) is None
        return
    if made.text is None:
        return
    assert _text(made.text), made.text
