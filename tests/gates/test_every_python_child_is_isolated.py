# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every command that starts this interpreter starts it isolated (`-I`), as the server is: no
`PYTHON*` variable, user site folder or working directory decides what a child imports."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SRC = Path(__file__).resolve().parents[2] / "src" / "sift"


def _is_interpreter(node: ast.expr) -> bool:
    return ast.unparse(node) == "sys.executable"


def _launches() -> list[tuple[str, ast.List]]:
    found = []
    for path in sorted(SRC.rglob("*.py")):
        if "tests" in path.parts or "testing" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.List) and node.elts and _is_interpreter(node.elts[0]):
                found.append((f"{path.relative_to(SRC)}:{node.lineno}", node))
    return found


def test_the_launches_are_found() -> None:
    assert len(_launches()) >= 3


def test_every_command_starting_this_interpreter_isolates_it() -> None:
    loose = [
        where
        for where, command in _launches()
        if len(command.elts) < 2 or ast.unparse(command.elts[1]) != "'-I'"
    ]
    assert not loose, f"started without -I: {loose}"
