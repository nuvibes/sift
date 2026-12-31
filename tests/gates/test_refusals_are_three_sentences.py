# SPDX-License-Identifier: AGPL-3.0-or-later
"""A refusal a person reads is three sentences at most: what went wrong and what to do.

The client shows a refusal whole, in a toast or a failure line, so the limit is the one a confirm
keeps (`message_shape` in `data/vocabulary.json`, which `frontend/scripts/check_message_length.js`
reads too). Held at zero.
"""

from __future__ import annotations

import json
import re

import pytest

from tests.gates import server_copy
from tests.gates.vocabulary import VOCABULARY

SHAPE = json.loads(VOCABULARY.read_text(encoding="utf-8"))["message_shape"]
ROW = json.loads(VOCABULARY.read_text(encoding="utf-8"))["row_shape"]
_END = re.compile(ROW["sentence_end"])
_WORD = re.compile(ROW["word"])

pytestmark = [pytest.mark.gate, pytest.mark.unit]


def sentences(text: str) -> list[str]:
    """The sentences of a refusal, a substitution's gap read as nothing."""
    return [one for one in _END.split(text.strip()) if _WORD.search(one)]


def too_long(text: str) -> bool:
    said = sentences(text)
    return len(said) > SHAPE["sentences"] or any(
        len(_WORD.findall(one)) > SHAPE["sentence_words"] for one in said
    )


def test_the_check_counts_a_known_positive_and_passes_three_sentences() -> None:
    assert too_long("That file is damaged. Nothing was installed. Try again. Then restart Sift.")
    assert not too_long("That file is damaged. Nothing was installed. Try again.")
    assert not too_long("There isn't enough free space ({needed} GB). Free some, then try again.")


def test_no_refusal_says_more_than_three_sentences() -> None:
    found = [
        f"{one.path}:{one.line}  {one.text}"
        for one in server_copy.server_copy()
        if one.via.startswith("refusal:") and too_long(one.text)
    ]
    assert not found, (
        f"{len(found)} refusal(s) over {SHAPE['sentences']} sentences or "
        f"{SHAPE['sentence_words']} words a sentence:\n  " + "\n  ".join(found)
    )
