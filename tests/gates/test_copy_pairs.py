# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sentences the copy checks are measured by (`data/copy_pairs.json`).

A check that refuses a good sentence teaches people to write to the check. So each pair's `now` must
pass every word list, every copy rule that fails a build and its kind's shape, and the number of
`was` sentences at least one check refuses may only rise.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.gates import vocabulary

pytestmark = [pytest.mark.gate, pytest.mark.unit]

DATA: dict[str, Any] = json.loads(
    (Path(__file__).resolve().parent / "data" / "copy_pairs.json").read_text(encoding="utf-8")
)
PAIRS: list[dict[str, str]] = DATA["pairs"]
SHAPE = vocabulary.load()["message_shape"]


def faults(kind: str, text: str) -> list[str]:
    """Every check that refuses one sentence, a suggestion left out."""
    row = vocabulary.row_shape()
    found = [
        f"{check}: {hit}"
        for check in (*vocabulary.CHECKS, *vocabulary.HELD_AT_ZERO)
        for hit, _ in vocabulary.offences(check, text)
    ]
    found += [
        f"{name}: {entry['pattern']}"
        for name, meta in vocabulary.copy_rules().items()
        if meta["level"] != "suggestion"
        for entry in vocabulary.load()[name]
        if vocabulary.compile_pattern(entry).search(text)
    ]
    if kind == "message":
        said = [one for one in re.split(row["sentence_end"], text) if one.strip()]
        longest = max(len(re.findall(row["word"], one)) for one in said)
        if len(said) > SHAPE["sentences"] or longest > SHAPE["sentence_words"]:
            found.append("message_shape")
    else:
        found += [
            one for one in vocabulary.row_faults(kind, text) if row["levels"][one] != "suggestion"
        ]
    return found


@pytest.mark.parametrize("pair", PAIRS, ids=[one["now"][:40] for one in PAIRS])
def test_a_sentence_written_well_passes_every_check(pair: dict[str, str]) -> None:
    assert faults(pair["kind"], pair["now"]) == []


def test_the_checks_refuse_as_many_of_the_old_sentences_as_they_did() -> None:
    refused = sum(bool(faults(one["kind"], one["was"])) for one in PAIRS)
    assert refused >= DATA["refused_at_least"], f"only {refused} refused"
    assert refused <= DATA["refused_at_least"], (
        f"{refused} are refused now: raise refused_at_least in data/copy_pairs.json"
    )


def test_a_pair_changes_its_sentence() -> None:
    assert len(PAIRS) > 60
    assert not [one for one in PAIRS if one["was"] == one["now"]]
