# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import importlib
import re
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "src" / "sift"

_JOINED = re.compile(r'"\s*\n\s*"')

_HEAD = re.compile(r"INSERT (?:OR (?:IGNORE|REPLACE) )?INTO \w+\s*\(", re.S)


def _balanced(text: str, opened: int) -> tuple[str, int] | None:
    depth, quoted = 0, False
    for i in range(opened, len(text)):
        if text[i] == "'":
            quoted = not quoted
        elif quoted:
            continue
        elif text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return text[opened + 1 : i], i
    return None


def _count(names: str) -> int:
    items, depth, quoted, current = 0, 0, False, ""
    for ch in names:
        if ch == "'":
            quoted = not quoted
        elif not quoted and ch == "(":
            depth += 1
        elif not quoted and ch == ")":
            depth -= 1
        if ch == "," and depth == 0 and not quoted:
            items += 1 if current.strip() else 0
            current = ""
        else:
            current += ch
    return items + (1 if current.strip() else 0)


def test_every_insert_binds_as_many_values_as_it_names_columns() -> None:
    guilty = []
    for path in sorted(SOURCE.rglob("*.py")):
        text = _JOINED.sub("", path.read_text(encoding="utf-8", errors="replace"))
        for match in _HEAD.finditer(text):
            names = _balanced(text, match.end() - 1)
            if names is None:
                continue
            column_text, after = names
            rest = text[after + 1 : after + 40]
            if not re.match(r"\s*VALUES\s*\(", rest):
                continue
            opened = text.index("(", after + 1)
            binding = _balanced(text, opened)
            if binding is None:
                continue
            columns, values = _count(column_text), _count(binding[0])
            if columns == values:
                continue
            line = text[: match.start()].count("\n") + 1
            statement = " ".join(text[match.start() : binding[1] + 1].split())[:90]
            guilty.append(
                f"{path.relative_to(REPO)}:{line}  {columns} columns, {values} values\n"
                f"      {statement}"
            )

    assert not guilty, (
        "these statements name a different number of columns than they bind values, and SQLite\n"
        "will not say so until the moment somebody presses the button that runs one:\n\n  "
        + "\n  ".join(guilty)
    )


_A_READ = re.compile(r"\(\s*(?:SELECT|WITH|VALUES)\b", re.I)
_SELECT = re.compile(r"\s*(?:WITH\b.*?\b)?SELECT\b(.*)", re.I | re.S)
_ANY_NUMBER = re.compile(r"\b(?:GROUP\s+BY|HAVING|LIMIT|OFFSET|UNION|INTERSECT|EXCEPT)\b", re.I)
_AGGREGATE = re.compile(
    r"\b(COUNT|SUM|TOTAL|AVG|MIN|MAX|GROUP_CONCAT|JSON_GROUP_ARRAY|JSON_GROUP_OBJECT)\s*\(", re.I
)

Said = Callable[[ast.expr], str | None]


def always_one_row(sql: str) -> bool:
    text = re.sub(r"--[^\n]*", "", sql)
    while inner := _A_READ.search(text):
        read = _balanced(text, inner.start())
        if read is None:
            return False
        text = f"{text[: inner.start()]} {text[read[1] + 1 :]}"
    asked = _SELECT.fullmatch(text)
    if asked is None or _ANY_NUMBER.search(asked[1]):
        return False
    columns, *source = re.split(r"\bFROM\b", asked[1], maxsplit=1, flags=re.I)
    if not source:
        return not re.search(r"\bWHERE\b", columns, re.I)
    for call in _AGGREGATE.finditer(columns):
        given = _balanced(columns, call.end() - 1)
        if given is None or re.match(r"\s*OVER\b", columns[given[1] + 1 :], re.I):
            continue
        if call[1].upper() not in ("MIN", "MAX") or _count(given[0]) == 1:
            return True
    return False


def _said_in(module: object) -> Said:
    def said(node: ast.expr) -> str | None:
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = said(node.left), said(node.right)
            return None if left is None or right is None else left + right
        if isinstance(node, ast.Name):
            value = getattr(module, node.id, None)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            value = getattr(getattr(module, node.value.id, None), node.attr, None)
        else:
            value = node.value if isinstance(node, ast.Constant) else None
        value = getattr(value, "sql", value)
        return value if isinstance(value, str) else None

    return said


def _unwaited(node: ast.expr) -> ast.expr:
    return node.value if isinstance(node, ast.Await) else node


def _answers_one_row(node: ast.expr, said: Said) -> bool:
    call = _unwaited(node)
    if not isinstance(call, ast.Call):
        return False
    if isinstance(call.func, ast.Name):
        return call.func.id == "sole_row"
    if not isinstance(call.func, ast.Attribute):
        return False
    if call.func.attr == "fetchone":
        cursor = _unwaited(call.func.value)
        if not isinstance(cursor, ast.Call):
            return False
        call = cursor
    elif call.func.attr != "fetch_one":
        return False
    sql = said(call.args[0]) if call.args else None
    return sql is not None and always_one_row(sql)


def _tests(node: ast.AST) -> Iterator[ast.expr]:
    if isinstance(node, ast.If | ast.IfExp | ast.While | ast.Assert):
        yield node.test
    elif isinstance(node, ast.BoolOp):
        yield from node.values
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        yield node.operand
    elif isinstance(node, ast.Compare) and isinstance(node.ops[0], ast.Is | ast.IsNot):
        against = node.comparators[0]
        if isinstance(against, ast.Constant) and against.value is None:
            yield node.left


def needless_guards(source: str, said: Said) -> list[int]:
    found = set()
    for holder in ast.walk(ast.parse(source)):
        for block in (getattr(holder, part, None) for part in ("body", "orelse", "finalbody")):
            for at, made in enumerate(block if isinstance(block, list) else []):
                if not isinstance(made, ast.Assign) or not isinstance(made.targets[0], ast.Name):
                    continue
                if not _answers_one_row(made.value, said):
                    continue
                name = made.targets[0].id
                after = [node for later in block[at + 1 :] for node in ast.walk(later)]
                names = [node for node in after if isinstance(node, ast.Name) and node.id == name]
                until = min(
                    (one.lineno for one in names if isinstance(one.ctx, ast.Store)),
                    default=float("inf"),
                )
                found |= {
                    test.lineno
                    for node in after
                    for test in _tests(node)
                    if isinstance(test, ast.Name) and test.id == name and test.lineno <= until
                }
    return sorted(found)


def unfounded_trust(source: str, said: Said) -> list[int]:
    found = []
    for holder in ast.walk(ast.parse(source)):
        if not isinstance(holder, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        made = [
            node
            for node in ast.walk(holder)
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
        ]
        for call in ast.walk(holder):
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name):
                continue
            if call.func.id != "sole_row":
                continue
            row = call.args[0]
            if isinstance(row, ast.Name):
                earlier = [
                    one
                    for one in made
                    if one.lineno <= call.lineno and ast.unparse(one.targets[0]) == row.id
                ]
                row = max(earlier, key=lambda one: one.lineno).value if earlier else row
            if not _answers_one_row(row, said):
                found.append(call.lineno)
    return sorted(found)


def _readers_of_one_row() -> Iterator[tuple[str, str, Said]]:
    every_slice_is_registered = "sift.wiring.routes"
    importlib.import_module(every_slice_is_registered)
    for path in sorted(SOURCE.rglob("*.py")):
        if "tests" in path.parts or "testing" in path.parts or path.name == "__main__.py":
            continue
        source = path.read_text(encoding="utf-8")
        if "fetch_one" not in source and "fetchone" not in source and "sole_row" not in source:
            continue
        name = ".".join(path.relative_to(SOURCE.parent).with_suffix("").parts)
        module = importlib.import_module(name.removesuffix(".__init__"))
        yield path.relative_to(REPO).as_posix(), source, _said_in(module)


def test_no_guard_waits_for_a_count_that_answers_no_row() -> None:
    guilty = [
        f"{where}:{line}"
        for where, source, said in _readers_of_one_row()
        for line in needless_guards(source, said)
    ]
    assert not guilty, (
        "a count, a sum or a list of subqueries always answers one row, so the other half of these "
        "guards can never run and no test can reach it. Drop the guard and read the row through "
        "sole_row() from sift.kernel.db:\n  " + "\n  ".join(guilty)
    )


def test_a_row_read_with_no_guard_is_one_that_is_always_there() -> None:
    guilty = [
        f"{where}:{line}"
        for where, source, said in _readers_of_one_row()
        for line in unfounded_trust(source, said)
    ]
    assert not guilty, (
        "sole_row() raises where a statement answers no row, and nothing here says that these "
        "always answer one. Guard the row, or ask for a count, a sum or a list of subqueries, in "
        "a statement the file names whole:\n  " + "\n  ".join(guilty)
    )


@pytest.mark.parametrize(
    ("sql", "one"),
    [
        ("SELECT COUNT(*) AS n FROM assets WHERE id = ?", True),
        ("SELECT COALESCE(SUM(size), 0) AS n FROM assets", True),
        ("WITH mine AS (SELECT id FROM assets LIMIT 5) SELECT MAX(id) FROM mine", True),
        ("SELECT EXISTS (SELECT 1 FROM jobs GROUP BY type) AS going", True),
        ("SELECT (SELECT COUNT(*) FROM a) AS a, (SELECT COUNT(*) FROM b) AS b", True),
        ("SELECT COUNT(*) FROM assets GROUP BY type", False),
        ("SELECT COUNT(*) FROM assets HAVING COUNT(*) > 1", False),
        ("SELECT MAX(a, b) AS later FROM assets WHERE id = ?", False),
        ("SELECT COUNT(*) OVER () AS total, id FROM assets", False),
        ("SELECT id, (SELECT COUNT(*) FROM tags) AS tags FROM assets WHERE id = ?", False),
        ("SELECT 1 WHERE EXISTS (SELECT 1 FROM assets)", False),
    ],
)
def test_a_statement_that_always_answers_one_row_is_known(sql: str, one: bool) -> None:
    assert always_one_row(sql) is one


_ONE = '"SELECT COUNT(*) AS n FROM assets"'
_MAYBE = '"SELECT id FROM assets WHERE id = ?"'


@pytest.mark.parametrize(
    ("body", "lines"),
    [
        (f"row = await db.fetch_one({_ONE})\nreturn 0 if row is None else row['n']", [3]),
        (f"row = await db.fetch_one({_ONE})\nif row:\n  return row['n']", [3]),
        (f"row = await (await c.execute({_ONE})).fetchone()\nassert row is not None", [3]),
        (f"row = sole_row(await db.fetch_one({_ONE}))\nif row is not None:\n  return", [3]),
        (f"row = await db.fetch_one({_MAYBE})\nif row is None:\n  return", []),
        (f"row = await db.fetch_one({_ONE})\nif row['n'] is None:\n  return", []),
        (
            f"row = await db.fetch_one({_ONE})\nrow = await db.fetch_one({_MAYBE})\nif row:\n  pass",
            [],
        ),
        (f"row = None\nif a:\n  row = await db.fetch_one({_ONE})\nif row is None:\n  return", []),
    ],
)
def test_a_guard_that_can_never_run_is_found(body: str, lines: list[int]) -> None:
    source = "async def read(db, c, a):\n" + "".join(f"  {line}\n" for line in body.split("\n"))
    assert needless_guards(source, _said_in(None)) == lines


@pytest.mark.parametrize(
    ("body", "lines"),
    [
        (f"row = await db.fetch_one({_MAYBE})\nreturn sole_row(row)['id']", [3]),
        (f"return sole_row(await db.fetch_one({_MAYBE}))['id']", [2]),
        ("row = await db.fetch_one(made_up())\nreturn sole_row(row)['id']", [3]),
        (f"row = await db.fetch_one({_ONE})\nreturn sole_row(row)['n']", []),
        (f"return sole_row(await (await c.execute({_ONE})).fetchone())['n']", []),
    ],
)
def test_a_row_that_may_not_be_there_is_found(body: str, lines: list[int]) -> None:
    source = "async def read(db, c, a):\n" + "".join(f"  {line}\n" for line in body.split("\n"))
    assert unfounded_trust(source, _said_in(None)) == lines
