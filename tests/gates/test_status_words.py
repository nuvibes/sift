# SPDX-License-Identifier: AGPL-3.0-or-later
"""The state of a piece of work is said in one of the decided words in the server's copy too.

The client's half is `frontend/scripts/check_status_words.js`; both read `status_words` in
`data/vocabulary.json` and judge a string the same way: its whole, or its first clause, with a
count and its unit taken off. Held at zero.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.gates import server_copy

pytestmark = [pytest.mark.gate, pytest.mark.unit]

WORDS = json.loads(
    (Path(__file__).parent / "data" / "vocabulary.json").read_text(encoding="utf-8")
)["status_words"]
RETIRED = {one["word"].lower(): one["instead"] for one in WORDS["retired"]}

_COUNT = re.compile(r"^[\d,]+\+?\s+(?:(?:files?|runs?|steps?|tasks?)\s+)?", re.IGNORECASE)
_CLAUSE = re.compile(r"\s\u2014\s|,\s|:\s")


def state_said(text: str) -> str:
    """The state a string's first clause says, lower case; a bare word counts only capitalised."""
    clause = _CLAUSE.split(re.sub(r"\.$", "", text.strip()))[0]
    word = _COUNT.sub("", clause).strip()
    return "" if word == clause and not re.match(r"[A-Z]", word) else word.lower()


@pytest.mark.parametrize(
    ("text", "retired"),
    [
        ("Landed", True),
        ("3 files Waiting", True),
        ("Finished, part-way through", True),
        ("Running now: 2 of 9", True),
        ("Done", False),
        ("12 files failed", False),
        ("Waiting for cookies", False),
        ("sent", False),
    ],
)
def test_the_rule_tells_a_retired_word_from_a_decided_one(text: str, retired: bool) -> None:
    assert (state_said(text) in RETIRED) is retired


def test_no_server_copy_says_a_retired_status_word() -> None:
    copy = server_copy.server_copy()
    assert len(copy) > 1500, f"only {len(copy)} server strings found, which cannot be right"
    found = [
        f"    {one.path}:{one.line}  {state_said(one.text)!r} -> "
        f"{RETIRED[state_said(one.text)]}\n        {one.text.strip()[:100]}"
        for one in copy
        if state_said(one.text) in RETIRED
    ]
    assert not found, (
        f"\n{len(found)} in server copy say a retired status word:\n\n"
        + "\n".join(found[:40])
        + "\n\nSay the decided word (tests/gates/data/vocabulary.json, status_words).\n"
    )
