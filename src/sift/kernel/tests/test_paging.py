# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from sift.kernel.paging import resume_at

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[4]
SLICES = ROOT / "src" / "sift" / "slices"
SCHEMA = ROOT / "frontend" / "openapi.json"


def test_the_row_itself_wins_over_where_the_page_was() -> None:
    assert resume_at(40, 24) == 40
    assert resume_at(0, 24) == 0, "the row at the very top is found, not missing"


def test_a_row_that_is_gone_opens_where_the_page_was() -> None:
    assert resume_at(None, 48) == 48


def test_an_address_naming_neither_opens_the_top() -> None:
    assert resume_at(None, None) == 0


def test_a_negative_offset_is_the_top() -> None:
    assert resume_at(None, -5) == 0


def _routes_taking_from() -> list[tuple[str, str]]:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    found: list[tuple[str, str]] = []
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            names = {one["name"] for one in operation.get("parameters", []) if one["in"] == "query"}
            if "from" in names:
                found.append((f"{method.upper()} {path}", "near" if "near" in names else ""))
    return found


def test_every_route_that_takes_from_takes_near_too() -> None:
    routes = _routes_taking_from()
    assert len(routes) >= 14, "the schema should list every wall's route; read the wrong file?"
    missing = [route for route, near in routes if not near]
    assert not missing, f"these take `from` and not `near`: {missing}"


def _own_copies_of_the_rule(source: str) -> list[int]:
    lines: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.IfExp)
            and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name)
            and node.test.left.id == "at"
            and isinstance(node.orelse, ast.Constant)
            and isinstance(node.orelse.value, int)
        ):
            lines.append(node.lineno)
    return lines


def test_no_route_writes_the_rule_out_for_itself() -> None:
    copies = [
        f"{path.relative_to(ROOT)}:{line}"
        for path in sorted(SLICES.glob("*/router*.py"))
        for line in _own_copies_of_the_rule(path.read_text(encoding="utf-8"))
    ]
    assert not copies, f"resolve an anchor through `resume_at`, not by hand: {copies}"


def test_the_copy_finder_finds_a_copy() -> None:
    planted = "offset = at if at is not None else 0\n"
    assert _own_copies_of_the_rule(planted) == [1]
    assert _own_copies_of_the_rule("offset = resume_at(at, near)\n") == []
