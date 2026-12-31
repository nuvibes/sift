# SPDX-License-Identifier: AGPL-3.0-or-later
"""A delete and the scan's sweep forget nothing on the disk's first "not there".

Windows says it of a file that is there and whose path it will not take, and the entry went with
its marks. `unlinking.or_confirmed` looks a second time and raises `ConfirmedGone`; the sweep asks
`still_there.gone`. No other code here may take a "not there" for itself.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SLICES = Path(__file__).resolve().parents[2] / "src" / "sift" / "slices"
FILES = (*sorted((SLICES / "delete").glob("*.py")), SLICES / "library_roots" / "sweeping.py")

#: The one place that hears the disk's own "not there".
THE_RULE = "or_confirmed"

_ABSENT = frozenset({"FileNotFoundError", "ENOENT", "is_absence"})
_LOOKS = frozenset({"exists", "lexists"})


def _names(node: ast.AST) -> set[str]:
    return {
        one.id if isinstance(one, ast.Name) else one.attr
        for one in ast.walk(node)
        if isinstance(one, (ast.Name, ast.Attribute))
    }


def _believed(tree: ast.AST, *, inside: str = "") -> Iterator[int]:
    """The lines that catch, compare or ask for a "not there" outside the rule."""
    for node in ast.iter_child_nodes(tree):
        here = node.name if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else inside
        if isinstance(node, ast.ExceptHandler) and node.type is not None:
            asked = _names(node.type) & _ABSENT
        elif isinstance(node, ast.Compare):
            asked = _names(node) & _ABSENT
        elif isinstance(node, ast.Call):
            called = _names(node.func)
            asked = called & (_LOOKS | {"is_absence"})
            if called & {"suppress", "isinstance"}:
                asked = {name for one in node.args for name in _names(one)} & _ABSENT
        else:
            asked = set()
        if asked and here != THE_RULE:
            yield node.lineno
        yield from _believed(node, inside=here)


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name)
def test_no_first_not_there_is_believed(path: Path) -> None:
    found = [f"{path.name}:{line}" for line in _believed(ast.parse(path.read_text("utf-8")))]
    assert not found, f"use `or_confirmed` or `still_there.gone`: {found}"


def test_the_rule_is_there() -> None:
    tree = ast.parse((SLICES / "delete" / "unlinking.py").read_text("utf-8"))
    (rule,) = (one for one in ast.walk(tree) if getattr(one, "name", "") == THE_RULE)
    assert {"FileNotFoundError", "gone", "ConfirmedGone"} <= _names(rule)


@pytest.mark.parametrize(
    "line",
    [
        "try:\n    go()\nexcept FileNotFoundError:\n    pass",
        "try:\n    go()\nexcept (PermissionError, FileNotFoundError) as error:\n    pass",
        "with contextlib.suppress(FileNotFoundError):\n    go()",
        "if isinstance(error, FileNotFoundError):\n    pass",
        "if error.errno == errno.ENOENT:\n    pass",
        "if is_absence(error, under=root):\n    pass",
        "if not path.exists():\n    pass",
        "if not os.path.exists(system_path(path)):\n    pass",
    ],
)
def test_a_new_one_is_found(line: str) -> None:
    assert list(_believed(ast.parse(line)))


def test_what_was_confirmed_may_be_caught() -> None:
    assert not list(_believed(ast.parse("try:\n    go()\nexcept ConfirmedGone:\n    pass")))
