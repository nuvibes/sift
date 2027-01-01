# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sift.kernel.access.schema import _ADDED_AT_COLUMNS

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "src" / "sift"

WHEN = dict(_ADDED_AT_COLUMNS)

_JOINED = re.compile(r'"\s*\n\s*"')

_INSERT = re.compile(r"INSERT (?:OR IGNORE )?INTO (\w+)\s*\(([^)]*)\)", re.S)


def _guilty() -> list[str]:
    found: list[str] = []
    for path in sorted(SOURCE.rglob("*.py")):
        if "tests" in path.parts:
            continue
        text = _JOINED.sub("", path.read_text(encoding="utf-8", errors="replace"))
        text = re.sub(r"INSERT (?:OR IGNORE )?INTO \w+ \([^)]*\)\s*SELECT", "", text)
        for match in _INSERT.finditer(text):
            table, columns = match.group(1), match.group(2)
            column = WHEN.get(table)
            if column is None or re.search(rf"(?<![\w.]){column}\b", columns):
                continue
            found.append(f"{path.relative_to(REPO)}  INSERT {table}  ({columns.strip()[:70]})")
    return found


def test_every_write_of_a_membership_writes_when_it_was_made() -> None:
    guilty = _guilty()
    assert not guilty, (
        "these statements write a row whose moment the schema records and do not set it, so the\n"
        "rows they write read as having been made before anything wrote a moment down:\n\n  "
        + "\n  ".join(guilty)
        + "\n\nName the column in the statement and pass the moment beside it."
    )


def test_the_gate_can_see_a_statement_that_forgets() -> None:
    table, column = next(iter(WHEN.items()))
    # nosemgrep: sift-no-string-built-sql
    text = _JOINED.sub("", f'"INSERT INTO {table} (a, b) VALUES (?, ?)"')  # noqa: S608
    match = _INSERT.search(text)
    assert match is not None
    assert match.group(1) == table
    assert not re.search(rf"(?<![\w.]){column}\b", match.group(2))
