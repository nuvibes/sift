# SPDX-License-Identifier: AGPL-3.0-or-later
"""No SQL names a table of kept counts but in `kept_counts` and in the modules that keep them.

A count read past `kept_counts` could tell a reader how much is in Hidden. Read from the syntax
tree: a text spliced, joined or formatted together is put together first, and a part only known
when it runs may stand for any of the name.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from functools import cache
from pathlib import Path

import pytest

from sift.kernel.access.kept_counts import _TABLES

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SOURCE = Path(__file__).resolve().parents[2] / "src" / "sift"
TABLES = frozenset(table.name for table in _TABLES.values())
ONE_PLACE = "kernel/access/kept_counts.py"

#: The modules that write the counts, make their tables or check them against the files.
KEEPERS = {
    "kernel/access/visibility.py": "the steps between versions",
    "kernel/access/visibility_by_media.py": "the fill of the kinds counted after start-up",
    "kernel/access/visibility_due.py": "what is owed, read through `kept_counts`",
    "kernel/access/visibility_hide_steps.py": "whether a hide is a large one, in its own trigger",
    "kernel/access/visibility_kinds.py": "a kind no longer counted, dropped",
    "kernel/access/visibility_newest.py": "each folder's newest file",
    "kernel/access/visibility_owed_cards.py": "what a page's cards are owed, read the same way",
    "kernel/access/visibility_owed_places.py": "what places are owed, read the same way",
    "kernel/access/visibility_owing.py": "who a write names, by how much it takes of theirs",
    "kernel/access/visibility_panel.py": "the kinds the filter panel reads, filled",
    "kernel/access/visibility_refill.py": "a reader's counts emptied and filled again",
    "kernel/access/visibility_settled.py": "the fold after each write",
    "kernel/access/visibility_sums.py": "what a large loss owes, added up and moved into the counts",
    "kernel/access/visibility_tables.py": "the tables, and the check against the files",
    "kernel/access/visibility_triggers.py": "the triggers",
    "kernel/access/visibility_arrivals.py": "what newly reached a guest, as a count crosses nought",
    "kernel/access/visibility_walls.py": "the walls' totals, moved by the counts",
    "slices/faces/schema_waiting.py": "the groups of faces waiting, moved by the counts",
}

#: A whole text that is a table's name or holds one, and is no SQL.
NOT_SQL = {
    "kernel/access/merged.py": {"viewer_entity_counts", "viewer_partner_counts"},
    "kernel/access/repository/read_file_counts.py": {"access.viewer_stats"},
    "slices/faces/schema.py": {"viewer_entity_counts"},
}

#: What a text cannot say until it runs: a value put in, or a template's marker.
UNKNOWN = "\0"
_MARKER = re.compile(r"\{\{\w+\}\}|<<\w+>>|\{[\w.]*\}")
#: A quoted text kept, a comment dropped.
_COMMENT = re.compile(r"('(?:[^']|'')*')|--[^\n\0]*")
_WORD = re.compile(r"[\w\0]+")
#: What part of a name says it may be one of the tables; `:viewer` with a text after it does not.
_TELLS = ("viewer_", "_counts", "_totals", "_stats")


def _constants(tree: ast.Module) -> dict[str, ast.expr]:
    """Each name a module gives one value at its top level."""
    found: dict[str, ast.expr] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        else:
            continue
        if isinstance(target, ast.Name):
            found[target.id] = value
    return found


def _text(node: ast.expr, constants: dict[str, ast.expr], depth: int = 0) -> str:
    """The text an expression gives, `UNKNOWN` where only a run can say."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else UNKNOWN
    if isinstance(node, ast.JoinedStr):
        return "".join(_text(one, constants, depth) for one in node.values)
    if isinstance(node, ast.FormattedValue):
        return _text(node.value, constants, depth)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _text(node.left, constants, depth) + _text(node.right, constants, depth)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        return re.sub(r"%\(?\w*\)?[sdr]", UNKNOWN, _text(node.left, constants, depth))
    if isinstance(node, ast.Name) and node.id in constants and depth < 5:
        return _text(constants[node.id], constants, depth + 1)
    return UNKNOWN


def _names_one(text: str) -> bool:
    """Whether a text names one of the tables, or could once its unknown parts are known."""
    shown = _COMMENT.sub(lambda found: found[1] or "", _MARKER.sub(UNKNOWN, text))
    for word in _WORD.findall(shown):
        if UNKNOWN not in word:
            if word in TABLES:
                return True
        elif any(part in word for part in _TELLS):
            shape = re.compile(r"\w*".join(re.escape(part) for part in word.split(UNKNOWN)))
            if any(shape.fullmatch(table) for table in TABLES):
                return True
    return False


def _docstrings(tree: ast.Module) -> set[int]:
    return {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}


def named_in(source: str) -> Iterator[tuple[int, str]]:
    """Each text of a module naming one of the tables, with its line."""
    tree = ast.parse(source)
    constants, within = _constants(tree), _docstrings(tree)
    for node in ast.walk(tree):
        if id(node) in within or not isinstance(node, ast.Constant | ast.JoinedStr | ast.BinOp):
            continue
        # The whole of a text put together, never its parts again.
        for child in ast.walk(node):
            if child is not node:
                within.add(id(child))
        text = _text(node, constants)
        if _names_one(text):
            yield node.lineno, text


@cache
def _read() -> dict[str, list[tuple[int, str]]]:
    found = {}
    for path in sorted(SOURCE.rglob("*.py")):
        name = path.relative_to(SOURCE).as_posix()
        # `testing/` builds and checks made-up libraries; no reader is answered from it.
        if "tests" in path.parts or name.startswith("testing/"):
            continue
        texts = list(named_in(path.read_text(encoding="utf-8")))
        if texts:
            found[name] = texts
    return found


def test_only_the_keepers_name_a_table_of_kept_counts() -> None:
    guilty = [
        f"src/sift/{name}:{line}  {' '.join(text.split())[:90]}"
        for name, texts in _read().items()
        if name not in KEEPERS and name != ONE_PLACE
        for line, text in texts
        if text not in NOT_SQL.get(name, ())
    ]
    assert not guilty, (
        "these name a table of kept counts. Read it through `kept_counts`"
        " (kernel/access/kept_counts.py), which every read goes through:\n  " + "\n  ".join(guilty)
    )


def _tables_text(source: str) -> set[str]:
    """The names a keeper gives to text naming one of the tables."""
    constants = _constants(ast.parse(source))
    return {
        name
        for name, value in constants.items()
        if any(
            isinstance(part, ast.Constant | ast.JoinedStr | ast.BinOp)
            and _names_one(_text(part, constants))
            for part in ast.walk(value)
        )
    }


def borrowed_in(source: str, kept: dict[str, set[str]]) -> list[str]:
    """What a module takes of the keepers' own SQL: imported by name, or read off the keeper."""
    tree = ast.parse(source)
    borrowed, modules = [], {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for one in node.names:
                if one.name in kept.get(node.module or "", ()):
                    borrowed.append(f"{node.module}.{one.name}")
                modules[one.asname or one.name] = f"{node.module}.{one.name}"
        elif isinstance(node, ast.Import):
            modules.update((one.asname or one.name, one.name) for one in node.names)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            keeper = modules.get(ast.unparse(node.value), "")
            if node.attr in kept.get(keeper, ()):
                borrowed.append(f"{keeper}.{node.attr}")
    return borrowed


def test_no_other_module_borrows_a_keepers_sql() -> None:
    kept = {
        "sift." + name.removesuffix(".py").replace("/", "."): _tables_text(
            (SOURCE / name).read_text(encoding="utf-8")
        )
        for name in KEEPERS
    }
    tables = "sift.kernel.access.visibility_tables"
    for source in (
        f"from {tables} import _FILL_STATS",
        "from sift.kernel.access import visibility_tables as vt\nA = vt._FILL_STATS",
        f"import {tables}\nA = {tables}._FILL_STATS",
    ):
        assert borrowed_in(source, kept) == [f"{tables}._FILL_STATS"], source
    guilty = {
        name: borrowed
        for path in sorted(SOURCE.rglob("*.py"))
        if "tests" not in path.parts
        and (name := path.relative_to(SOURCE).as_posix()) not in KEEPERS
        and not name.startswith("testing/")
        and (borrowed := borrowed_in(path.read_text(encoding="utf-8"), kept))
    }
    assert not guilty, f"these read the kept counts through a keeper's own SQL: {guilty}"


def test_every_module_let_through_still_needs_it() -> None:
    found = _read()
    assert [name for name in KEEPERS if name not in found] == []
    stale = {
        name: texts - {text for _line, text in found.get(name, [])}
        for name, texts in NOT_SQL.items()
    }
    assert not any(stale.values()), stale


@pytest.mark.parametrize(
    "source",
    [
        'A = "SELECT 1 FROM viewer_stats"',
        'A = "SELECT 1 FROM" " viewer_wall_totals w"',
        'A = "SELECT 1 FROM viewer_" + "pair_counts"',
        'T = "viewer_partner"\nA = f"SELECT 1 FROM {T}_counts"',
        'def a(kind):\n    return f"SELECT 1 FROM viewer_{kind}_counts"',
        'def a(name):\n    return "SELECT 1 FROM viewer_" + name',
        'A = splice("SELECT 1 FROM {{T}}", T="viewer_stats")',
        'A = splice("SELECT 1 FROM viewer_{{T}}", T="stats")',
        'def a(whose):\n    return f"SELECT 1 FROM {whose}_stats"',
        'A = "SELECT 1 FROM viewer_<<T>>_counts".replace("<<T>>", "entity")',
        'A = "SELECT 1 FROM viewer_%s" % "stats"',
        "A = \"SELECT '--', permitted FROM viewer_stats\"",
        'A = "SELECT 1 -- why\\n FROM viewer_stats"',
    ],
)
def test_the_gate_sees_a_table_however_it_is_named(source: str) -> None:
    assert list(named_in(source))


@pytest.mark.parametrize(
    "source",
    [
        '"""Read from `viewer_stats`."""',
        'A = "SELECT 1 -- off viewer_stats\\n FROM users"',
        'def a(slot):\n    return f"SELECT 1 FROM viewer_words_{slot}"',
        'A = f"SELECT 1 FROM {kept_counts(CountsOf.THING, reader=None)} c"',
        'A = "SELECT 1 FROM viewer_assets"',
        'def a(more):\n    return "SELECT 1 FROM users WHERE id = :viewer" + more',
    ],
)
def test_the_gate_lets_other_text_by(source: str) -> None:
    assert not list(named_in(source))
