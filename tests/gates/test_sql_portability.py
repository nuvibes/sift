# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]

SEARCHED = ("src", "tests", "scripts")

SQL_OPENING = re.compile(
    r"^\s*(SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|PRAGMA|WITH|REPLACE)\b", re.IGNORECASE
)

GROUPED_NUMBER = re.compile(r"\b\d+_\d")


def _sql_strings(source: str) -> list[str]:
    return [
        node.value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and SQL_OPENING.search(node.value)
    ]


def test_no_sql_uses_a_digit_separator() -> None:
    offenders = []
    for directory in SEARCHED:
        for path in (REPO / directory).rglob("*.py"):
            for statement in _sql_strings(path.read_text()):
                found = GROUPED_NUMBER.search(statement)
                if found:
                    offenders.append(f"{path.relative_to(REPO)}: {found.group(0)}")

    assert offenders == [], (
        "SQLite before 3.46 cannot read a digit separator, so these are a syntax error there: "
        f"{offenders}"
    )
