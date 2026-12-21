# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every kind of thing History can count has its words, so a folded line never says "4 things".

A press of many acts is one line, its things counted by kind ("You deleted 4 backups"). The kinds
are the ones an event may name (`SubjectKind`); a kind written with no words fell back to "thing".
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import get_args

import pytest

from sift.kernel.access import sentences_folded
from sift.kernel.vocabulary import SubjectKind

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SOURCE = Path(__file__).resolve().parents[2] / "src" / "sift"

#: A kind as a History writer spells it: a subject's, or a decision's object's.
_WRITTEN = re.compile(r"""(?:LedgerSubject\(\s*kind|object_kind)\s*=\s*["']([a-z_]+)["']""")


def _written_kinds() -> set[str]:
    found: set[str] = set()
    for path in SOURCE.rglob("*.py"):
        if "tests" in path.parts:
            continue
        found.update(_WRITTEN.findall(path.read_text(encoding="utf-8")))
    return found


def test_every_kind_written_is_one_history_knows() -> None:
    written = _written_kinds()
    assert written, "the reader found no kind at all"
    assert written <= set(get_args(SubjectKind))


def test_every_kind_that_can_be_counted_has_its_words() -> None:
    countable = set(get_args(SubjectKind)) - sentences_folded.ONLY_ONE
    assert sorted(countable - set(sentences_folded._GROUP_WORDS)) == []
    for kind in countable:
        assert "thing" not in sentences_folded._counted(kind, 4)
