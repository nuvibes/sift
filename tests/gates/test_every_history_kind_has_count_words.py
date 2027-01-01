# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path
from typing import get_args

import pytest

from sift.kernel.access import sentences_things
from sift.kernel.vocabulary import SubjectKind

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SOURCE = Path(__file__).resolve().parents[2] / "src" / "sift"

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
    countable = set(get_args(SubjectKind)) - sentences_things.ONLY_ONE
    assert sorted(countable - set(sentences_things.KIND_WORDS)) == []
    for kind in countable:
        assert "thing" not in sentences_things.counted(kind, 4)
