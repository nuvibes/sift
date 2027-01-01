# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]

LOOKS_AT = (REPO / "src" / "sift", REPO / "tests")


def _test_files() -> list[Path]:
    found: list[Path] = []
    for root in LOOKS_AT:
        found.extend(
            path
            for path in root.rglob("test_*.py")
            if ".venv" not in path.parts and "__pycache__" not in path.parts
        )
    return sorted(found)


def _shadowed(body: list[ast.stmt]) -> list[str]:
    seen: dict[str, int] = {}
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test_"
        ):
            seen[node.name] = seen.get(node.name, 0) + 1
    return [name for name, count in seen.items() if count > 1]


def test_no_test_is_shadowed_by_a_later_one_of_the_same_name() -> None:
    files = _test_files()
    assert len(files) > 50, (
        f"only found {len(files)} test files: the walk is looking in the wrong place"
    )

    offences: list[str] = []
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        where = path.relative_to(REPO)
        for name in _shadowed(tree.body):
            offences.append(f"{where}: {name} is defined twice at the top level")
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                for name in _shadowed(node.body):
                    offences.append(f"{where}: {node.name}.{name} is defined twice")

    assert not offences, (
        "these tests are shadowed. The first of each pair never runs, and nothing reports it:\n"
        + "\n".join(offences)
    )


def test_the_gate_can_see_a_shadowed_test(tmp_path: Path) -> None:
    source = tmp_path / "test_planted.py"
    source.write_text(
        "def test_one() -> None:\n    pass\n\n\ndef test_one() -> None:\n    pass\n",
        encoding="utf-8",
    )

    assert _shadowed(ast.parse(source.read_text(encoding="utf-8")).body) == ["test_one"]


def test_two_classes_may_each_have_a_test_of_the_same_name() -> None:
    source = (
        "class TestOne:\n    def test_it_refuses(self) -> None:\n        pass\n\n\n"
        "class TestTwo:\n    def test_it_refuses(self) -> None:\n        pass\n"
    )
    tree = ast.parse(source)

    assert _shadowed(tree.body) == []
    for node in tree.body:
        assert isinstance(node, ast.ClassDef)
        assert _shadowed(node.body) == []
