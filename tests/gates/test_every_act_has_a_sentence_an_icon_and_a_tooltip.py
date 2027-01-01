# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from pathlib import Path

import pytest

from sift.kernel.access import sentences as say
from sift.kernel.access.history import _EVENT_KINDS, _LINKED_KINDS, KINDS
from sift.kernel.ledger import VERBS

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
MARKS_FILE = REPO / "frontend" / "src" / "lib" / "components" / "common" / "history.ts"

FILE = say.thing("asset", "a1", "holiday.mp4")
TAG = say.thing("tag", "t1", "poolside")

_FALLBACK = re.compile(r"^\S+ changed ")

_UNFILLED = re.compile(r"\{\w+\}")

_MARK = re.compile(r"^\s*(\w+):\s*'[a-z0-9_]+'", re.MULTILINE)

_NO_WORDS = say.means("a kind nobody declared")


def client_marks(source: str) -> set[str]:
    start = source.index("const MARKS")
    return set(_MARK.findall(source[start : source.index("\n};", start)]))


def sentence_gaps(verbs: Collection[str], feed: Mapping[str, object]) -> list[str]:
    gaps: list[str] = []
    for verb in sorted(verbs):
        if verb not in feed:
            gaps.append(f"{verb}: no row in sentences.FEED")
            continue
        said = {
            "the feed": say.text_of(
                say.feed_line(
                    verb,
                    by=say.YOU,
                    subjects=[("asset", FILE)],
                    object_kind="tag",
                    object_piece=TAG,
                ).pieces
            ),
            "a page": say.text_of(
                say.event_said(
                    verb,
                    by=say.YOU,
                    here=say.VANTAGE_FILE,
                    own=FILE,
                    about_kind="asset",
                    object_kind="tag",
                    object_id="t1",
                    object_name="poolside",
                ).pieces
            ),
        }
        for where, words in said.items():
            if not words.strip() or _UNFILLED.search(words) or _FALLBACK.match(words):
                gaps.append(f"{verb}: {where} says {words!r}")
    return gaps


def kinds_of(verbs: Collection[str], event_kinds: Mapping[str, str]) -> dict[str, set[str]]:
    return {
        verb: (
            {*_LINKED_KINDS.values(), "added"}
            if verb == "linked"
            else {event_kinds[verb]}
            if verb in event_kinds
            else set()
        )
        for verb in verbs
    }


def icon_gaps(
    verbs: Collection[str],
    event_kinds: Mapping[str, str],
    kinds: Collection[str],
    marks: Collection[str],
) -> list[str]:
    gaps: list[str] = []
    for verb, drawn in sorted(kinds_of(verbs, event_kinds).items()):
        if not drawn:
            gaps.append(f"{verb}: no kind in history._EVENT_KINDS, so it wears the Organize tray")
        for kind in sorted(drawn):
            if kind not in kinds:
                gaps.append(f"{verb}: drawn as {kind!r}, which history.KINDS does not declare")
            if kind not in marks:
                gaps.append(f"{verb}: drawn as {kind!r}, which has no glyph in MARKS (history.ts)")
    return gaps


def tooltip_gaps(kinds: Collection[str], means: Mapping[str, str]) -> list[str]:
    gaps: list[str] = []
    for kind in sorted(kinds):
        words = means.get(kind)
        if not words or words == _NO_WORDS:
            gaps.append(f"{kind}: no words in sentences.MEANS, so its tooltip says {_NO_WORDS!r}")
        elif re.search(r"\b(?:workbench|settled)\b", words, re.IGNORECASE):
            gaps.append(f"{kind}: its tooltip is the Organize tray's ({words!r})")
    return gaps


def all_gaps(
    verbs: Collection[str],
    feed: Mapping[str, object],
    event_kinds: Mapping[str, str],
    kinds: Collection[str],
    marks: Collection[str],
    means: Mapping[str, str],
) -> list[str]:
    drawn = {kind for found in kinds_of(verbs, event_kinds).values() for kind in found}
    return [
        *sentence_gaps(verbs, feed),
        *icon_gaps(verbs, event_kinds, kinds, marks),
        *tooltip_gaps({*kinds, *drawn}, means),
        *(
            f"{kind}: declared in history.KINDS with no glyph in MARKS (history.ts)"
            for kind in sorted(set(kinds) - set(marks))
        ),
    ]


@pytest.fixture(scope="module")
def marks() -> set[str]:
    return client_marks(MARKS_FILE.read_text(encoding="utf-8"))


def test_every_act_has_a_sentence_an_icon_and_a_tooltip(marks: set[str]) -> None:
    gaps = all_gaps(VERBS, say.FEED, _EVENT_KINDS, KINDS, marks, say.MEANS)
    assert not gaps, (
        "\nAn act the ledger can record is missing a sentence, an icon or a tooltip:\n\n  "
        + "\n  ".join(gaps)
        + "\n\nA sentence is a row in sentences.FEED that the builders say; an icon is a kind in"
        "\nhistory._EVENT_KINDS and history.KINDS with a glyph in MARKS (history.ts); a tooltip is"
        "\nthat kind's words in sentences.MEANS.\n"
    )


def test_no_sentence_is_written_for_a_verb_nothing_records() -> None:
    assert set(say.FEED) <= set(VERBS), sorted(set(say.FEED) - set(VERBS))


def test_a_planted_verb_is_refused_on_all_three_halves(marks: set[str]) -> None:
    planted = "invented_later"
    gaps = all_gaps({*VERBS, planted}, say.FEED, _EVENT_KINDS, KINDS, marks, say.MEANS)
    assert [gap for gap in gaps if gap.startswith(f"{planted}:")] == [
        f"{planted}: no row in sentences.FEED",
        f"{planted}: no kind in history._EVENT_KINDS, so it wears the Organize tray",
    ]
    gaps = all_gaps(
        {*VERBS, planted},
        {**say.FEED, planted: say.FEED["hidden"]},
        {**_EVENT_KINDS, planted: planted},
        (*KINDS, planted),
        marks,
        say.MEANS,
    )
    assert sorted(gap for gap in gaps if gap.startswith(f"{planted}:")) == sorted(
        [
            f"{planted}: the feed says 'You changed holiday.mp4'",
            f"{planted}: a page says 'You changed holiday.mp4'",
            f"{planted}: drawn as {planted!r}, which has no glyph in MARKS (history.ts)",
            f"{planted}: no words in sentences.MEANS, so its tooltip says {_NO_WORDS!r}",
            f"{planted}: declared in history.KINDS with no glyph in MARKS (history.ts)",
        ]
    )


def test_a_verb_the_builders_leave_to_the_fallback_is_refused() -> None:
    assert sentence_gaps({"hidden"}, {"hidden": say.FEED["hidden"]}) == []
    refused = sentence_gaps({"invented_later"}, {"invented_later": say.FEED["hidden"]})
    assert [gap.split(" says ")[0] for gap in refused] == [
        "invented_later: the feed",
        "invented_later: a page",
    ]


def test_a_tooltip_that_says_nothing_or_says_the_tray_is_refused() -> None:
    assert tooltip_gaps({"paused"}, {"paused": "Settled at the workbench"}) == [
        "paused: its tooltip is the Organize tray's ('Settled at the workbench')"
    ]
    assert tooltip_gaps({"paused"}, {}) == [
        f"paused: no words in sentences.MEANS, so its tooltip says {_NO_WORDS!r}"
    ]


def test_the_client_marks_are_really_being_read(marks: set[str]) -> None:
    assert {"added", "deleted", "paused", "song_named"} <= marks
    assert len(marks) >= len(KINDS)
