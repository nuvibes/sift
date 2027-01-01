# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
MAKES_AN_APP = "create_app"


def made_as_it_loads(source: str) -> list[int]:
    return [
        node.lineno
        for node in _run_by_the_import(ast.parse(source))
        if isinstance(node, ast.Call) and ast.unparse(node.func).endswith(MAKES_AN_APP)
    ]


def _run_by_the_import(node: ast.AST) -> Iterator[ast.AST]:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            continue
        if isinstance(child, ast.If) and "__main__" in ast.unparse(child.test):
            continue
        yield child
        yield from _run_by_the_import(child)


def test_no_module_makes_an_app_as_it_loads() -> None:
    found = [
        f"{path.relative_to(REPO).as_posix()}:{line}"
        for folder in ("src", "tests", "scripts")
        for path in sorted((REPO / folder).rglob("*.py"))
        if MAKES_AN_APP in (source := path.read_text(encoding="utf-8"))
        for line in made_as_it_loads(source)
    ]
    assert not found, (
        "these make the whole app as they are imported, so each test that imports them leans on"
        " every route and setting there is. Call create_app() where the app is used, or in a"
        " fixture:\n  " + "\n  ".join(found)
    )


@pytest.mark.parametrize(
    ("source", "lines"),
    [
        ("app = create_app()", [1]),
        ("class A:\n    app = main.create_app()", [2]),
        ("if READY:\n    app = create_app()", [2]),
        ("def app():\n    return create_app()", []),
        ("make = lambda: create_app()", []),
        ("if __name__ == '__main__':\n    run(create_app())", []),
    ],
)
def test_only_what_an_import_runs_is_found(source: str, lines: list[int]) -> None:
    assert made_as_it_loads(source) == lines
