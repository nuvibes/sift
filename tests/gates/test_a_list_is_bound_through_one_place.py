# SPDX-License-Identifier: AGPL-3.0-or-later
"""A list of values reaches a statement through `in_clause` alone, and whole.

An engine binds only so many values in one statement, and a list that grows with the library
passes that. `in_clause` binds a long list as one value, so two things undo it: a caller that keeps
its statement and binds the list itself, and a row of marks written out by hand.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SOURCE = Path(__file__).resolve().parents[2] / "src" / "sift"

#: Marks written out by hand, counted per file, each with what bounds them.
BY_HAND: Mapping[str, tuple[int, str]] = {
    "kernel/db_hooks.py": (1, "the one place"),
    "kernel/access/catalog/take_back.py": (1, "one mark a column of a row"),
    "kernel/access/visibility_sums.py": (2, "one mark a column of a row, and of its key"),
}


def _sources() -> Iterator[tuple[str, ast.Module]]:
    for path in sorted(SOURCE.rglob("*.py")):
        if "tests" in path.parts:
            continue
        yield path.relative_to(SOURCE).as_posix(), ast.parse(path.read_text(encoding="utf-8"))


def _kept_whole(tree: ast.Module) -> Iterator[int]:
    """The line of each `in_clause` call whose answer is not kept as the statement and its values."""
    held: dict[int, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            held[id(child)] = parent
    for node in ast.walk(tree):
        match node:
            case ast.Call(func=ast.Name(id="in_clause")):
                pass
            case _:
                continue
        parent = held[id(node)]
        if isinstance(parent, ast.Starred):
            continue
        if isinstance(parent, ast.Assign) and len(parent.targets) == 1:
            match parent.targets[0]:
                case ast.Tuple(elts=[ast.Name(id=sql), ast.Name(id=values)]) if not (
                    sql.startswith("_") or values.startswith("_")
                ):
                    continue
        yield node.lineno


def _marks_by_hand(tree: ast.Module) -> Iterator[int]:
    """The line of each row of `?` built outside `in_clause`: a join or a repeat of the mark."""
    for node in ast.walk(tree):
        match node:
            case ast.Call(func=ast.Attribute(attr="join"), args=[inner]) if any(
                isinstance(one, ast.Constant) and one.value == "?" for one in ast.walk(inner)
            ):
                yield node.lineno


def test_every_caller_keeps_the_statement_and_the_values_in_clause_answers() -> None:
    dropped = [f"{name}:{line}" for name, tree in _sources() for line in _kept_whole(tree)]

    assert dropped == [], "bind what in_clause answers, never the list itself"


def test_no_row_of_marks_is_written_out_by_hand() -> None:
    found = Counter(name for name, tree in _sources() for _line in _marks_by_hand(tree))

    assert dict(found) == {name: count for name, (count, _why) in BY_HAND.items()}


def test_the_gate_sees_both_faults() -> None:
    dropped = ast.parse("sql, _ = in_clause(Q, ids)\nrows = run(sql, ids)\n")
    first = ast.parse("sql = in_clause(Q, ids)[0]\n")
    by_hand = ast.parse('marks = ",".join("?" * len(ids))\nmore = ", ".join("?" for _ in ids)\n')
    kept = ast.parse("sql, values = in_clause(Q, ids)\nsay(*in_clause(Q, ids))\n")

    assert list(_kept_whole(dropped)) == [1]
    assert list(_kept_whole(first)) == [1]
    assert list(_marks_by_hand(by_hand)) == [1, 2]
    assert list(_kept_whole(kept)) == []
    assert list(_marks_by_hand(kept)) == []
